"""Record (trimmed) real Scryfall / Cardmarket responses as test fixtures.

Usage (from the repository root):

    python scripts/capture_fixtures.py

Writes JSON files into inventree_cards_mtg/tests/fixtures/. Re-run it to check
that the external APIs still return the shapes the plugin expects.
"""

import json
import re
import sys
import time
from pathlib import Path

import requests

UA = {'User-Agent': 'inventree-cards-mtg/fixtures', 'Accept': 'application/json'}
API = 'https://api.scryfall.com'
PRICE_GUIDE_URL = (
    'https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_1.json'
)
SEALED_URL = 'https://downloads.s3.cardmarket.com/productCatalog/productList/products_nonsingles_1.json'

OUT = Path(__file__).resolve().parent.parent / 'inventree_cards_mtg' / 'tests' / 'fixtures'


def get(url, params=None):
    time.sleep(0.15)
    response = requests.get(url, params=params, headers=UA, timeout=60)
    response.raise_for_status()
    return response.json()


def save(name, data):
    path = OUT / name
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding='utf-8')
    print(f'wrote {path.relative_to(OUT.parent.parent.parent)} ({path.stat().st_size} bytes)')


def prints(name):
    data = get(
        f'{API}/cards/search',
        {
            'q': f'!"{name}" game:paper',
            'unique': 'prints',
            'order': 'released',
            'dir': 'desc',
            'include_variations': 'true',
        },
    )
    return data['data']


def pick(cards, count):
    """Keep a varied selection: with/without cardmarket id, foil/non-foil."""
    chosen = []

    def add(card):
        if card and card not in chosen:
            chosen.append(card)

    add(next((c for c in cards if c.get('cardmarket_id') and set(c['finishes']) >= {'foil', 'nonfoil'}), None))
    add(next((c for c in cards if c.get('cardmarket_id') and c['finishes'] == ['nonfoil']), None))
    add(next((c for c in cards if not c.get('cardmarket_id')), None))

    for card in cards:
        if len(chosen) >= count:
            break
        add(card)

    return chosen


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    save('scryfall_autocomplete.json', get(f'{API}/cards/autocomplete', {'q': 'lightnin'}))
    save('scryfall_named_fuzzy.json', get(f'{API}/cards/named', {'fuzzy': 'lightnin bolt'}))

    bolts = pick(prints('Lightning Bolt'), 4)
    save('scryfall_prints_lightning_bolt.json', {'object': 'list', 'has_more': False, 'data': bolts})

    delvers = [c for c in prints('Delver of Secrets') if c.get('card_faces') and c.get('cardmarket_id')][:2]
    save('scryfall_prints_delver.json', {'object': 'list', 'has_more': False, 'data': delvers})

    codes = {c['set'] for c in bolts + delvers}
    all_sets = get(f'{API}/sets')['data']
    save('scryfall_sets.json', {'object': 'list', 'has_more': False, 'data': [s for s in all_sets if s['code'] in codes]})

    sealed = get(SEALED_URL)
    boosters = [p for p in sealed['products'] if re.search(r'Draft Booster$', p['name'])][-3:]
    displays = [p for p in sealed['products'] if p['categoryName'] == 'Magic Display'][-2:]
    sealed_keep = boosters + displays
    save('cardmarket_nonsingles.json', {**{k: v for k, v in sealed.items() if k != 'products'}, 'products': sealed_keep})

    ids = {c['cardmarket_id'] for c in bolts + delvers if c.get('cardmarket_id')}
    ids |= {p['idProduct'] for p in sealed_keep}

    guide = requests.get(PRICE_GUIDE_URL, headers=UA, timeout=120).json()
    entries = [e for e in guide['priceGuides'] if e['idProduct'] in ids]
    save('cardmarket_price_guide.json', {'version': guide['version'], 'createdAt': guide['createdAt'], 'priceGuides': entries})

    missing = ids - {e['idProduct'] for e in entries}

    if missing:
        print('note: no price guide entry for', sorted(missing))

    return 0


if __name__ == '__main__':
    sys.exit(main())
