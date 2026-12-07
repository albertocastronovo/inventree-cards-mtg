"""Tests for the plugin API endpoints and UI features."""

import re
import shutil
import tempfile
from pathlib import Path

from django.core.cache import cache
from django.test import override_settings

from InvenTree.unit_test import InvenTreeAPITestCase
from part.models import Part
from stock.models import StockItem, StockLocation, StockLocationType

from ..constants import SLUG
from ..services import bootstrap
from .helpers import (
    BOLT_PLST,
    BOLT_SLD,
    DELVER_INR,
    SEALED_BOOSTER,
    ExternalServicesMixin,
    load_plugin,
)

BASE = f'/plugin/{SLUG}'


class ApiTestBase(ExternalServicesMixin, InvenTreeAPITestCase):
    """Common setup: plugin active, two binders, a user with all card roles."""

    roles = [
        'part.view',
        'part.add',
        'stock.view',
        'stock.add',
        'stock.change',
        'stock_location.view',
    ]

    @classmethod
    def setUpTestData(cls):
        """Activate the plugin and create some locations."""
        super().setUpTestData()
        load_plugin()

        cls.shelf = StockLocation.objects.create(name='Shelf', structural=True)
        cls.binder_a = StockLocation.objects.create(name='Binder A', parent=cls.shelf)
        cls.binder_b = StockLocation.objects.create(name='Binder B', parent=cls.shelf)

    def set_roles(self, *roles):
        """Replace the roles of the test user."""
        self.clearRoles()

        for role in roles:
            self.assignRole(role)

        cache.clear()

    def register(self, scryfall_id=BOLT_SLD, expected_code=201, **data):
        """Register cards through the API."""
        payload = {
            'scryfall_id': scryfall_id,
            'finish': 'nonfoil',
            'quantity': 1,
            'location': self.binder_a.pk,
            **data,
        }
        # Registration (with the automatic setup and InvenTree's pricing updates) is query heavy
        return self.post(
            f'{BASE}/cards/register/', payload, expected_code=expected_code, max_query_count=1500
        )


class PermissionTest(ApiTestBase):
    """Each endpoint checks the user roles."""

    def test_anonymous(self):
        """Anonymous requests are refused."""
        self.logout()
        response = self.client.get(f'{BASE}/status/')
        self.assertIn(response.status_code, (401, 403))

    def test_roles(self):
        """Missing roles give 403."""
        self.set_roles()
        self.get(f'{BASE}/status/', expected_code=403)
        self.get(f'{BASE}/scryfall/autocomplete/', {'q': 'light'}, expected_code=403)
        self.get(f'{BASE}/stock/', expected_code=403)

        self.set_roles('part.view')
        self.get(f'{BASE}/status/', expected_code=200)
        self.get(f'{BASE}/stock/', expected_code=403)
        self.register(expected_code=403)

        # Note: in InvenTree 'add' implies 'change' (and 'view')
        self.set_roles('part.add', 'stock.view')
        self.register(expected_code=403)

        self.set_roles('part.add', 'stock.add')
        self.register(expected_code=201)

        item = StockItem.objects.get(location=self.binder_a)
        move = {'items': [{'pk': item.pk, 'quantity': 1}], 'location': self.binder_b.pk}

        self.set_roles('part.view', 'stock.view')
        self.post(f'{BASE}/stock/move/', move, expected_code=403)

        self.set_roles('stock.change')
        self.post(f'{BASE}/stock/move/', move, expected_code=200)

    def test_staff_only(self):
        """Setup and price refresh need a staff user."""
        self.user.is_staff = False
        self.user.save()

        self.post(f'{BASE}/setup/', {}, expected_code=403)
        self.post(f'{BASE}/prices/refresh/', {}, expected_code=403)

        self.user.is_staff = True
        self.user.save()

        self.post(f'{BASE}/setup/', {}, expected_code=200, max_query_count=1500)


