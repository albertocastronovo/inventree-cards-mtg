"""Market prices: resolve them from the Cardmarket data, and store them in InvenTree.

Each card / sealed part has one SupplierPart from the 'Cardmarket' supplier,
whose quantity-1 price break (in EUR) is the market price. InvenTree's own
pricing then uses it (supplier price -> overall price -> template rollups).
A snapshot is also kept in the part metadata, for the plugin's own pages.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

import structlog
from django.utils import timezone

from .. import constants as C
from ..clients.cardmarket import CardmarketStore
from .config import get_bool, get_setting

logger = structlog.get_logger('inventree')

CENT = Decimal('0.01')


@dataclass
class Price:
    """A resolved market price."""

    value: Decimal
    metric: str
    source: str  # 'cardmarket' or 'scryfall'
    guide_date: Optional[str] = None
    fallback: bool = False  # not the configured metric (or not from the price guide)

    def as_dict(self) -> dict:
        """Serializable representation."""
        return {
            'value': str(self.value),
            'currency': C.CURRENCY,
            'metric': self.metric,
            'source': self.source,
            'guide_date': self.guide_date,
            'fallback': self.fallback,
        }


def _decimal(value) -> Optional[Decimal]:
    if value in (None, ''):
        return None

    try:
        value = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except Exception:
        return None

    return value if value > 0 else None


def price_metric() -> str:
    """The configured Cardmarket metric (default: 30-day average)."""
    metric = str(get_setting('PRICE_METRIC', 'avg30'))
    valid = [m for m, _ in C.PRICE_METRICS]
    return metric if metric in valid else 'avg30'


def resolve_price(
    cardmarket_id,
    finish: str = C.FINISH_NONFOIL,
    scryfall_prices: Optional[dict] = None,
    row: Optional[dict] = None,
    store: Optional[CardmarketStore] = None,
    guide_date: Optional[str] = None,
    sealed: bool = False,
) -> Optional[Price]:
    """Resolve the market price of a product.

    Order: configured metric, then (if fallback is enabled) the other averages
    and the trend price, then Scryfall's EUR price (which is Cardmarket's trend).
    Sealed products have no time-window averages in the price guide: for them
    the configured 30/7/1-day average is replaced by the overall average.

    Arguments:
        cardmarket_id: Cardmarket product ID (may be None)
        finish: 'nonfoil', 'foil' or 'etched' (foil columns are used for foil / etched)
        scryfall_prices: The 'prices' dict of a Scryfall card (optional)
        row: Price guide row (optional; looked up in the store otherwise)
        store: CardmarketStore to use (optional)
        guide_date: Price guide creation date (optional; read from the store otherwise)
        sealed: True for sealed products
    """
    metric = price_metric()

    if sealed and metric in C.WINDOW_METRICS:
        metric = C.SEALED_METRIC

    fallback = get_bool('PRICE_FALLBACK', True)
    suffix = '_foil' if finish in C.FOIL_FINISHES else ''

    order = [metric]

    if fallback:
        order += [m for m in C.PRICE_FALLBACK_ORDER if m != metric]

    if row is None and cardmarket_id:
        store = store or CardmarketStore()
        row = store.get_prices(cardmarket_id)

        if row and guide_date is None:
            guide_date = store.meta().get('created_at')

    if row:
        for name in order:
            value = _decimal(row.get(name + suffix))

            if value is not None:
                return Price(value, name, 'cardmarket', guide_date, fallback=name != metric)

    if fallback and scryfall_prices:
        key = 'eur_foil' if suffix else 'eur'
        value = _decimal(scryfall_prices.get(key))

        if value is not None:
            return Price(value, 'trend', 'scryfall', None, fallback=True)

    return None


def supplier_sku(cardmarket_id, finish: str = C.FINISH_NONFOIL) -> str:
    """SKU of the Cardmarket supplier part."""
    if not cardmarket_id:
        return 'CM-UNKNOWN'

    code = C.FINISH_CODES.get(finish, '')
    return f'CM-{cardmarket_id}' + (f'-{code}' if code else '')


def supplier_link(cardmarket_id, name: str = '') -> str:
    """Link to the product on Cardmarket."""
    from urllib.parse import quote_plus

    if cardmarket_id:
        return C.CARDMARKET_PRODUCT_URL.format(id=int(cardmarket_id))

    return C.CARDMARKET_SEARCH_URL.format(q=quote_plus(name))


def ensure_supplier_part(part, supplier, cardmarket_id, finish: str):
    """Get or create the Cardmarket supplier part of a part."""
    from company.models import SupplierPart

    sku = supplier_sku(cardmarket_id, finish)
    link = supplier_link(cardmarket_id, part.name)
    label = C.FINISHES.get(finish, '') if finish in C.FOIL_FINISHES else ''
    description = f'Cardmarket market price{f" ({label})" if label else ""}'

    supplier_part = SupplierPart.objects.filter(part=part, supplier=supplier).first()

    if supplier_part is None:
        supplier_part = SupplierPart(
            part=part, supplier=supplier, SKU=sku, link=link, description=description
        )
        supplier_part.save()
    elif supplier_part.SKU != sku or supplier_part.link != link:
        supplier_part.SKU = sku
        supplier_part.link = link
        supplier_part.save()

    return supplier_part


def apply_price(part, price: Optional[Price], supplier, cardmarket_id, finish: str) -> bool:
    """Store a market price against a part.

    Returns:
        True if the stored price changed
    """
    from company.models import SupplierPriceBreak
    from djmoney.money import Money
    from part.models import Part

    supplier_part = ensure_supplier_part(part, supplier, cardmarket_id, finish)

    changed = False

    if price is not None:
        price_break = SupplierPriceBreak.objects.filter(
            part=supplier_part, quantity=1
        ).first()

        money = Money(price.value, C.CURRENCY)

        if price_break is None:
            SupplierPriceBreak.objects.create(part=supplier_part, quantity=1, price=money)
            changed = True
        elif price_break.price != money:
            price_break.price = money
            price_break.save()
            changed = True

    # Metadata snapshot (written with update(), without triggering a full part save)
    metadata = dict(part.metadata or {})
    info = dict(metadata.get(C.META_KEY) or {})

    if price is not None:
        info['price'] = {**price.as_dict(), 'updated': timezone.now().isoformat()}
    elif 'price' in info:
        info['price'] = {**info['price'], 'stale': True}

    metadata[C.META_KEY] = info

    if metadata != (part.metadata or {}):
        Part.objects.filter(pk=part.pk).update(metadata=metadata)
        part.metadata = metadata

    return changed


def leaf_parts():
    """All card / sealed parts managed by the plugin."""
    from part.models import Part

    return Part.objects.filter(**{f'metadata__{C.META_KEY}__kind__in': list(C.LEAF_KINDS)})


def refresh_all_prices() -> dict:
    """Re-price all MtG parts from the local Cardmarket data."""
    from .bootstrap import get_structure

    structure = get_structure()

    if structure is None:
        return {'checked': 0, 'updated': 0, 'missing': 0, 'error': 'not set up'}

    store = CardmarketStore()
    guide_date = store.meta().get('created_at') if store.exists() else None

    parts = list(leaf_parts())
    ids = [(p.metadata or {}).get(C.META_KEY, {}).get('cardmarket_id') for p in parts]
    rows = store.get_many([i for i in ids if i]) if store.exists() else {}

    checked = updated = missing = 0

    for part in parts:
        info = (part.metadata or {}).get(C.META_KEY, {})
        cardmarket_id = info.get('cardmarket_id')
        finish = info.get('finish', C.FINISH_NONFOIL)

        row = rows.get(int(cardmarket_id)) if cardmarket_id else None

        price = resolve_price(
            cardmarket_id,
            finish,
            scryfall_prices=info.get('scryfall_prices'),
            row=row or {},
            guide_date=guide_date,
            sealed=info.get('kind') == C.KIND_SEALED,
        )

        checked += 1

        if price is None:
            missing += 1

        try:
            if apply_price(part, price, structure.supplier, cardmarket_id, finish):
                updated += 1
        except Exception:
            logger.exception('cards-mtg: could not update the price of part %s', part.pk)

    logger.info(
        'cards-mtg: prices checked=%s updated=%s missing=%s', checked, updated, missing
    )

    return {'checked': checked, 'updated': updated, 'missing': missing}
