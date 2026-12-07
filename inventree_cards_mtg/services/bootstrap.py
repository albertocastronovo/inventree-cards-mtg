"""Create (idempotently) the InvenTree structure used for MtG cards.

- Part categories:   Magic: The Gathering (structural) > Cards / Sealed Products
- Base templates:    'MtG Card' and 'MtG Sealed Product'
- Parameter templates (prefixed 'MTG '), linked to the categories
- Supplier:          'Cardmarket' (holds the market price of each card)
- Stock location types for card containers (Binder, Deck Box, ...)

The IDs of the created objects are stored in the plugin settings, so the user
can rename (or move) them afterwards without breaking the plugin.
"""

from dataclasses import dataclass

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from .. import constants as C
from .config import get_model_setting, set_setting


@dataclass
class Structure:
    """The InvenTree objects the plugin works with."""

    root: object
    cards: object
    sealed: object
    card_base: object
    sealed_base: object
    supplier: object


def _get_category(setting_key: str, name: str, parent, description: str, structural: bool):
    from part.models import PartCategory

    category = get_model_setting(setting_key, PartCategory)

    if category is None:
        category = PartCategory.objects.filter(name=name, parent=parent).first()

    if category is None:
        category = PartCategory(
            name=name, parent=parent, description=description, structural=structural
        )
        category.save()

    return category


def _get_base_part(setting_key: str, name: str, category, base_type: str, description: str):
    from part.models import Part

    part = get_model_setting(setting_key, Part)

    if part is None:
        part = Part.objects.filter(
            **{
                f'metadata__{C.META_KEY}__kind': C.KIND_BASE,
                f'metadata__{C.META_KEY}__type': base_type,
            }
        ).first()

    if part is None:
        part = Part(
            name=name,
            category=category,
            description=description,
            is_template=True,
            purchaseable=False,
            salable=False,
            component=False,
            assembly=False,
            trackable=False,
            testable=False,
            virtual=False,
            active=True,
            metadata={C.META_KEY: {'kind': C.KIND_BASE, 'type': base_type}},
        )
        part.save()

    return part


def _get_supplier():
    from company.models import Company

    supplier = get_model_setting('CARDMARKET_SUPPLIER', Company)

    if supplier is None:
        supplier = Company.objects.filter(name='Cardmarket', is_supplier=True).first()

    if supplier is None:
        supplier = Company(
            name='Cardmarket',
            description='Cardmarket price guide (market prices, EUR)',
            website='https://www.cardmarket.com',
            is_supplier=True,
            is_customer=False,
            is_manufacturer=False,
            currency=C.CURRENCY,
        )
        supplier.save()

    return supplier


def ensure_selection_lists() -> dict:
    """Create the selection lists used by the rarity / finish parameters."""
    from common.models import SelectionList, SelectionListEntry

    values = {
        C.SELECTION_RARITY: list(C.RARITIES.values()),
        C.SELECTION_FINISH: list(C.FINISHES.values()),
    }

    lists = {}

    for name, entries in values.items():
        selection, _ = SelectionList.objects.get_or_create(
            name=name, defaults={'description': f'Magic: The Gathering - {name[4:]}'}
        )

        for value in entries:
            SelectionListEntry.objects.get_or_create(
                list=selection, value=value, defaults={'label': value}
            )

        lists[name] = selection

    return lists


def ensure_parameter_templates() -> dict:
    """Create the parameter templates; returns {name: ParameterTemplate}."""
    from common.models import ParameterTemplate
    from part.models import Part

    lists = ensure_selection_lists()
    part_type = ContentType.objects.get_for_model(Part)

    templates = {}

    for name, (description, list_name) in C.PARAMETER_TEMPLATES.items():
        template = ParameterTemplate.objects.filter(name__iexact=name).first()

        if template is None:
            template = ParameterTemplate(
                name=name,
                description=description,
                model_type=part_type,
                selectionlist=lists.get(list_name) if list_name else None,
            )
            template.save()

        templates[name] = template

    return templates


def _link_category_parameters(category, templates: dict, names: list):
    from part.models import PartCategoryParameterTemplate

    for name in names:
        PartCategoryParameterTemplate.objects.get_or_create(
            category=category, template=templates[name]
        )


def ensure_location_types():
    """Create the stock location types for card containers."""
    from stock.models import StockLocationType

    for name, (description, icon) in C.LOCATION_TYPES.items():
        StockLocationType.objects.get_or_create(
            name=name, defaults={'description': description, 'icon': icon}
        )


@transaction.atomic
def ensure_structure(user=None) -> Structure:
    """Create whatever is missing and return the structure."""
    root = _get_category(
        'ROOT_CATEGORY',
        'Magic: The Gathering',
        None,
        'Magic: The Gathering collection',
        structural=True,
    )
    cards = _get_category(
        'CARDS_CATEGORY',
        'Cards',
        root,
        'Single cards: one part per printing and finish',
        structural=False,
    )
    sealed = _get_category(
        'SEALED_CATEGORY',
        'Sealed Products',
        root,
        'Boosters, displays, decks and other sealed products',
        structural=False,
    )

    templates = ensure_parameter_templates()
    _link_category_parameters(cards, templates, C.CARD_PARAMETERS)
    _link_category_parameters(sealed, templates, C.SEALED_PARAMETERS)

    card_base = _get_base_part(
        'CARD_BASE_PART',
        'MtG Card',
        cards,
        'card',
        'Base template for all Magic: The Gathering cards',
    )
    sealed_base = _get_base_part(
        'SEALED_BASE_PART',
        'MtG Sealed Product',
        sealed,
        'sealed',
        'Base template for all Magic: The Gathering sealed products',
    )

    supplier = _get_supplier()

    ensure_location_types()

    for key, obj in (
        ('ROOT_CATEGORY', root),
        ('CARDS_CATEGORY', cards),
        ('SEALED_CATEGORY', sealed),
        ('CARD_BASE_PART', card_base),
        ('SEALED_BASE_PART', sealed_base),
        ('CARDMARKET_SUPPLIER', supplier),
    ):
        set_setting(key, obj.pk, user=user)

    return Structure(root, cards, sealed, card_base, sealed_base, supplier)


def get_structure() -> Structure | None:
    """Return the configured structure, or None if setup has not been run (or is broken)."""
    from company.models import Company
    from part.models import Part, PartCategory

    values = [
        get_model_setting('ROOT_CATEGORY', PartCategory),
        get_model_setting('CARDS_CATEGORY', PartCategory),
        get_model_setting('SEALED_CATEGORY', PartCategory),
        get_model_setting('CARD_BASE_PART', Part),
        get_model_setting('SEALED_BASE_PART', Part),
        get_model_setting('CARDMARKET_SUPPLIER', Company),
    ]

    if any(v is None for v in values):
        return None

    return Structure(*values)


def require_structure(user=None) -> Structure:
    """Return the structure, creating it first if needed."""
    return get_structure() or ensure_structure(user=user)