class StatusTest(ApiTestBase):
    """The status endpoint."""

    def test_status(self):
        """Setup state, price data, defaults and permissions."""
        data = self.get(f'{BASE}/status/').data

        self.assertFalse(data['setup']['ok'])
        self.assertTrue(data['prices']['available'])
        self.assertEqual(data['prices']['products'], 9)
        self.assertEqual(data['prices']['metric'], 'avg30')
        self.assertEqual(data['defaults']['condition'], 'NM')
        self.assertEqual(data['defaults']['language'], 'EN')
        self.assertTrue(data['defaults']['merge_on_move'])
        self.assertTrue(data['permissions']['can_register'])
        self.assertTrue(data['permissions']['can_move'])
        self.assertIn({'value': 'LP', 'label': 'Light Played'}, data['choices']['conditions'])

        self.post(f'{BASE}/setup/', {}, expected_code=200, max_query_count=1500)

        data = self.get(f'{BASE}/status/').data
        self.assertTrue(data['setup']['ok'])
        self.assertEqual(data['setup']['root_category'], bootstrap.get_structure().root.pk)


class ScryfallEndpointTest(ApiTestBase):
    """Search endpoints (served from the fixtures)."""

    def test_autocomplete(self):
        """Card name suggestions."""
        data = self.get(f'{BASE}/scryfall/autocomplete/', {'q': 'lightnin'}).data
        self.assertIn('Lightning Bolt', data['names'])

        # Too short: no request at all
        self.scryfall_get.reset_mock()
        self.assertEqual(self.get(f'{BASE}/scryfall/autocomplete/', {'q': 'l'}).data['names'], [])
        self.scryfall_get.assert_not_called()

    def test_fuzzy(self):
        """Misspelled names are resolved."""
        self.assertEqual(
            self.get(f'{BASE}/scryfall/fuzzy/', {'q': 'lightnin bolt'}).data['name'],
            'Lightning Bolt',
        )
        self.assertIsNone(self.get(f'{BASE}/scryfall/fuzzy/', {'q': 'zzzz'}).data['name'])

        # Typos Scryfall's fuzzy lookup misses: closest autocomplete suggestion
        self.scryfall_get.reset_mock()
        self.assertEqual(
            self.get(f'{BASE}/scryfall/fuzzy/', {'q': 'lightnig bolr'}).data['name'],
            'Lightning Bolt',
        )
        # One fuzzy lookup plus a binary search over the prefix length
        self.assertLessEqual(self.scryfall_get.call_count, 6)

    def test_prints(self):
        """Printings with set icon, prices per finish and owned quantities."""
        self.register(BOLT_SLD, finish='foil', quantity=2)

        data = self.get(f'{BASE}/scryfall/prints/', {'name': 'Lightning Bolt'}).data

        self.assertEqual(data['name'], 'Lightning Bolt')
        self.assertTrue(data['prices_available'])
        self.assertEqual(len(data['prints']), 4)

        sld = next(p for p in data['prints'] if p['id'] == BOLT_SLD)
        self.assertEqual(sld['set'], 'sld')
        self.assertTrue(sld['set_icon'].startswith('https://svgs.scryfall.io/'))
        self.assertEqual(sld['finishes'], ['nonfoil', 'foil'])
        self.assertEqual(sld['prices']['nonfoil']['value'], '7.72')
        self.assertEqual(sld['prices']['foil']['value'], '8.75')
        self.assertEqual(sld['prices']['foil']['metric'], 'avg30')
        self.assertFalse(sld['prices']['foil']['fallback'])
        self.assertEqual(sld['owned'], {'foil': 2.0})
        self.assertTrue(sld['images'][0]['normal'].startswith('https://cards.scryfall.io/'))
        self.assertIn('idProduct=905721', sld['cardmarket_uri'])

        plst = next(p for p in data['prints'] if p['id'] == BOLT_PLST)
        self.assertEqual(plst['owned'], {})

    def test_prints_double_faced(self):
        """Double-faced cards have one image per face."""
        data = self.get(f'{BASE}/scryfall/prints/', {'name': 'Delver of Secrets'}).data
        delver = next(p for p in data['prints'] if p['id'] == DELVER_INR)

        self.assertEqual(len(delver['images']), 2)
        self.assertIn('//', delver['oracle_text'])

    def test_prints_errors(self):
        """Missing name: 400; unknown card: 404."""
        self.get(f'{BASE}/scryfall/prints/', expected_code=400)
        self.get(f'{BASE}/scryfall/prints/', {'name': 'No Such Card'}, expected_code=404)


