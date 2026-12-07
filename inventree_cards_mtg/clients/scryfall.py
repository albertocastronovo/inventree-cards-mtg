"""Minimal Scryfall API client (https://scryfall.com/docs/api).

- Sends the User-Agent and Accept headers Scryfall asks for.
- Spaces requests at least MIN_INTERVAL seconds apart (process-wide), as
  Scryfall asks for no more than ~10 requests per second.
- Caches responses in the Django cache (Scryfall data changes at most daily).
"""

import difflib
import hashlib
import re
import threading
import time
from typing import Any, Optional

import requests
import structlog
from django.core.cache import cache

from ..constants import USER_AGENT

logger = structlog.get_logger('inventree')

API_ROOT = 'https://api.scryfall.com'

MIN_INTERVAL = 0.1
TIMEOUT = 15

# Maximum number of result pages followed for a print search (175 cards each)
MAX_PAGES = 5

TTL_AUTOCOMPLETE = 60 * 60
TTL_DAY = 24 * 60 * 60

UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.IGNORECASE
)

_lock = threading.Lock()
_last_request = [0.0]
_session: Optional[requests.Session] = None


class ScryfallError(Exception):
    """Scryfall could not be reached, or returned an error."""

    def __init__(self, message: str, status: Optional[int] = None):
        """Store the HTTP status code (if any) with the message."""
        super().__init__(message)
        self.status = status


def _get_session() -> requests.Session:
    global _session

    if _session is None:
        _session = requests.Session()
        _session.headers.update({
            'User-Agent': USER_AGENT,
            'Accept': 'application/json;q=0.9,*/*;q=0.8',
        })

    return _session


