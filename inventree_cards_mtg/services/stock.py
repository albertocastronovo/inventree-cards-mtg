"""Stock operations for MtG cards: add copies, list, and move between containers."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .. import constants as C
from .config import get_model_setting

DEFAULT_NOTE = 'MtG Cards plugin'


def batch_code(condition: str, language: str) -> str:
    """Batch code used for card copies, e.g. 'NM-EN'."""
    return f'{condition}-{language}'.upper()


def parse_batch(batch: str) -> tuple[str, str]:
    """Split a batch code into (condition, language); empty strings if not a card batch."""
    conditions = {code for code, _ in C.CONDITIONS}
    languages = {code for code, _ in C.LANGUAGES}

    parts = (batch or '').upper().split('-', 1)

    if len(parts) == 2 and parts[0] in conditions and parts[1] in languages:
        return parts[0], parts[1]

    return '', ''


def mtg_category_ids() -> list[int]:
    """IDs of the MtG root category and all its subcategories."""
    from part.models import PartCategory

    root = get_model_setting('ROOT_CATEGORY', PartCategory)

    if root is None:
        return []

    return list(root.get_descendants(include_self=True).values_list('pk', flat=True))


def mtg_stock_queryset():
    """All stock items of parts below the MtG root category."""
    from stock.models import StockItem

    return StockItem.objects.filter(part__category__in=mtg_category_ids())


def in_stock_filter() -> Q:
    """Filter for stock items which are 'in stock'."""
    from stock.models import StockItem

    return StockItem.IN_STOCK_FILTER


def _status_key(item):
    return (item.status, getattr(item, 'status_custom_key', None))


def _mergeable(item) -> bool:
    try:
        return item.is_in_stock() and not item.serialized and item.can_merge()
    except Exception:
        return False


def add_copies(
    part,
    location,
    quantity,
    user,
    batch: str = '',
    item_metadata: Optional[dict] = None,
    purchase_price=None,
    notes: str = '',
):
    """Add copies of a part to a location.

    If an identical stock item (same part, batch and status) is already in that
    location, its quantity is increased; otherwise a new stock item is created.

    Returns:
        (stock_item, created)
    """
    from stock.models import StockItem
    from stock.status_codes import StockStatus

    quantity = Decimal(quantity)
    notes = notes or f'Added via {DEFAULT_NOTE}'

    batch_filter = Q(batch=batch) if batch else (Q(batch='') | Q(batch__isnull=True))

    candidates = (
        StockItem.objects.filter(part=part, location=location)
        .filter(batch_filter)
        .filter(status=StockStatus.OK.value)
        .order_by('pk')
    )

    with transaction.atomic():
        for candidate in candidates:
            if _mergeable(candidate) and not getattr(candidate, 'status_custom_key', None):
                candidate.add_stock(quantity, user, notes=notes)
                candidate.refresh_from_db()
                return candidate, False

        item = StockItem(
            part=part,
            location=location,
            quantity=quantity,
            batch=batch,
            metadata={C.META_KEY: item_metadata} if item_metadata else None,
        )

        if purchase_price is not None:
            from djmoney.money import Money

            item.purchase_price = Money(Decimal(purchase_price), C.CURRENCY)

        item.save(user=user, notes=notes)

    return item, True


def validate_move_items(raw_items: list[dict]) -> list[tuple]:
    """Validate a list of {'pk', 'quantity'} dicts against the MtG stock.

    Returns:
        A list of (StockItem, Decimal quantity) tuples
    """
    queryset = mtg_stock_queryset()
    pks = [item.get('pk') for item in raw_items]
    items = {item.pk: item for item in queryset.filter(pk__in=pks)}

    result = []
    errors = []
    seen = set()

    for entry in raw_items:
        pk = entry.get('pk')
        item = items.get(pk)

        if item is None:
            errors.append(f'Stock item {pk} is not an MtG stock item')
            continue

        if pk in seen:
            errors.append(f'Stock item {pk} is listed twice')
            continue

        seen.add(pk)

        try:
            quantity = Decimal(str(entry.get('quantity', item.quantity)))
        except (InvalidOperation, TypeError, ValueError):
            errors.append(f'Invalid quantity for stock item {pk}')
            continue

        if quantity <= 0:
            errors.append(f'Quantity for stock item {pk} must be greater than zero')
        elif quantity > item.quantity:
            errors.append(
                f'Only {item.quantity.normalize():f} available for stock item {pk} ({item.part.name})'
            )
        else:
            result.append((item, quantity))

    if errors:
        raise ValidationError(errors)

    return result


def merge_identical(location, part_ids, user, notes: str = '') -> int:
    """Merge identical copies (same part, batch, status) in a location.

    InvenTree's own merge ignores the batch code, so it would merge e.g. a
    Near Mint copy into a Played one: this only merges matching batches.

    Returns:
        The number of stock items merged away
    """
    from stock.models import StockItem

    items = StockItem.objects.filter(location=location, part_id__in=part_ids).order_by('pk')

    groups = defaultdict(list)

    for item in items:
        if _mergeable(item):
            key = (item.part_id, item.batch or '', _status_key(item), item.supplier_part_id)
            groups[key].append(item)

    merged = 0

    for group in groups.values():
        if len(group) > 1:
            target, others = group[0], group[1:]
            target.merge_stock_items(
                others,
                user=user,
                location=location,
                notes=notes or f'Merged identical copies ({DEFAULT_NOTE})',
            )
            merged += len(others)

    return merged


def move_items(items: list[tuple], location, user, notes: str = '', merge: bool = True) -> dict:
    """Move stock items (partially or fully) to a location.

    Arguments:
        items: list of (StockItem, quantity) tuples, see validate_move_items()
        location: Destination StockLocation
        user: User performing the move
        notes: Notes for the stock history
        merge: Merge identical copies in the destination afterwards
    """
    if location is None:
        raise ValidationError('A destination location is required')

    if location.structural:
        raise ValidationError(f"'{location.name}' is a structural location")

    moved = 0
    total = Decimal(0)
    touched = set()
    notes = notes or f'Moved via {DEFAULT_NOTE}'

    with transaction.atomic():
        for item, quantity in items:
            if item.location_id == location.pk:
                continue

            if not item.move(location, notes, user, quantity=quantity):
                raise ValidationError(f'Could not move stock item {item.pk} ({item.part.name})')

            moved += 1
            total += quantity
            touched.add(item.part_id)

        merged = merge_identical(location, touched, user) if merge and touched else 0

    return {'moved': moved, 'quantity': str(total.normalize()), 'merged': merged}
