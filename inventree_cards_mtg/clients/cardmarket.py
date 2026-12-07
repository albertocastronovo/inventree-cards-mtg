"""Cardmarket public price guide and sealed product catalogue.

Cardmarket publishes (daily, without authentication):
- a price guide for every Magic product (singles and sealed), with the
  30-day average ('avg30') and other metrics, separately for foil copies;
- a catalogue of the sealed ("non-singles") products.

Both files are downloaded and stored in a small local SQLite database
(<MEDIA_ROOT>/cards_mtg/cardmarket.sqlite3), so that price lookups are cheap
indexed queries and no process needs to hold the ~130k entries in memory.
The database is rebuilt in a temporary file and atomically swapped in.
"""

import json
import os
import re
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

import requests
import structlog
from django.conf import settings

from ..constants import USER_AGENT

logger = structlog.get_logger('inventree')

PRICE_GUIDE_URL = (
    'https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_1.json'
)
SEALED_URL = 'https://downloads.s3.cardmarket.com/productCatalog/productList/products_nonsingles_1.json'

# Refuse absurdly large downloads (the price guide is ~27 MB)
MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024
TIMEOUT = 60

# Metric columns in the price guide; foil columns are '<metric>-foil'
METRICS = ['avg', 'low', 'trend', 'avg1', 'avg7', 'avg30']
FOIL_METRICS = [f'{m}_foil' for m in METRICS]
COLUMNS = METRICS + FOIL_METRICS

# Matches one flat JSON object (the price guide entries contain no nesting)
ENTRY_RE = re.compile(rb'\{[^{}]*\}')
CREATED_RE = re.compile(rb'"createdAt"\s*:\s*"([^"]*)"')


class CardmarketError(Exception):
    """The Cardmarket data could not be downloaded or parsed."""


def store_path() -> Path:
    """Location of the local price database."""
    return Path(settings.MEDIA_ROOT) / 'cards_mtg' / 'cardmarket.sqlite3'


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class CardmarketStore:
    """Read access to the local price database."""

    def __init__(self, path: Optional[Path] = None):
        """Use the default database path unless another one is given."""
        self.path = Path(path) if path else store_path()

    def exists(self) -> bool:
        """Has the price data been downloaded yet?"""
        return self.path.is_file()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f'file:{self.path.as_posix()}?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _query(self, sql: str, params: Iterable = ()) -> list[sqlite3.Row]:
        if not self.exists():
            return []

        try:
            conn = self._connect()
        except sqlite3.Error as exc:
            logger.warning('cards-mtg: cannot open price store: %s', exc)
            return []

        try:
            return conn.execute(sql, tuple(params)).fetchall()
        except sqlite3.Error as exc:
            logger.warning('cards-mtg: price store query failed: %s', exc)
            return []
        finally:
            conn.close()

    def meta(self) -> dict:
        """Metadata of the stored data (etag, created_at, fetched_at, counts)."""
        return {row['key']: row['value'] for row in self._query('SELECT key, value FROM meta')}

    def get_prices(self, id_product) -> Optional[dict]:
        """Price guide entry for a Cardmarket product ID, or None."""
        return self.get_many([id_product]).get(_to_int(id_product))

    def get_many(self, ids: Iterable) -> dict[int, dict]:
        """Price guide entries for several product IDs, keyed by ID."""
        ids = sorted({i for i in (_to_int(x) for x in ids) if i})
        result = {}

        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ','.join('?' * len(chunk))
            rows = self._query(
                f'SELECT * FROM prices WHERE id_product IN ({marks})',  # noqa: S608
                chunk,
            )

            for row in rows:
                result[row['id_product']] = dict(row)

        return result

    def get_sealed(self, id_product) -> Optional[dict]:
        """Sealed catalogue entry for a Cardmarket product ID, or None."""
        rows = self._query(
            'SELECT * FROM sealed WHERE id_product = ?', [_to_int(id_product)]
        )
        return dict(rows[0]) if rows else None

    def search_sealed(self, query: str, limit: int = 50) -> list[dict]:
        """Search the sealed catalogue: every word of the query must match the name."""
        words = [w for w in re.split(r'\s+', (query or '').strip()) if w][:8]

        if not words:
            return []

        where = ' AND '.join(["name LIKE ? ESCAPE '\\'"] * len(words))
        params = ['%' + _escape_like(w) + '%' for w in words]

        rows = self._query(
            f'SELECT * FROM sealed WHERE {where} '  # noqa: S608
            'ORDER BY date_added DESC, name LIMIT ?',
            [*params, int(limit)],
        )

        return [dict(row) for row in rows]

    def stats(self) -> dict:
        """Summary for the status endpoint."""
        meta = self.meta()

        return {
            'available': self.exists() and bool(meta),
            'created_at': meta.get('created_at'),
            'fetched_at': meta.get('fetched_at'),
            'products': _to_int(meta.get('price_count')) or 0,
            'sealed_products': _to_int(meta.get('sealed_count')) or 0,
        }