class RegisterTest(ApiTestBase):
    """Registering cards and sealed products through the API."""

    def test_register(self):
        """Parts, price and stock are created; the setup runs automatically."""
        data = self.register(BOLT_SLD, finish='foil', quantity=3, condition='EX', language='IT').data

        self.assertTrue(data['created_part'])
        self.assertTrue(data['created_stock_item'])
        self.assertEqual(data['part']['name'], 'Lightning Bolt [SLD #2579] (Foil)')
        self.assertEqual(data['oracle']['name'], 'Lightning Bolt')
        self.assertEqual(data['price']['value'], '8.75')
        self.assertEqual(data['stock_item']['quantity'], 3)
        self.assertEqual(data['stock_item']['batch'], 'EX-IT')
        self.assertEqual(data['stock_item']['location']['name'], 'Binder A')

        again = self.register(BOLT_SLD, finish='foil', quantity=1, condition='EX', language='IT').data
        self.assertFalse(again['created_part'])
        self.assertFalse(again['created_stock_item'])
        self.assertEqual(again['stock_item']['quantity'], 4)

    def test_defaults(self):
        """Condition / language default to the plugin settings."""
        data = self.register(BOLT_SLD).data
        self.assertEqual(data['stock_item']['batch'], 'NM-EN')

    def test_errors(self):
        """Invalid input is reported with 4xx codes."""
        self.register(BOLT_PLST, finish='foil', expected_code=400)
        self.register('00000000-0000-0000-0000-000000000000', expected_code=404)
        self.register('not-a-uuid', expected_code=400)
        self.register(location=self.shelf.pk, expected_code=400)
        self.register(quantity=0, expected_code=400)
        self.register(condition='XX', expected_code=400)

    def test_sealed(self):
        """Sealed search and registration."""
        data = self.get(f'{BASE}/sealed/search/', {'q': 'eldraine booster'}).data

        self.assertTrue(data['available'])
        self.assertEqual(len(data['results']), 1)

        booster = data['results'][0]
        self.assertEqual(booster['id_product'], SEALED_BOOSTER)
        self.assertEqual(booster['price']['value'], '7.53')
        # Sealed products have no 30-day average: 'avg' is not a fallback for them
        self.assertEqual(booster['price']['metric'], 'avg')
        self.assertFalse(booster['price']['fallback'])
        self.assertEqual(booster['owned'], 0)

        result = self.post(
            f'{BASE}/sealed/register/',
            {'id_product': SEALED_BOOSTER, 'quantity': 2, 'location': self.binder_b.pk},
            max_query_count=1500,
        ).data
        self.assertEqual(result['part']['name'], 'Wilds of Eldraine Draft Booster')
        self.assertEqual(result['stock_item']['quantity'], 2)

        data = self.get(f'{BASE}/sealed/search/', {'q': 'eldraine booster'}).data
        self.assertEqual(data['results'][0]['owned'], 2)

        self.post(
            f'{BASE}/sealed/register/',
            {'id_product': 1, 'quantity': 1, 'location': self.binder_b.pk},
            expected_code=400,
        )


