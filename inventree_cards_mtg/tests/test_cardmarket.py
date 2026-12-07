"""Tests for the Cardmarket price store (no database needed)."""

import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from ..clients import cardmarket
from .helpers import FIXTURES, build_fixture_store


class CardmarketStoreTest(SimpleTestCase):
    """Parsing, storing and querying the price guide."""

    def setUp(self):
        """Use a temporary MEDIA_ROOT."""
        self.media = tempfile.mkdtemp(prefix='cards_mtg_cm_')
        media = override_settings(MEDIA_ROOT=self.media)
        media.enable()
        self.addCleanup(media.disable)
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def test_parse_price_guide(self):
        """Entries are parsed one by one; zero / null prices become None."""
        data = (FIXTURES / 'cardmarket_price_guide.json').read_bytes()
        created_at, rows = cardmarket.parse_price_guide(data)
        rows = {row[0]: row for row in rows}

        self.assertEqual(created_at, '2026-12-05T21:14:31+0100')
        self.assertEqual(len(rows), 9)

        columns = ['id_product', 'id_category', *cardmarket.COLUMNS]
        bolt = dict(zip(columns, rows[905721]))

        self.assertEqual(bolt['avg30'], 7.72)
        self.assertEqual(bolt['avg30_foil'], 8.75)
        self.assertEqual(bolt['id_category'], 1)

        booster = dict(zip(columns, rows[719679]))
        self.assertIsNone(booster['avg30'])
        self.assertIsNone(booster['trend_foil'])  # 0 in the source data

    def test_parse_rejects_garbage(self):
        """A file without price guide entries is refused."""
        with self.assertRaises(cardmarket.CardmarketError):
            cardmarket.parse_price_guide(b'<html>error</html>')

    def test_store_queries(self):
        """Lookups and sealed search on a built store."""
        store = cardmarket.CardmarketStore()
        self.assertFalse(store.exists())
        self.assertIsNone(store.get_prices(905721))
        self.assertEqual(store.search_sealed('booster'), [])

        meta = build_fixture_store()
        self.assertEqual(meta['price_count'], '9')
        self.assertEqual(meta['sealed_count'], '5')

        self.assertTrue(store.exists())
        self.assertEqual(store.get_prices(905721)['avg30'], 7.72)
        self.assertEqual(store.get_prices('918135')['avg30'], 1.18)
        self.assertIsNone(store.get_prices(1))

        many = store.get_many([905721, 918135, 1, None, 'x'])
        self.assertEqual(sorted(many.keys()), [905721, 918135])

        results = store.search_sealed('draft booster')
        self.assertEqual(len(results), 3)

        results = store.search_sealed('eldraine BOOSTER')
        self.assertEqual([r['id_product'] for r in results], [719679])
        self.assertEqual(results[0]['category_name'], 'Magic Booster')

        # LIKE wildcards in the query are matched literally
        self.assertEqual(store.search_sealed('%'), [])

        stats = store.stats()
        self.assertTrue(stats['available'])
        self.assertEqual(stats['products'], 9)
        self.assertEqual(stats['sealed_products'], 5)

        self.assertEqual(store.get_sealed(923835)['name'], 'Nauctis: The Sunken Realm Booster Box')

    def test_refresh(self):
        """refresh() downloads, builds and swaps in the store; a 304 keeps it."""
        calls = []

        def fake_download(url, target, etag=None):
            calls.append((url, etag))

            if etag == '"v1"':
                return None  # not modified

            source = (
                'cardmarket_price_guide.json'
                if url == cardmarket.PRICE_GUIDE_URL
                else 'cardmarket_nonsingles.json'
            )
            shutil.copy(FIXTURES / source, target)
            return '"v1"'

        with mock.patch.object(cardmarket, '_download', side_effect=fake_download):
            result = cardmarket.refresh()

            self.assertTrue(result['updated'])
            self.assertEqual(result['products'], 9)
            self.assertEqual(calls[0], (cardmarket.PRICE_GUIDE_URL, None))
            self.assertEqual(calls[1][0], cardmarket.SEALED_URL)

            # Second run: the ETag is sent, the server answers 304
            calls.clear()
            result = cardmarket.refresh()

            self.assertFalse(result['updated'])
            self.assertEqual(calls, [(cardmarket.PRICE_GUIDE_URL, '"v1"')])
            self.assertEqual(result['products'], 9)

            # force=True ignores the ETag
            calls.clear()
            result = cardmarket.refresh(force=True)
            self.assertTrue(result['updated'])
            self.assertEqual(calls[0], (cardmarket.PRICE_GUIDE_URL, None))

        # No temporary files are left behind
        files = sorted(p.name for p in Path(cardmarket.store_path()).parent.iterdir())
        self.assertEqual(files, ['cardmarket.sqlite3'])

    def test_refresh_failure_keeps_store(self):
        """A failed download leaves the existing store untouched."""
        build_fixture_store()

        with mock.patch.object(
            cardmarket, '_download', side_effect=cardmarket.CardmarketError('offline')
        ):
            with self.assertRaises(cardmarket.CardmarketError):
                cardmarket.refresh(force=True)

        self.assertEqual(cardmarket.CardmarketStore().get_prices(905721)['avg30'], 7.72)