def _to_int(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _escape_like(value: str) -> str:
    return value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def _to_price(value) -> Optional[float]:
    if value is None:
        return None

    try:
        value = float(value)
    except (TypeError, ValueError):
        return None

    return value if value > 0 else None


def _download(url: str, target: Path, etag: Optional[str] = None) -> Optional[str]:
    """Stream a file to disk.

    Returns:
        The new ETag (or '' if none), or None if the server answered 304 (not modified).
    """
    headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}

    if etag:
        headers['If-None-Match'] = etag

    try:
        with requests.get(url, headers=headers, stream=True, timeout=TIMEOUT) as resp:
            if resp.status_code == 304:
                return None

            if resp.status_code != 200:
                raise CardmarketError(f'{url} returned HTTP {resp.status_code}')

            size = 0

            with open(target, 'wb') as fh:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    size += len(chunk)

                    if size > MAX_DOWNLOAD_BYTES:
                        raise CardmarketError(f'{url} is larger than expected')

                    fh.write(chunk)

            return resp.headers.get('ETag', '')
    except requests.RequestException as exc:
        raise CardmarketError(f'Could not download {url}: {exc}') from exc


def parse_price_guide(data: bytes):
    """Parse the price guide.

    Returns:
        (created_at, iterator of row tuples) - row = (id_product, id_category, *COLUMNS)
    """
    match = CREATED_RE.search(data[:1000])
    created_at = match.group(1).decode() if match else ''

    start = data.find(b'"priceGuides"')

    if start < 0:
        raise CardmarketError('Unexpected price guide format (no "priceGuides")')

    def rows():
        for entry in ENTRY_RE.finditer(data, start):
            try:
                item = json.loads(entry.group(0))
            except ValueError:
                continue

            id_product = _to_int(item.get('idProduct'))

            if not id_product:
                continue

            values = [_to_price(item.get(m)) for m in METRICS]
            values += [_to_price(item.get(f'{m}-foil')) for m in METRICS]

            yield (id_product, _to_int(item.get('idCategory')), *values)

    return created_at, rows()


def parse_sealed(data: bytes):
    """Parse the sealed catalogue into row tuples."""
    try:
        payload = json.loads(data)
    except ValueError as exc:
        raise CardmarketError('Unexpected sealed catalogue format') from exc

    for item in payload.get('products', []):
        id_product = _to_int(item.get('idProduct'))
        name = str(item.get('name') or '').strip()

        if id_product and name:
            yield (
                id_product,
                name,
                str(item.get('categoryName') or ''),
                _to_int(item.get('idExpansion')),
                str(item.get('dateAdded') or ''),
            )


def build_store(path: Path, price_data: bytes, sealed_data: bytes, meta: dict) -> dict:
    """Create a new price database at 'path' from the raw downloaded files."""
    if path.exists():
        path.unlink()

    conn = sqlite3.connect(path)

    try:
        columns = ', '.join(f'{c} REAL' for c in COLUMNS)
        conn.execute(
            f'CREATE TABLE prices (id_product INTEGER PRIMARY KEY, id_category INTEGER, {columns})'
        )
        conn.execute(
            'CREATE TABLE sealed (id_product INTEGER PRIMARY KEY, name TEXT, '
            'category_name TEXT, id_expansion INTEGER, date_added TEXT)'
        )
        conn.execute('CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)')

        created_at, rows = parse_price_guide(price_data)
        marks = ','.join('?' * (len(COLUMNS) + 2))
        conn.executemany(f'INSERT OR REPLACE INTO prices VALUES ({marks})', rows)  # noqa: S608

        conn.executemany(
            'INSERT OR REPLACE INTO sealed VALUES (?,?,?,?,?)', parse_sealed(sealed_data)
        )

        price_count = conn.execute('SELECT COUNT(*) FROM prices').fetchone()[0]
        sealed_count = conn.execute('SELECT COUNT(*) FROM sealed').fetchone()[0]

        if price_count == 0:
            raise CardmarketError('The price guide contains no entries')

        meta = {
            **meta,
            'created_at': created_at,
            'fetched_at': _now(),
            'price_count': str(price_count),
            'sealed_count': str(sealed_count),
        }

        conn.executemany(
            'INSERT OR REPLACE INTO meta VALUES (?, ?)',
            [(k, str(v)) for k, v in meta.items()],
        )
        conn.commit()
    finally:
        conn.close()

    return meta


def _replace(source: Path, target: Path):
    """Atomically move the new database into place (retrying briefly on Windows)."""
    for attempt in range(10):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.2)


def refresh(force: bool = False, path: Optional[Path] = None) -> dict:
    """Download the Cardmarket data if it changed, and rebuild the local store.

    Arguments:
        force: Download even if the stored ETag matches
        path: Database path (default: store_path())

    Returns:
        A summary dict: {'updated': bool, 'created_at', 'products', 'sealed_products'}
    """
    store = CardmarketStore(path)
    target = store.path
    target.parent.mkdir(parents=True, exist_ok=True)

    old_meta = store.meta() if store.exists() else {}
    etag = None if force or not old_meta else old_meta.get('etag')

    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        tmp = Path(tmp)
        price_file = tmp / 'price_guide.json'
        sealed_file = tmp / 'sealed.json'

        new_etag = _download(PRICE_GUIDE_URL, price_file, etag=etag)

        if new_etag is None:
            logger.info('cards-mtg: Cardmarket price guide unchanged')
            return {'updated': False, **store.stats()}

        # The sealed catalogue is small: always fetched with a changed price guide
        _download(SEALED_URL, sealed_file)

        new_db = tmp / 'cardmarket.sqlite3'
        meta = build_store(
            new_db,
            price_file.read_bytes(),
            sealed_file.read_bytes(),
            {'etag': new_etag},
        )

        _replace(new_db, target)

    logger.info(
        'cards-mtg: Cardmarket data updated (%s products, created %s)',
        meta.get('price_count'),
        meta.get('created_at'),
    )

    return {'updated': True, **CardmarketStore(path).stats()}