def _request(url: str, params: Optional[dict] = None) -> requests.Response:
    """Perform a throttled GET request."""
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last_request[0])

        if wait > 0:
            time.sleep(wait)

        try:
            return _get_session().get(url, params=params, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise ScryfallError(f'Could not reach Scryfall: {exc}') from exc
        finally:
            _last_request[0] = time.monotonic()


def _get(path_or_url: str, params: Optional[dict] = None, allow_404: bool = False):
    """GET a Scryfall API resource and return the decoded JSON.

    Arguments:
        path_or_url: API path (e.g. '/cards/autocomplete') or a full api.scryfall.com URL
        params: Query parameters
        allow_404: Return None (instead of raising) when the resource does not exist
    """
    if path_or_url.startswith('https://'):
        if not path_or_url.startswith(API_ROOT + '/'):
            raise ScryfallError(f'Refusing to follow non-Scryfall URL: {path_or_url}')
        url = path_or_url
    else:
        url = API_ROOT + path_or_url

    response = _request(url, params)

    if response.status_code == 429:
        # Rate limited: back off once, then retry
        time.sleep(1)
        response = _request(url, params)

    if response.status_code == 404 and allow_404:
        return None

    try:
        data = response.json()
    except ValueError:
        data = None

    if response.status_code != 200 or not isinstance(data, dict):
        details = data.get('details') if isinstance(data, dict) else None
        raise ScryfallError(
            details or f'Scryfall returned HTTP {response.status_code}',
            status=response.status_code,
        )

    return data


def _cache_key(*parts: Any) -> str:
    raw = '|'.join(str(p) for p in parts)
    return 'cards_mtg:sf:' + hashlib.sha1(raw.encode()).hexdigest()


def _cached(key: str, ttl: int, fn):
    """Return a cached value, or compute and cache it. Cache failures only cost a request."""
    try:
        value = cache.get(key)
    except Exception as exc:
        logger.debug('cards-mtg: cache read failed: %s', exc)
        value = None

    if value is not None:
        return value

    value = fn()

    try:
        cache.set(key, value, ttl)
    except Exception as exc:
        logger.debug('cards-mtg: cache write failed: %s', exc)

    return value


def autocomplete(query: str) -> list[str]:
    """Return up to 20 card names starting with / similar to the query."""
    query = (query or '').strip()

    if len(query) < 2:
        return []

    def fetch():
        data = _get('/cards/autocomplete', {'q': query})
        return [str(name) for name in data.get('data', [])]

    return _cached(_cache_key('ac', query.lower()), TTL_AUTOCOMPLETE, fetch)


def named_fuzzy(query: str) -> Optional[dict]:
    """Resolve a (possibly misspelled) card name. Returns None if nothing matches."""
    query = (query or '').strip()

    if not query:
        return None

    def fetch():
        # Cache misses as an empty dict, so that repeated typos don't hit the API
        return _get('/cards/named', {'fuzzy': query}, allow_404=True) or {}

    return _cached(_cache_key('fuzzy', query.lower()), TTL_AUTOCOMPLETE, fetch) or None


# Minimum similarity between the typed name and a suggested name
NAME_MATCH_CUTOFF = 0.6


def _name_score(query: str, name: str) -> float:
    """Similarity of a typed name to a card name (or the front face of a double-faced card)."""
    names = [name.lower()]

    if ' // ' in name:
        names.append(name.split(' // ')[0].lower())

    return max(difflib.SequenceMatcher(None, query.lower(), n).ratio() for n in names)


def resolve_name(query: str) -> Optional[str]:
    """The exact card name for a typed (possibly misspelled) name, or None.

    Scryfall's fuzzy lookup copes with partial words, but not with most typos
    ("thoughtsiez", "delver of secrts"). Then the longest prefix of the query
    which the autocomplete still recognises is searched for (binary search,
    about log2(length) cached requests): the typo is right after it. The
    closest of the names suggested for that prefix is taken.
    """
    query = ' '.join((query or '').split())

    if not query:
        return None

    found = named_fuzzy(query)

    if found:
        return found.get('name')

    candidates: list[str] = []
    low, high = 3, len(query) - 1

    while low <= high:
        middle = (low + high) // 2
        names = autocomplete(query[:middle])

        if names:
            candidates = names
            low = middle + 1
        else:
            high = middle - 1

    if not candidates:
        return None

    best = max(candidates, key=lambda name: _name_score(query, name))
    return best if _name_score(query, best) >= NAME_MATCH_CUTOFF else None


def card(scryfall_id: str) -> dict:
    """Return a single card object by Scryfall ID."""
    scryfall_id = (scryfall_id or '').strip().lower()

    if not UUID_RE.match(scryfall_id):
        raise ScryfallError('Invalid Scryfall card ID', status=400)

    def fetch():
        data = _get(f'/cards/{scryfall_id}', allow_404=True)

        if data is None:
            raise ScryfallError('Card not found on Scryfall', status=404)

        return data

    return _cached(_cache_key('card', scryfall_id), TTL_DAY, fetch)


def prints(name: str) -> list[dict]:
    """Return all paper printings of the card with this exact name (newest first)."""
    name = (name or '').strip()

    if not name:
        return []

    def fetch():
        escaped = name.replace('\\', '\\\\').replace('"', '\\"')
        params = {
            'q': f'!"{escaped}" game:paper',
            'unique': 'prints',
            'order': 'released',
            'dir': 'desc',
            'include_variations': 'true',
        }

        cards = []
        data = _get('/cards/search', params, allow_404=True)
        pages = 1

        while data:
            cards.extend(data.get('data', []))

            next_page = data.get('next_page')

            if not data.get('has_more') or not next_page or pages >= MAX_PAGES:
                break

            data = _get(next_page)
            pages += 1

        return cards

    return _cached(_cache_key('prints', name.lower()), TTL_DAY, fetch)


def sets() -> dict[str, dict]:
    """Return all sets, keyed by (lowercase) set code."""

    def fetch():
        data = _get('/sets')
        result = {}

        for item in data.get('data', []):
            code = str(item.get('code', '')).lower()

            if code:
                result[code] = {
                    'code': code,
                    'name': item.get('name', ''),
                    'icon_svg_uri': item.get('icon_svg_uri', ''),
                    'released_at': item.get('released_at'),
                    'set_type': item.get('set_type', ''),
                }

        return result

    try:
        return _cached(_cache_key('sets'), TTL_DAY, fetch)
    except ScryfallError as exc:
        # Set icons are cosmetic: never fail a request because of them
        logger.warning('cards-mtg: could not load Scryfall sets: %s', exc)
        return {}


# --- Helpers for card objects ---


def card_faces(card: dict) -> list[dict]:
    """Return the faces of a card (a single 'face' for normal cards)."""
    faces = card.get('card_faces') or []
    return faces if faces else [card]


def image_uris(card: dict) -> list[dict]:
    """Return the image URIs for each face which has its own image.

    Normal cards (and split / flip / adventure cards) have one image.
    Double-faced cards (transform, modal_dfc, ...) have one image per face.
    """
    if card.get('image_uris'):
        return [card['image_uris']]

    return [face['image_uris'] for face in card_faces(card) if face.get('image_uris')]


def oracle_id(card: dict) -> str:
    """Return the oracle ID (reversible cards store it on the faces)."""
    if card.get('oracle_id'):
        return card['oracle_id']

    for face in card_faces(card):
        if face.get('oracle_id'):
            return face['oracle_id']

    return ''


def mana_cost(card: dict) -> str:
    """Return the mana cost; for multi-faced cards, the costs joined with ' // '."""
    if card.get('mana_cost'):
        return card['mana_cost']

    costs = [face.get('mana_cost', '') for face in card_faces(card)]
    return ' // '.join(c for c in costs if c)


def colors(card: dict) -> list[str]:
    """Return the card colors (union of the faces for multi-faced cards)."""
    if card.get('colors') is not None:
        return list(card['colors'])

    result = []

    for face in card_faces(card):
        for color in face.get('colors') or []:
            if color not in result:
                result.append(color)

    return result


def color_string(values) -> str:
    """Format a list of colors in WUBRG order, 'C' for colorless."""
    order = 'WUBRG'
    values = sorted(set(values or []), key=lambda c: order.index(c) if c in order else 9)
    return ''.join(values) or 'C'


def type_line(card: dict) -> str:
    """Return the type line (joined over faces if needed)."""
    if card.get('type_line'):
        return card['type_line']

    return ' // '.join(face.get('type_line', '') for face in card_faces(card))
