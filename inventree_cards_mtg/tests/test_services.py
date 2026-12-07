"""Tests for setup, registration, pricing and stock moves (service layer)."""

from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError

from common.models import Parameter, ParameterTemplate
from company.models import SupplierPart, SupplierPriceBreak
from InvenTree.unit_test import InvenTreeTestCase
from part.models import Part, PartCategory
from stock.models import StockItem, StockLocation, StockLocationType

from .. import constants as C
from ..services import bootstrap, pricing
from ..services.cards import printing_ipn, printing_name, register_printing
from ..services.config import get_setting, set_setting
from ..services.sealed import register_sealed
from ..services.stock import merge_identical, move_items, validate_move_items
from .helpers import (
    BOLT_PLST,
    BOLT_SLC_FOIL,
    BOLT_SLD,
    DELVER_INR,
    SEALED_BOOSTER,
    ExternalServicesMixin,
    load_plugin,
)


def parameters(part) -> dict:
    """Parameters of a part as {name: value}."""
    content_type = ContentType.objects.get_for_model(Part)
    return {
        p.template.name: p.data
        for p in Parameter.objects.filter(model_type=content_type, model_id=part.pk)
    }


def market_price(part):
    """The Cardmarket price break of a part (or None)."""
    supplier_part = SupplierPart.objects.filter(part=part).first()

    if supplier_part is None:
        return None

    price_break = SupplierPriceBreak.objects.filter(part=supplier_part, quantity=1).first()
    return price_break.price if price_break else None


class ServiceTestBase(ExternalServicesMixin, InvenTreeTestCase):
    """Common setup: two binders."""

    roles = 'all'

    @classmethod
    def setUpTestData(cls):
        """Activate the plugin and create some locations."""
        super().setUpTestData()
        load_plugin()

        cls.storage = StockLocation.objects.create(name='Shelf', structural=True)
        cls.binder_a = StockLocation.objects.create(name='Binder A', parent=cls.storage)
        cls.binder_b = StockLocation.objects.create(name='Binder B', parent=cls.storage)


class BootstrapTest(ServiceTestBase):
    """The InvenTree structure created by the setup."""

    def test_structure(self):
        """Setup creates categories, templates, parameters, supplier and location types."""
        self.assertIsNone(bootstrap.get_structure())

        structure = bootstrap.ensure_structure(user=self.user)

        self.assertEqual(structure.root.name, 'Magic: The Gathering')
        self.assertTrue(structure.root.structural)
        self.assertEqual(structure.cards.parent, structure.root)
        self.assertEqual(structure.sealed.parent, structure.root)

        self.assertTrue(structure.card_base.is_template)
        self.assertEqual(structure.card_base.category, structure.cards)
        self.assertTrue(structure.sealed_base.is_template)

        self.assertTrue(structure.supplier.is_supplier)
        self.assertEqual(structure.supplier.currency, 'EUR')

        for name in C.PARAMETER_TEMPLATES:
            self.assertTrue(ParameterTemplate.objects.filter(name=name).exists(), name)

        rarity = ParameterTemplate.objects.get(name=C.P_RARITY)
        self.assertEqual(
            sorted(rarity.get_choices()), sorted(C.RARITIES.values())
        )

        self.assertEqual(
            structure.cards.parameter_templates.count(), len(C.CARD_PARAMETERS)
        )

        for name in C.LOCATION_TYPES:
            self.assertTrue(StockLocationType.objects.filter(name=name).exists())

        # IDs are stored in the plugin settings
        self.assertEqual(int(get_setting('ROOT_CATEGORY')), structure.root.pk)
        self.assertEqual(int(get_setting('CARDMARKET_SUPPLIER')), structure.supplier.pk)
        self.assertIsNotNone(bootstrap.get_structure())

    def test_idempotent(self):
        """Running the setup twice creates nothing new; renamed objects are kept."""
        first = bootstrap.ensure_structure()

        first.cards.name = 'My MtG singles'
        first.cards.save()

        counts = (
            PartCategory.objects.count(),
            Part.objects.count(),
            ParameterTemplate.objects.count(),
            StockLocationType.objects.count(),
        )

        second = bootstrap.ensure_structure()

        self.assertEqual(second.cards.pk, first.cards.pk)
        self.assertEqual(second.cards.name, 'My MtG singles')
        self.assertEqual(
            counts,
            (
                PartCategory.objects.count(),
                Part.objects.count(),
                ParameterTemplate.objects.count(),
                StockLocationType.objects.count(),
            ),
        )

    def test_reuses_existing_parameter_template(self):
        """An existing template with the same name is reused, not duplicated."""
        ParameterTemplate.objects.create(name='mtg rarity', description='mine')
        bootstrap.ensure_structure()
        self.assertEqual(ParameterTemplate.objects.filter(name__iexact=C.P_RARITY).count(), 1)


