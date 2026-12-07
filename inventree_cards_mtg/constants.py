"""Constants shared by the plugin backend."""

from . import PLUGIN_VERSION

SLUG = 'cards-mtg'

# Key used in the 'metadata' JSON field of parts and stock items
META_KEY = 'cards_mtg'

USER_AGENT = f'inventree-cards-mtg/{PLUGIN_VERSION}'

CURRENCY = 'EUR'

# Part "kinds" stored in part metadata
KIND_BASE = 'base'
KIND_ORACLE = 'oracle'
KIND_PRINTING = 'printing'
KIND_SEALED = 'sealed'

LEAF_KINDS = (KIND_PRINTING, KIND_SEALED)

# Card finishes as reported by Scryfall
FINISH_NONFOIL = 'nonfoil'
FINISH_FOIL = 'foil'
FINISH_ETCHED = 'etched'

FINISHES = {
    FINISH_NONFOIL: 'Non-foil',
    FINISH_FOIL: 'Foil',
    FINISH_ETCHED: 'Etched',
}

# Finishes which are priced with the Cardmarket "foil" columns
FOIL_FINISHES = (FINISH_FOIL, FINISH_ETCHED)

# Short code appended to IPN / SKU
FINISH_CODES = {FINISH_NONFOIL: '', FINISH_FOIL: 'F', FINISH_ETCHED: 'E'}

# Card conditions (Cardmarket grading scale)
CONDITIONS = [
    ('MT', 'Mint'),
    ('NM', 'Near Mint'),
    ('EX', 'Excellent'),
    ('GD', 'Good'),
    ('LP', 'Light Played'),
    ('PL', 'Played'),
    ('PO', 'Poor'),
]

LANGUAGES = [
    ('EN', 'English'),
    ('IT', 'Italian'),
    ('DE', 'German'),
    ('FR', 'French'),
    ('ES', 'Spanish'),
    ('PT', 'Portuguese'),
    ('JA', 'Japanese'),
    ('KO', 'Korean'),
    ('RU', 'Russian'),
    ('ZHS', 'Chinese (Simplified)'),
    ('ZHT', 'Chinese (Traditional)'),
]

RARITIES = {
    'common': 'Common',
    'uncommon': 'Uncommon',
    'rare': 'Rare',
    'mythic': 'Mythic',
    'special': 'Special',
    'bonus': 'Bonus',
}

# Cardmarket price guide metrics, as stored in the local price store
PRICE_METRICS = [
    ('avg30', '30-day average'),
    ('avg7', '7-day average'),
    ('avg1', '1-day average'),
    ('avg', 'Average sell price'),
    ('trend', 'Trend price'),
    ('low', 'Lowest price'),
]

# Metrics tried (in this order) when the configured metric has no value
PRICE_FALLBACK_ORDER = ['avg7', 'avg', 'trend']

# The price guide has no time-window averages for sealed products (only avg,
# trend and low): for them, these metrics are replaced by SEALED_METRIC.
WINDOW_METRICS = ('avg30', 'avg7', 'avg1')
SEALED_METRIC = 'avg'

IMAGE_SIZES = [
    ('normal', 'Normal (488 x 680)'),
    ('large', 'Large (672 x 936)'),
    ('none', 'Do not download images'),
]

# Parameter template names (prefixed, so they never mix with other templates)
P_SET_CODE = 'MTG Set Code'
P_SET_NAME = 'MTG Set Name'
P_COLLECTOR_NUMBER = 'MTG Collector Number'
P_RARITY = 'MTG Rarity'
P_FINISH = 'MTG Finish'
P_TYPE_LINE = 'MTG Type Line'
P_MANA_COST = 'MTG Mana Cost'
P_MANA_VALUE = 'MTG Mana Value'
P_COLORS = 'MTG Colors'
P_COLOR_IDENTITY = 'MTG Color Identity'
P_RELEASE_DATE = 'MTG Release Date'
P_PRODUCT_TYPE = 'MTG Product Type'

SELECTION_RARITY = 'MTG Rarity'
SELECTION_FINISH = 'MTG Finish'

# name -> (description, selection list name)
PARAMETER_TEMPLATES = {
    P_SET_CODE: ('Magic: The Gathering set code (e.g. DMU)', None),
    P_SET_NAME: ('Magic: The Gathering set name', None),
    P_COLLECTOR_NUMBER: ('Collector number within the set', None),
    P_RARITY: ('Card rarity', SELECTION_RARITY),
    P_FINISH: ('Card finish (non-foil, foil, etched)', SELECTION_FINISH),
    P_TYPE_LINE: ('Card type line', None),
    P_MANA_COST: ('Mana cost, in Scryfall notation (e.g. {1}{R})', None),
    P_MANA_VALUE: ('Mana value (converted mana cost)', None),
    P_COLORS: ('Card colors (WUBRG, C = colorless)', None),
    P_COLOR_IDENTITY: ('Color identity (WUBRG, C = colorless)', None),
    P_RELEASE_DATE: ('Release date of the printing', None),
    P_PRODUCT_TYPE: ('Sealed product type (Cardmarket category)', None),
}

CARD_PARAMETERS = [
    P_SET_CODE,
    P_SET_NAME,
    P_COLLECTOR_NUMBER,
    P_RARITY,
    P_FINISH,
    P_TYPE_LINE,
    P_MANA_COST,
    P_MANA_VALUE,
    P_COLORS,
    P_COLOR_IDENTITY,
    P_RELEASE_DATE,
]

ORACLE_PARAMETERS = [P_TYPE_LINE, P_MANA_COST, P_MANA_VALUE, P_COLORS, P_COLOR_IDENTITY]

SEALED_PARAMETERS = [P_PRODUCT_TYPE]

# Stock location types for card containers: name -> (description, icon)
LOCATION_TYPES = {
    'Binder': ('Card binder', 'ti:book:outline'),
    'Deck Box': ('Deck box', 'ti:box:outline'),
    'Deck': ('A constructed deck', 'ti:cards:outline'),
    'Storage Box': ('Card storage box', 'ti:archive:outline'),
}

# Image hosts which card images may be downloaded from
ALLOWED_IMAGE_HOSTS = ('cards.scryfall.io',)

CARDMARKET_PRODUCT_URL = 'https://www.cardmarket.com/en/Magic/Products?idProduct={id}'
CARDMARKET_SEARCH_URL = 'https://www.cardmarket.com/en/Magic/Products/Search?searchString={q}'