class StockApiTest(ApiTestBase):
    """Listing and moving MtG stock."""

    def setUp(self):
        """Register cards, plus an unrelated (non-MtG) stock item."""
        super().setUp()

        self.nm = self.register(BOLT_SLD, quantity=4).data['stock_item']['pk']
        self.lp = self.register(BOLT_SLD, quantity=2, condition='LP').data['stock_item']['pk']
        self.delver = self.register(DELVER_INR, finish='foil', location=self.binder_b.pk).data[
            'stock_item'
        ]['pk']

        resistor = Part.objects.create(name='Resistor 10k', component=True)
        self.resistor = StockItem.objects.create(
            part=resistor, quantity=100, location=self.binder_a
        )

    def test_list(self):
        """Only MtG items are listed, with filters and totals."""
        data = self.get(f'{BASE}/stock/').data

        pks = sorted(item['pk'] for item in data['results'])
        self.assertEqual(pks, sorted([self.nm, self.lp, self.delver]))
        self.assertEqual(data['count'], 3)
        self.assertEqual(data['totals']['quantity'], 7)
        # 6 x 7.72 (non-foil Bolt) + 1 x 11.26 (foil Delver)
        self.assertEqual(data['totals']['value'], '57.58')

        item = next(i for i in data['results'] if i['pk'] == self.lp)
        self.assertEqual(item['condition'], 'LP')
        self.assertEqual(item['language'], 'EN')
        self.assertEqual(item['part']['set'], 'sld')
        self.assertEqual(item['part']['finish'], 'nonfoil')
        self.assertEqual(item['unit_price'], '7.72')
        self.assertEqual(item['location']['name'], 'Binder A')

        data = self.get(f'{BASE}/stock/', {'location': self.binder_b.pk}).data
        self.assertEqual([i['pk'] for i in data['results']], [self.delver])

        # Cascading through the (structural) parent
        self.assertEqual(self.get(f'{BASE}/stock/', {'location': self.shelf.pk}).data['count'], 3)

        data = self.get(f'{BASE}/stock/', {'exclude_location': self.binder_b.pk}).data
        self.assertEqual(data['count'], 2)

        self.assertEqual(self.get(f'{BASE}/stock/', {'finish': 'foil'}).data['count'], 1)
        self.assertEqual(self.get(f'{BASE}/stock/', {'kind': 'sealed'}).data['count'], 0)
        self.assertEqual(self.get(f'{BASE}/stock/', {'search': 'delver'}).data['count'], 1)
        self.assertEqual(self.get(f'{BASE}/stock/', {'search': 'bolt LP'}).data['count'], 1)
        self.assertEqual(self.get(f'{BASE}/stock/', {'search': 'resistor'}).data['count'], 0)

        page = self.get(f'{BASE}/stock/', {'limit': 1, 'offset': 1}).data
        self.assertEqual(len(page['results']), 1)
        self.assertEqual(page['count'], 3)

    def test_move(self):
        """Partial moves, merging by condition, and validation."""
        url = f'{BASE}/stock/move/'

        data = self.post(
            url,
            {
                'items': [{'pk': self.nm, 'quantity': 1}, {'pk': self.lp, 'quantity': 2}],
                'location': self.binder_b.pk,
                'notes': 'Deck building',
            },
            expected_code=200,
        ).data

        self.assertEqual(data['moved'], 2)
        self.assertEqual(data['location']['name'], 'Binder B')

        # Move another NM copy: merged with the first one
        data = self.post(
            url, {'items': [{'pk': self.nm, 'quantity': 1}], 'location': self.binder_b.pk}, expected_code=200
        ).data
        self.assertEqual(data['merged'], 1)

        in_b = {
            (i.part.name, i.batch): i.quantity for i in StockItem.objects.filter(location=self.binder_b)
        }
        self.assertEqual(in_b[('Lightning Bolt [SLD #2579]', 'NM-EN')], 2)
        self.assertEqual(in_b[('Lightning Bolt [SLD #2579]', 'LP-EN')], 2)
        self.assertEqual(StockItem.objects.get(pk=self.nm).quantity, 2)

        # Non-MtG items cannot be moved here
        self.post(
            url,
            {'items': [{'pk': self.resistor.pk, 'quantity': 1}], 'location': self.binder_b.pk},
            expected_code=400,
        )

        # Too many / structural destination / empty list
        self.post(url, {'items': [{'pk': self.nm, 'quantity': 99}], 'location': self.binder_b.pk}, expected_code=400)
        self.post(url, {'items': [{'pk': self.nm, 'quantity': 1}], 'location': self.shelf.pk}, expected_code=400)
        self.post(url, {'items': [], 'location': self.binder_b.pk}, expected_code=400)

    def test_move_without_merge(self):
        """merge=false keeps separate stock items."""
        url = f'{BASE}/stock/move/'

        for _ in range(2):
            self.post(
                url,
                {'items': [{'pk': self.nm, 'quantity': 1}], 'location': self.binder_b.pk, 'merge': False},
                expected_code=200,
            )

        self.assertEqual(
            StockItem.objects.filter(
                location=self.binder_b, batch='NM-EN', part__name__startswith='Lightning Bolt'
            ).count(),
            2,
        )