class RegisterCardTest(ServiceTestBase):
    """Registering card printings."""

    def register(self, scryfall_id, finish='nonfoil', quantity=1, location=None, **kwargs):
        """Register copies of a fixture card."""
        return register_printing(
            self.card(scryfall_id),
            finish,
            quantity,
            location or self.binder_a,
            self.user,
            **kwargs,
        )

    def test_hierarchy(self):
        """Base template > oracle template > printing x finish."""
        result = self.register(BOLT_SLD, quantity=3)
        structure = bootstrap.get_structure()

        part = result.part
        oracle = result.oracle

        self.assertTrue(result.created_part)
        self.assertEqual(part.name, 'Lightning Bolt [SLD #2579]')
        self.assertEqual(part.IPN, 'SLD-2579')
        self.assertFalse(part.is_template)
        self.assertTrue(part.purchaseable)
        self.assertEqual(part.variant_of, oracle)
        self.assertEqual(part.category, structure.cards)

        self.assertEqual(oracle.name, 'Lightning Bolt')
        self.assertTrue(oracle.is_template)
        self.assertEqual(oracle.variant_of, structure.card_base)

        info = part.metadata[C.META_KEY]
        self.assertEqual(info['kind'], C.KIND_PRINTING)
        self.assertEqual(info['scryfall_id'], BOLT_SLD)
        self.assertEqual(info['cardmarket_id'], 905721)
        self.assertEqual(info['finish'], 'nonfoil')

        params = parameters(part)
        self.assertEqual(params[C.P_SET_CODE], 'SLD')
        self.assertEqual(params[C.P_COLLECTOR_NUMBER], '2579')
        self.assertEqual(params[C.P_FINISH], 'Non-foil')
        self.assertEqual(params[C.P_COLORS], 'R')
        self.assertEqual(params[C.P_MANA_COST], '{R}')
        self.assertEqual(params[C.P_MANA_VALUE], '1')
        self.assertIn('Instant', params[C.P_TYPE_LINE])

        self.assertEqual(parameters(oracle)[C.P_MANA_COST], '{R}')

        # Image downloaded once, shared with the oracle template
        self.assertTrue(part.image)
        oracle.refresh_from_db()
        self.assertEqual(oracle.image.name, part.image.name)

        # Stock: one item with condition / language batch code
        item = result.stock_item
        self.assertEqual(item.quantity, 3)
        self.assertEqual(item.batch, 'NM-EN')
        self.assertEqual(item.location, self.binder_a)
        self.assertEqual(item.metadata[C.META_KEY], {'condition': 'NM', 'language': 'EN'})

        # Template stock rolls up through the hierarchy
        self.assertEqual(oracle.get_stock_count(), 3)
        self.assertEqual(structure.card_base.get_stock_count(), 3)

    def test_finishes_are_separate_parts(self):
        """Foil and non-foil copies of a printing are different parts with their own price."""
        nonfoil = self.register(BOLT_SLD, 'nonfoil')
        foil = self.register(BOLT_SLD, 'foil')

        self.assertNotEqual(nonfoil.part.pk, foil.part.pk)
        self.assertEqual(nonfoil.oracle.pk, foil.oracle.pk)
        self.assertEqual(foil.part.name, 'Lightning Bolt [SLD #2579] (Foil)')
        self.assertEqual(foil.part.IPN, 'SLD-2579-F')

        self.assertEqual(market_price(nonfoil.part).amount, Decimal('7.72'))
        self.assertEqual(market_price(foil.part).amount, Decimal('8.75'))
        self.assertEqual(str(market_price(foil.part).currency), 'EUR')

        self.assertEqual(nonfoil.price.metric, 'avg30')
        self.assertEqual(nonfoil.price.source, 'cardmarket')

        supplier_part = SupplierPart.objects.get(part=foil.part)
        self.assertEqual(supplier_part.SKU, 'CM-905721-F')
        self.assertIn('idProduct=905721', supplier_part.link)

        self.assertEqual(
            foil.part.metadata[C.META_KEY]['price']['value'], '8.75'
        )

    def test_unavailable_finish(self):
        """A finish the printing does not exist in is refused."""
        with self.assertRaises(ValidationError):
            self.register(BOLT_PLST, 'foil')

        with self.assertRaises(ValidationError):
            self.register(BOLT_SLC_FOIL, 'nonfoil')

    def test_structural_location(self):
        """Copies cannot be put in a structural location."""
        with self.assertRaises(ValidationError):
            self.register(BOLT_SLD, location=self.storage)

    def test_existing_stock_is_increased(self):
        """Same part, location and condition: the existing stock item grows."""
        first = self.register(BOLT_SLD, quantity=2)
        second = self.register(BOLT_SLD, quantity=3)

        self.assertFalse(second.created_part)
        self.assertFalse(second.created_stock_item)
        self.assertEqual(second.stock_item.pk, first.stock_item.pk)
        self.assertEqual(second.stock_item.quantity, 5)
        self.assertEqual(StockItem.objects.filter(part=first.part).count(), 1)

        # Image downloaded only once
        self.assertEqual(self.download_image.call_count, 1)

    def test_condition_and_location_keep_items_apart(self):
        """Different condition / language / location: separate stock items."""
        nm = self.register(BOLT_SLD)
        lp = self.register(BOLT_SLD, condition='LP')
        it = self.register(BOLT_SLD, language='IT')
        other = self.register(BOLT_SLD, location=self.binder_b)

        pks = {nm.stock_item.pk, lp.stock_item.pk, it.stock_item.pk, other.stock_item.pk}
        self.assertEqual(len(pks), 4)
        self.assertEqual(lp.stock_item.batch, 'LP-EN')
        self.assertEqual(it.stock_item.batch, 'NM-IT')

    def test_purchase_price(self):
        """The optional price paid is stored on the (new) stock item, in EUR."""
        result = self.register(BOLT_SLD, purchase_price=Decimal('4.50'))
        self.assertEqual(result.stock_item.purchase_price.amount, Decimal('4.50'))
        self.assertEqual(str(result.stock_item.purchase_price.currency), 'EUR')

    def test_double_faced_card(self):
        """Transform cards: name with both faces, front image, joined mana costs."""
        result = self.register(DELVER_INR, 'foil')

        self.assertTrue(result.part.name.startswith('Delver of Secrets // Insectile Aberration'))
        self.assertTrue(result.part.image)
        self.assertIn('scryfall.io', self.download_image.call_args[0][0])
        self.assertEqual(market_price(result.part).amount, Decimal('11.26'))
        self.assertEqual(parameters(result.part)[C.P_COLORS], 'U')

    def test_no_cardmarket_id(self):
        """A printing without Cardmarket ID (and no Scryfall price) still registers, unpriced."""
        result = self.register(BOLT_SLC_FOIL, 'foil')

        self.assertIsNone(result.price)
        self.assertIsNone(market_price(result.part))
        self.assertEqual(SupplierPart.objects.get(part=result.part).SKU, 'CM-UNKNOWN')

    def test_name_clash_with_other_part(self):
        """An unrelated part with the card name does not block (or get used as) the oracle template."""
        lamp = Part.objects.create(name='Lightning Bolt', description='A lamp', component=True)

        result = self.register(BOLT_SLD)
        self.assertNotEqual(result.oracle.pk, lamp.pk)
        self.assertTrue(result.oracle.is_template)
        self.assertTrue(result.oracle.name.startswith('Lightning Bolt'))

    def test_ipn_pattern(self):
        """An IPN pattern which accepts our IPNs works; one which rejects them gives a clear error."""
        from common.settings import set_global_setting

        bootstrap.ensure_structure()  # base templates have no IPN

        set_global_setting('PART_IPN_REGEX', '^[A-Z0-9]+-')

        with self.assertRaises(ValidationError):
            # The oracle template has no IPN
            self.register(BOLT_SLD)

        set_global_setting('PART_IPN_REGEX', '')
        oracle = self.register(BOLT_PLST).oracle

        set_global_setting('PART_IPN_REGEX', '^[A-Z0-9]+-')
        result = self.register(BOLT_SLD)
        self.assertEqual(result.part.IPN, 'SLD-2579')
        self.assertEqual(result.oracle.pk, oracle.pk)

    def test_images_disabled(self):
        """IMAGE_SIZE = none: no download."""
        set_setting('IMAGE_SIZE', 'none')
        result = self.register(BOLT_SLD)
        self.assertFalse(result.part.image)
        self.download_image.assert_not_called()

    def test_name_helpers(self):
        """Long names are shortened to fit the 100 character limit."""
        card = {'name': 'X' * 120, 'set': 'abc', 'collector_number': '12★'}
        name = printing_name(card, 'etched')

        self.assertEqual(len(name), 100)
        self.assertTrue(name.endswith('… [ABC #12★] (Etched)'))
        self.assertEqual(printing_ipn(card, 'etched'), 'ABC-12★-E')


