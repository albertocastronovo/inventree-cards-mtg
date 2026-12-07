"""Register sealed products (from the Cardmarket catalogue) as parts and stock.

    MtG Sealed Product                 (base template)
      Dominaria United Draft Booster   (one part per Cardmarket product)
"""

from dataclasses import dataclass
from typing import Optional

from django.core.exceptions import ValidationError
from django.db import transaction

from .. import constants as C
from ..clients.cardmarket import CardmarketStore
from .bootstrap import require_structure
from .parts import find_part, save_part, set_parameters
from .pricing import Price, apply_price, resolve_price, supplier_link
from .stock import add_copies


@dataclass
class SealedRegistration:
    """Result of registering a sealed product."""

    part: object
    stock_item: object
    created_part: bool
    created_stock_item: bool
    price: Optional[Price]


def get_or_create_sealed(product: dict, structure):
    """Return the part of a Cardmarket sealed product (creating it if needed)."""
    from part.models import Part

    id_product = int(product['id_product'])

    part = find_part(kind=C.KIND_SEALED, cardmarket_id=id_product)

    if part is not None:
        return part, False

    name = product['name'][:100]

    part = Part(
        name=name,
        IPN=f'CM-{id_product}',
        category=structure.sealed,
        variant_of=structure.sealed_base,
        is_template=False,
        description=(product.get('category_name') or 'Sealed product')[:250],
        link=supplier_link(id_product),
        purchaseable=True,
        salable=True,
        component=False,
        assembly=False,
        trackable=False,
        testable=False,
        virtual=False,
        active=True,
        metadata={
            C.META_KEY: {
                'kind': C.KIND_SEALED,
                'cardmarket_id': id_product,
                'category_name': product.get('category_name', ''),
                'id_expansion': product.get('id_expansion'),
                'finish': C.FINISH_NONFOIL,
            }
        },
    )

    save_part(part, [name, f'{name[:90]} (CM {id_product})'])
    set_parameters(part, {C.P_PRODUCT_TYPE: product.get('category_name', '')})

    return part, True


def register_sealed(
    id_product,
    quantity,
    location,
    user,
    purchase_price=None,
    notes: str = '',
    store: Optional[CardmarketStore] = None,
) -> SealedRegistration:
    """Register copies of a sealed product from the Cardmarket catalogue."""
    store = store or CardmarketStore()
    product = store.get_sealed(id_product)

    if product is None:
        raise ValidationError('Unknown Cardmarket sealed product')

    if location is None:
        raise ValidationError('A location is required')

    if location.structural:
        raise ValidationError(f"'{location.name}' is a structural location")

    structure = require_structure(user=user)

    with transaction.atomic():
        part, created = get_or_create_sealed(product, structure)

    price = resolve_price(product['id_product'], C.FINISH_NONFOIL, store=store, sealed=True)
    apply_price(part, price, structure.supplier, product['id_product'], C.FINISH_NONFOIL)

    stock_item, created_item = add_copies(
        part,
        location,
        quantity,
        user,
        batch='',
        purchase_price=purchase_price,
        notes=notes,
    )

    part.refresh_from_db()

    return SealedRegistration(part, stock_item, created, created_item, price)


def owned_sealed(ids: list[int]) -> dict:
    """In-stock quantity of sealed products: {cardmarket_id: quantity}."""
    from django.db.models import Sum

    from part.models import Part
    from stock.models import StockItem

    if not ids:
        return {}

    parts = Part.objects.filter(
        **{
            f'metadata__{C.META_KEY}__kind': C.KIND_SEALED,
            f'metadata__{C.META_KEY}__cardmarket_id__in': list(ids),
        }
    )
    by_part = {p.pk: (p.metadata or {}).get(C.META_KEY, {}).get('cardmarket_id') for p in parts}

    totals = (
        StockItem.objects.filter(part__in=list(by_part.keys()))
        .filter(StockItem.IN_STOCK_FILTER)
        .values('part')
        .annotate(total=Sum('quantity'))
    )

    return {by_part[row['part']]: float(row['total'] or 0) for row in totals}