class UserInterfaceTest(ApiTestBase):
    """UI features offered to the frontend."""

    def features(self, feature_type, **params):
        """Features of this plugin of a type."""
        data = self.get(f'/api/plugins/ui/features/{feature_type}/', params).data
        return [f for f in data if f.get('plugin_name') == SLUG]

    def test_routes_and_navigation(self):
        """Two pages, linked from the header."""
        routes = self.features('route')
        self.assertEqual(sorted(r['options']['path'] for r in routes), ['add', 'move'])
        self.assertTrue(all(r['source'].endswith('Page') for r in routes))

        navigation = self.features('navigation')
        self.assertEqual(
            sorted(n['options']['url'] for n in navigation),
            [f'plugin/{SLUG}/add', f'plugin/{SLUG}/move'],
        )

        self.set_roles()
        self.assertEqual(self.features('route'), [])

    def test_static_files(self):
        """The built frontend is collected, and InvenTree picks the hashed files from the manifest."""
        from plugin.staticfiles import copy_plugin_static_files

        static_root = tempfile.mkdtemp(prefix='cards_mtg_static_')
        self.addCleanup(shutil.rmtree, static_root, ignore_errors=True)

        with override_settings(STATIC_ROOT=static_root):
            copy_plugin_static_files(SLUG, check_reload=False)
            sources = {r['options']['path']: r['source'] for r in self.features('route')}

        self.assertRegex(sources['add'], r'/plugins/cards-mtg/AddCardsPage-[\w-]+\.js:RenderAddPage$')
        self.assertRegex(sources['move'], r'/plugins/cards-mtg/MoveCardsPage-[\w-]+\.js:RenderMovePage$')

        # The shared chunk is next to the entries
        name = re.search(r'AddCardsPage-[\w-]+\.js', sources['add']).group(0)
        folder = Path(static_root, 'plugins', SLUG)
        bundle = (folder / name).read_text(encoding='utf-8')
        chunk = re.search(r'\./(assets/components-[\w-]+\.js)', bundle).group(1)
        self.assertTrue((folder / chunk).read_bytes())

    def test_location_panel(self):
        """The panel shows on locations with MtG stock or an MtG container type."""
        empty = StockLocation.objects.create(name='Drawer')

        self.assertEqual(
            self.features('panel', target_model='stocklocation', target_id=self.binder_a.pk), []
        )

        self.register(BOLT_SLD)

        panels = self.features('panel', target_model='stocklocation', target_id=self.binder_a.pk)
        self.assertEqual(len(panels), 1)
        self.assertEqual(panels[0]['context']['location'], self.binder_a.pk)
        self.assertTrue(panels[0]['context']['can_move'])

        # The structural parent shows it too (cards below it)
        self.assertEqual(
            len(self.features('panel', target_model='stocklocation', target_id=self.shelf.pk)), 1
        )

        self.assertEqual(
            self.features('panel', target_model='stocklocation', target_id=empty.pk), []
        )

        empty.location_type = StockLocationType.objects.get(name='Binder')
        empty.save()

        self.assertEqual(
            len(self.features('panel', target_model='stocklocation', target_id=empty.pk)), 1
        )

        # Not on other pages
        self.assertEqual(self.features('panel', target_model='part', target_id=1), [])