class PricingTest(ServiceTestBase):
    """Resolving and refreshing market prices."""

    def test_metric_and_fallbacks(self):
        """avg30 first; the fallback chain when it is missing; Scryfall last."""
        price = pricing.resolve_price(905721, 'nonfoil')
        self.assertEqual((price.value, price.metric, price.fallback), (Decimal('7.72'), 'avg30', False))
        self.assertEqual(price.guide_date, '2026-12-05T21:14:31+0100')

        # A product without avg30 / avg7, looked up as a card: fallback chain
        price = pricing.resolve_price(SEALED_BOOSTER, 'nonfoil')
        self.assertEqual((price.value, price.metric, price.fallback), (Decimal('7.53'), 'avg', True))

        # As a sealed product, 'avg' is the primary metric (no window averages)
        price = pricing.resolve_price(SEALED_BOOSTER, 'nonfoil', sealed=True)
        self.assertEqual((price.value, price.metric, price.fallback), (Decimal('7.53'), 'avg', False))
        self.assertFalse(price.as_dict()['fallback'])

        # Unknown product: Scryfall's EUR (trend) price
        price = pricing.resolve_price(1, 'foil', {'eur': '1.00', 'eur_foil': '2.345'})
        self.assertEqual((price.value, price.source, price.fallback), (Decimal('2.35'), 'scryfall', True))

        self.assertIsNone(pricing.resolve_price(None, 'nonfoil', {'eur': None}))

        # Other metric
        set_setting('PRICE_METRIC', 'trend')
        price = pricing.resolve_price(905721, 'foil')
        self.assertEqual((price.value, price.metric), (Decimal('6.02'), 'trend'))

        # No fallback: strictly the chosen metric
        set_setting('PRICE_METRIC', 'avg30')
        set_setting('PRICE_FALLBACK', False)
        self.assertIsNone(pricing.resolve_price(SEALED_BOOSTER, 'nonfoil'))
        self.assertIsNone(pricing.resolve_price(1, 'nonfoil', {'eur': '1.00'}))

        # ... but sealed products are still priced (their primary metric is 'avg')
        price = pricing.resolve_price(SEALED_BOOSTER, 'nonfoil', sealed=True)
        self.assertEqual((price.value, price.metric), (Decimal('7.53'), 'avg'))

    def test_refresh_updates_changed_prices_only(self):
        """refresh_all_prices() re-prices from the store and skips unchanged prices."""
        result = register_printing(
            self.card(BOLT_SLD), 'nonfoil', 1, self.binder_a, self.user
        )
        part = result.part

        summary = pricing.refresh_all_prices()
        self.assertEqual(summary, {'checked': 1, 'updated': 0, 'missing': 0})

        # The market moves: change the stored price break
        price_break = SupplierPriceBreak.objects.get(part__part=part)
        price_break.price = price_break.price * 2
        price_break.save()

        summary = pricing.refresh_all_prices()
        self.assertEqual(summary['updated'], 1)
        self.assertEqual(market_price(part).amount, Decimal('7.72'))

    def test_refresh_without_setup(self):
        """Nothing to do before the setup has run."""
        self.assertEqual(pricing.refresh_all_prices()['checked'], 0)


