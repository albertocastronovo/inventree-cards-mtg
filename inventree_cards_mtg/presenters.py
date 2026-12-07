"""Turn cards, parts and stock items into the JSON shapes used by the frontend."""

from decimal import Decimal
from typing import Optional

from . import constants as C
from .clients import scryfall
from .services.parts import image_url, part_summary
from .services.pricing import resolve_price
from .services.stock import parse_batch


def _oracle_text(card: dict) -> str:
    if card.get('oracle_text'):
        return card['oracle_text']

    texts = [face.get('oracle_text', '') for face in scryfall.card_faces(card)]
    return '\n//\n'.join(t for t in texts if t)


def print_summary(card: dict, sets: dict, rows: dict, owned: dict, guide_date) -> dict:
    """Describe one printing for the gallery / detail pane."""
    cardmarket_id = card.get('cardmarket_id')
    row = rows.get(int(cardmarket_id), {}) if cardmarket_id else {}
    finishes = card.get('finishes') or [C.FINISH_NONFOIL]
    set_info = sets.get(str(card.get('set', '')).lower(), {})

    prices = {}

    for finish in finishes:
        price = resolve_price(
            cardmarket_id, finish, card.get('prices'), row=row, guide_date=guide_date
        )
        prices[finish] = price.as_dict() if price else None

    images = [
        {size: uris.get(size) for size in ('small', 'normal', 'large')}
        for uris in scryfall.image_uris(card)
    ]

    return {
        'id': card.get('id'),
        'name': card.get('name', ''),
        'set': card.get('set', ''),
        'set_name': card.get('set_name', ''),
        'set_type': card.get('set_type', ''),
        'set_icon': set_info.get('icon_svg_uri', ''),
        'collector_number': card.get('collector_number', ''),
        'rarity': card.get('rarity', ''),
        'released_at': card.get('released_at', ''),
        'lang': card.get('lang', ''),
        'finishes': finishes,
        'promo': bool(card.get('promo')),
        'full_art': bool(card.get('full_art')),
        'frame_effects': card.get('frame_effects') or [],
        'border_color': card.get('border_color', ''),
        'artist': card.get('artist', ''),
        'type_line': scryfall.type_line(card),
        'mana_cost': scryfall.mana_cost(card),
        'oracle_text': _oracle_text(card),
        'images': images,
        'scryfall_uri': (card.get('scryfall_uri') or '').split('?')[0],
        'cardmarket_id': cardmarket_id,
        'cardmarket_uri': (
            C.CARDMARKET_PRODUCT_URL.format(id=cardmarket_id) if cardmarket_id else ''
        ),
        'prices': prices,
        'owned': owned.get(card.get('id'), {}),
    }


def location_summary(location) -> Optional[dict]:
    """Small description of a stock location."""
    if location is None:
        return None

    return {
        'pk': location.pk,
        'name': location.name,
        'pathstring': location.pathstring,
    }


def stock_summary(item) -> dict:
    """Describe a stock item for the stock tables."""
    part = item.part
    info = (part.metadata or {}).get(C.META_KEY, {})
    item_info = (item.metadata or {}).get(C.META_KEY, {}) if item.metadata else {}

    condition = item_info.get('condition', '')
    language = item_info.get('language', '')

    if not condition or not language:
        condition, language = parse_batch(item.batch)

    price = (info.get('price') or {}).get('value')

    return {
        'pk': item.pk,
        'quantity': float(item.quantity),
        'batch': item.batch or '',
        'condition': condition,
        'language': language,
        'location': location_summary(item.location),
        'part': {
            'pk': part.pk,
            'name': part.name,
            'IPN': part.IPN,
            'thumbnail': image_url(part, 'thumbnail'),
            'image': image_url(part),
            'kind': info.get('kind', ''),
            'card_name': info.get('name', part.name),
            'set': info.get('set', ''),
            'set_name': info.get('set_name', ''),
            'collector_number': info.get('collector_number', ''),
            'rarity': info.get('rarity', ''),
            'finish': info.get('finish', ''),
            'scryfall_id': info.get('scryfall_id', ''),
            'cardmarket_id': info.get('cardmarket_id'),
            'category_name': info.get('category_name', ''),
        },
        'unit_price': price,
        'currency': C.CURRENCY,
    }


def registration_summary(result, location) -> dict:
    """Describe the result of a registration."""
    item = result.stock_item

    data = {
        'part': part_summary(result.part),
        'stock_item': {
            'pk': item.pk,
            'quantity': float(item.quantity),
            'batch': item.batch or '',
            'location': location_summary(location),
        },
        'created_part': result.created_part,
        'created_stock_item': result.created_stock_item,
        'price': result.price.as_dict() if result.price else None,
    }

    if getattr(result, 'oracle', None) is not None:
        data['oracle'] = part_summary(result.oracle)

    return data


def stock_totals(queryset) -> dict:
    """Total quantity, number of entries and market value of a stock queryset."""
    from part.models import Part

    rows = list(queryset.values_list('quantity', 'part_id'))
    part_ids = {part_id for _, part_id in rows}

    prices = {}

    for pk, metadata in Part.objects.filter(pk__in=part_ids).values_list('pk', 'metadata'):
        value = ((metadata or {}).get(C.META_KEY, {}).get('price') or {}).get('value')

        if value:
            prices[pk] = Decimal(str(value))

    quantity = Decimal(0)
    value = Decimal(0)

    for qty, part_id in rows:
        quantity += qty
        value += qty * prices.get(part_id, Decimal(0))

    return {
        'items': len(rows),
        'quantity': float(quantity),
        'value': str(value.quantize(Decimal('0.01'))),
        'currency': C.CURRENCY,
    }
