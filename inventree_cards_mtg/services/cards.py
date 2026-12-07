"""Register MtG card printings as InvenTree parts and stock.

Part hierarchy (InvenTree template / variant inheritance):

    MtG Card                          (base template)
      Lightning Bolt                  (oracle template: one per card name)
        Lightning Bolt [MSC #806]           (printing x finish: the parts with stock)
        Lightning Bolt [MSC #806] (Foil)

register_printing() is the single entry point used by the API, and is meant to be
reused by future batch imports / card recognition.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from django.core.exceptions import ValidationError
from django.db import transaction

from .. import constants as C
from ..clients import scryfall
from .bootstrap import Structure, require_structure
from .parts import (
    attach_image,
    find_part,
    image_size,
    save_part,
    set_parameters,
    share_image,
    update_metadata,
)
from .pricing import Price, apply_price, resolve_price
from .stock import add_copies, batch_code


@dataclass
class Registration:
    """Result of registering copies of a printing."""

    part: object
    oracle: object
    stock_item: object
    created_part: bool
    created_stock_item: bool
    price: Optional[Price]


def _mana_value(card: dict) -> str:
    cmc = card.get('cmc')

    if cmc is None:
        return ''

    cmc = Decimal(str(cmc))
    return f'{cmc.normalize():f}'


def oracle_parameters(card: dict) -> dict:
    """Parameters which are the same for every printing of a card."""
    return {
        C.P_TYPE_LINE: scryfall.type_line(card),
        C.P_MANA_COST: scryfall.mana_cost(card),
        C.P_MANA_VALUE: _mana_value(card),
        C.P_COLORS: scryfall.color_string(scryfall.colors(card)),
        C.P_COLOR_IDENTITY: scryfall.color_string(card.get('color_identity')),
    }


def printing_parameters(card: dict, finish: str) -> dict:
    """Parameters of a printing part."""
    return {
        **oracle_parameters(card),
        C.P_SET_CODE: str(card.get('set', '')).upper(),
        C.P_SET_NAME: card.get('set_name', ''),
        C.P_COLLECTOR_NUMBER: card.get('collector_number', ''),
        C.P_RARITY: C.RARITIES.get(card.get('rarity', ''), ''),
        C.P_FINISH: C.FINISHES.get(finish, ''),
        C.P_RELEASE_DATE: card.get('released_at', ''),
    }


def printing_name(card: dict, finish: str) -> str:
    """Part name of a printing, e.g. 'Lightning Bolt [MSC #806] (Foil)'."""
    suffix = f' [{str(card.get("set", "")).upper()} #{card.get("collector_number", "")}]'

    if finish in C.FOIL_FINISHES:
        suffix += f' ({C.FINISHES[finish]})'

    name = card.get('name', '')
    room = 100 - len(suffix)

    if len(name) > room:
        name = name[: room - 1].rstrip() + '…'

    return name + suffix


def printing_ipn(card: dict, finish: str) -> str:
    """IPN of a printing, e.g. 'MSC-806-F'."""
    code = C.FINISH_CODES.get(finish, '')
    ipn = f'{str(card.get("set", "")).upper()}-{card.get("collector_number", "")}'
    return (ipn + (f'-{code}' if code else ''))[:100]


def _keywords(card: dict) -> str:
    values = [
        str(card.get('set', '')).upper(),
        card.get('set_name', ''),
        card.get('collector_number', ''),
        card.get('artist', ''),
    ]
    return ' '.join(v for v in values if v)[:250]


def _scryfall_link(card: dict) -> str:
    uri = card.get('scryfall_uri') or ''
    return uri.split('?')[0][:2000]


def get_or_create_oracle(card: dict, structure: Structure):
    """Return the oracle-level template part of a card (creating it if needed)."""
    from part.models import Part

    oracle_id = scryfall.oracle_id(card)

    if not oracle_id:
        raise ValidationError('The card has no oracle ID')

    part = find_part(kind=C.KIND_ORACLE, oracle_id=oracle_id)

    if part is not None:
        return part, False

    name = card.get('name', '')[:100]
    description = ' · '.join(
        v for v in [scryfall.type_line(card), scryfall.mana_cost(card)] if v
    )[:250]

    part = Part(
        name=name,
        category=structure.cards,
        variant_of=structure.card_base,
        is_template=True,
        description=description,
        purchaseable=False,
        salable=False,
        component=False,
        assembly=False,
        trackable=False,
        testable=False,
        virtual=False,
        active=True,
        link=f'https://scryfall.com/search?q=oracleid%3A{oracle_id}&unique=prints',
        metadata={C.META_KEY: {'kind': C.KIND_ORACLE, 'oracle_id': oracle_id}},
    )

    save_part(part, [name, f'{name} (MtG)'[:100], f'{name} (MtG {oracle_id[:8]})'[:100]])
    set_parameters(part, oracle_parameters(card))

    return part, True


def get_or_create_printing(card: dict, finish: str, oracle, structure: Structure):
    """Return the part of a printing x finish (creating it if needed)."""
    from part.models import Part

    scryfall_id = card['id']

    part = find_part(kind=C.KIND_PRINTING, scryfall_id=scryfall_id, finish=finish)

    if part is not None:
        return part, False

    rarity = C.RARITIES.get(card.get('rarity', ''), card.get('rarity', ''))
    description = ' · '.join(
        v for v in [card.get('set_name', ''), rarity, scryfall.type_line(card)] if v
    )[:250]

    part = Part(
        name=printing_name(card, finish),
        IPN=printing_ipn(card, finish),
        category=structure.cards,
        variant_of=oracle,
        is_template=False,
        description=description,
        keywords=_keywords(card),
        link=_scryfall_link(card),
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
                'kind': C.KIND_PRINTING,
                'scryfall_id': scryfall_id,
                'oracle_id': scryfall.oracle_id(card),
                'name': card.get('name', ''),
                'set': str(card.get('set', '')).lower(),
                'set_name': card.get('set_name', ''),
                'collector_number': card.get('collector_number', ''),
                'rarity': card.get('rarity', ''),
                'finish': finish,
                'lang': card.get('lang', ''),
                'cardmarket_id': card.get('cardmarket_id'),
                'scryfall_prices': card.get('prices') or {},
            }
        },
    )

    name = part.name
    save_part(part, [name, f'{name} ({card.get("lang", "en").upper()})'[:100]])
    set_parameters(part, printing_parameters(card, finish))

    return part, True


def attach_card_images(card: dict, part, oracle) -> bool:
    """Download the card image for a new printing part, and share it with the oracle part."""
    size = image_size()

    if size is None or part.image:
        return False

    faces = scryfall.image_uris(card)

    if not faces:
        return False

    url = faces[0].get(size) or faces[0].get('normal')
    basename = f'mtg_{card.get("set", "")}_{card.get("collector_number", "")}'
    basename = ''.join(c if c.isalnum() or c in '-_' else '_' for c in basename)

    if not attach_image(part, url, basename):
        return False

    share_image(oracle, part)
    return True


def register_printing(
    card: dict,
    finish: str,
    quantity,
    location,
    user,
    condition: str = 'NM',
    language: str = 'EN',
    purchase_price=None,
    notes: str = '',
) -> Registration:
    """Register copies of a card printing.

    Arguments:
        card: Scryfall card object (fetched server-side)
        finish: 'nonfoil', 'foil' or 'etched' (must be one of the card's finishes)
        quantity: Number of copies
        location: StockLocation to put the copies in
        user: User performing the registration
        condition: Card condition code (e.g. 'NM')
        language: Language code (e.g. 'EN')
        purchase_price: Optional price paid per copy (EUR)
        notes: Optional notes for the stock history
    """
    if finish not in (card.get('finishes') or [C.FINISH_NONFOIL]):
        raise ValidationError(f"This printing is not available in finish '{finish}'")

    if location is None:
        raise ValidationError('A location is required')

    if location.structural:
        raise ValidationError(f"'{location.name}' is a structural location")

    structure = require_structure(user=user)

    with transaction.atomic():
        oracle, _ = get_or_create_oracle(card, structure)
        part, created = get_or_create_printing(card, finish, oracle, structure)

    if not created:
        # Keep the latest Scryfall data (used as price fallback)
        update_metadata(
            part,
            {
                'scryfall_prices': card.get('prices') or {},
                'cardmarket_id': card.get('cardmarket_id'),
            },
        )

    attach_card_images(card, part, oracle)

    price = resolve_price(card.get('cardmarket_id'), finish, card.get('prices'))
    apply_price(part, price, structure.supplier, card.get('cardmarket_id'), finish)

    stock_item, created_item = add_copies(
        part,
        location,
        quantity,
        user,
        batch=batch_code(condition, language),
        item_metadata={'condition': condition, 'language': language},
        purchase_price=purchase_price,
        notes=notes,
    )

    part.refresh_from_db()

    return Registration(part, oracle, stock_item, created, created_item, price)


def owned_quantities(scryfall_ids: list[str]) -> dict:
    """In-stock quantity of each printing / finish: {scryfall_id: {finish: quantity}}."""
    from django.db.models import Sum

    from part.models import Part
    from stock.models import StockItem

    if not scryfall_ids:
        return {}

    parts = Part.objects.filter(
        **{
            f'metadata__{C.META_KEY}__kind': C.KIND_PRINTING,
            f'metadata__{C.META_KEY}__scryfall_id__in': list(scryfall_ids),
        }
    )

    info = {p.pk: (p.metadata or {}).get(C.META_KEY, {}) for p in parts}

    totals = (
        StockItem.objects.filter(part__in=list(info.keys()))
        .filter(StockItem.IN_STOCK_FILTER)
        .values('part')
        .annotate(total=Sum('quantity'))
    )

    result: dict = {}

    for row in totals:
        meta = info.get(row['part'], {})
        sid = meta.get('scryfall_id')
        finish = meta.get('finish', C.FINISH_NONFOIL)

        if sid:
            result.setdefault(sid, {})
            result[sid][finish] = result[sid].get(finish, 0) + float(row['total'] or 0)

    return result