class SealedTest(ServiceTestBase):
    """Registering sealed products."""

    def test_register_sealed(self):
        """A sealed product becomes a variant of the sealed base template."""
        result = register_sealed(SEALED_BOOSTER, 6, self.binder_a, self.user)
        structure = bootstrap.get_structure()

        self.assertEqual(result.part.name, 'Wilds of Eldraine Draft Booster')
        self.assertEqual(result.part.variant_of, structure.sealed_base)
        self.assertEqual(result.part.category, structure.sealed)
        self.assertEqual(result.part.IPN, f'CM-{SEALED_BOOSTER}')
        self.assertEqual(parameters(result.part)[C.P_PRODUCT_TYPE], 'Magic Booster')
        self.assertEqual(market_price(result.part).amount, Decimal('7.53'))
        self.assertEqual(result.stock_item.quantity, 6)
        self.assertEqual(result.stock_item.batch, '')

        again = register_sealed(SEALED_BOOSTER, 1, self.binder_a, self.user)
        self.assertEqual(again.part.pk, result.part.pk)
        self.assertEqual(again.stock_item.pk, result.stock_item.pk)
        self.assertEqual(again.stock_item.quantity, 7)

    def test_unknown_product(self):
        """Products which are not in the sealed catalogue are refused."""
        with self.assertRaises(ValidationError):
            register_sealed(905721, 1, self.binder_a, self.user)


class MoveTest(ServiceTestBase):
    """Moving cards between containers."""

    def setUp(self):
        """Register some cards in binder A."""
        super().setUp()

        self.nm = register_printing(
            self.card(BOLT_SLD), 'nonfoil', 4, self.binder_a, self.user
        ).stock_item
        self.lp = register_printing(
            self.card(BOLT_SLD), 'nonfoil', 2, self.binder_a, self.user, condition='LP'
        ).stock_item

    def test_partial_move_and_merge(self):
        """Moving part of a stack splits it; identical copies merge in the destination."""
        result = move_items(validate_move_items([{'pk': self.nm.pk, 'quantity': 1}]), self.binder_b, self.user)
        self.assertEqual(result['moved'], 1)

        self.nm.refresh_from_db()
        self.assertEqual(self.nm.quantity, 3)
        self.assertEqual(self.nm.location, self.binder_a)

        # Move another copy: merged into the one already in binder B
        result = move_items(validate_move_items([{'pk': self.nm.pk, 'quantity': 1}]), self.binder_b, self.user)
        self.assertEqual(result['merged'], 1)

        in_b = StockItem.objects.filter(location=self.binder_b)
        self.assertEqual(in_b.count(), 1)
        self.assertEqual(in_b.first().quantity, 2)
        self.assertEqual(in_b.first().batch, 'NM-EN')

    def test_different_conditions_are_not_merged(self):
        """NM and LP copies stay separate items after a move."""
        move_items(
            validate_move_items([
                {'pk': self.nm.pk, 'quantity': 4},
                {'pk': self.lp.pk, 'quantity': 2},
            ]),
            self.binder_b,
            self.user,
        )

        in_b = StockItem.objects.filter(location=self.binder_b).order_by('batch')
        self.assertEqual([(i.batch, i.quantity) for i in in_b], [('LP-EN', 2), ('NM-EN', 4)])
        self.assertFalse(StockItem.objects.filter(location=self.binder_a).exists())

    def test_no_merge(self):
        """merge=False keeps the moved items separate."""
        register_printing(self.card(BOLT_SLD), 'nonfoil', 1, self.binder_b, self.user)

        move_items(validate_move_items([{'pk': self.nm.pk, 'quantity': 1}]), self.binder_b, self.user, merge=False)
        self.assertEqual(StockItem.objects.filter(location=self.binder_b).count(), 2)

        self.assertEqual(merge_identical(self.binder_b, [self.nm.part_id], self.user), 1)
        self.assertEqual(StockItem.objects.filter(location=self.binder_b).count(), 1)

    def test_validation(self):
        """Non-MtG items, excessive quantities and structural targets are refused."""
        other_part = Part.objects.create(name='Resistor 10k', component=True)
        resistor = StockItem.objects.create(part=other_part, quantity=100, location=self.binder_a)

        with self.assertRaises(ValidationError):
            validate_move_items([{'pk': resistor.pk, 'quantity': 1}])

        with self.assertRaises(ValidationError):
            validate_move_items([{'pk': self.nm.pk, 'quantity': 5}])

        with self.assertRaises(ValidationError):
            validate_move_items([{'pk': self.nm.pk, 'quantity': 0}])

        with self.assertRaises(ValidationError):
            validate_move_items([{'pk': self.nm.pk, 'quantity': 1}, {'pk': self.nm.pk, 'quantity': 1}])

        with self.assertRaises(ValidationError):
            move_items(validate_move_items([{'pk': self.nm.pk, 'quantity': 1}]), self.storage, self.user)

        # Nothing moved
        self.nm.refresh_from_db()
        self.assertEqual((self.nm.quantity, self.nm.location), (4, self.binder_a))
