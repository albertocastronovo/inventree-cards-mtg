"""MtG Cards plugin: catalogue Magic: The Gathering cards and sealed products in InvenTree."""

from plugin import InvenTreePlugin
from plugin.mixins import ScheduleMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin

from . import PLUGIN_VERSION
from . import constants as C


class CardsMTGPlugin(ScheduleMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin, InvenTreePlugin):
    """Register MtG cards from Scryfall, price them from Cardmarket, and move them between containers."""

    TITLE = 'MtG Cards'
    NAME = 'CardsMTG'
    SLUG = C.SLUG
    DESCRIPTION = (
        'Catalogue Magic: The Gathering cards (Scryfall search, Cardmarket 30-day average '
        'prices) and move them between binders, boxes and decks'
    )
    VERSION = PLUGIN_VERSION
    AUTHOR = 'albertocastronovo'
    LICENSE = 'MIT'

    MIN_VERSION = '1.7.0'

    SETTINGS = {
        'DEFAULT_LOCATION': {
            'name': 'Default location',
            'description': 'Location pre-selected when adding cards',
            'model': 'stock.stocklocation',
        },
        'DEFAULT_CONDITION': {
            'name': 'Default condition',
            'description': 'Condition pre-selected when adding cards',
            'choices': C.CONDITIONS,
            'default': 'NM',
        },
        'DEFAULT_LANGUAGE': {
            'name': 'Default language',
            'description': 'Language pre-selected when adding cards',
            'choices': C.LANGUAGES,
            'default': 'EN',
        },
        'PRICE_METRIC': {
            'name': 'Price metric',
            'description': 'Cardmarket price guide value used as the market price',
            'choices': C.PRICE_METRICS,
            'default': 'avg30',
        },
        'PRICE_FALLBACK': {
            'name': 'Price fallback',
            'description': (
                'If the selected metric has no value, use the 7-day / overall average '
                "or the trend price (Cardmarket, or Scryfall's EUR price)"
            ),
            'validator': bool,
            'default': True,
        },
        'IMAGE_SIZE': {
            'name': 'Card image size',
            'description': 'Size of the Scryfall card image stored as part image',
            'choices': C.IMAGE_SIZES,
            'default': 'normal',
        },
        'MERGE_ON_MOVE': {
            'name': 'Merge identical copies',
            'description': (
                'After moving cards, merge copies of the same card with the same '
                'condition and language in the destination'
            ),
            'validator': bool,
            'default': True,
        },
        # Filled in by the setup; can be changed to use other categories / parts
        'ROOT_CATEGORY': {
            'name': 'MtG root category',
            'description': 'Only parts below this category are shown on the MtG pages',
            'model': 'part.partcategory',
        },
        'CARDS_CATEGORY': {
            'name': 'Cards category',
            'description': 'Category for card parts',
            'model': 'part.partcategory',
        },
        'SEALED_CATEGORY': {
            'name': 'Sealed products category',
            'description': 'Category for sealed product parts',
            'model': 'part.partcategory',
        },
        'CARD_BASE_PART': {
            'name': 'Card base template',
            'description': "Template part all cards inherit from ('MtG Card')",
            'model': 'part.part',
        },
        'SEALED_BASE_PART': {
            'name': 'Sealed base template',
            'description': "Template part all sealed products inherit from ('MtG Sealed Product')",
            'model': 'part.part',
        },
        'CARDMARKET_SUPPLIER': {
            'name': 'Cardmarket supplier',
            'description': 'Supplier company holding the market prices',
            'model': 'company.company',
        },
    }

    SCHEDULED_TASKS = {
        'refresh_prices': {
            'func': 'refresh_prices',
            'schedule': 'D',
        },
    }

    def refresh_prices(self):
        """Scheduled task: download the Cardmarket data and re-price all MtG parts."""
        from .tasks import refresh_prices

        return refresh_prices()

    def setup_urls(self):
        """API endpoints, served below /plugin/cards-mtg/."""
        from django.urls import path

        from . import api

        return [
            path('status/', api.StatusView.as_view(), name='status'),
            path('setup/', api.SetupView.as_view(), name='setup'),
            path('prices/refresh/', api.RefreshPricesView.as_view(), name='prices-refresh'),
            path(
                'scryfall/autocomplete/',
                api.AutocompleteView.as_view(),
                name='scryfall-autocomplete',
            ),
            path('scryfall/fuzzy/', api.FuzzyView.as_view(), name='scryfall-fuzzy'),
            path('scryfall/prints/', api.PrintsView.as_view(), name='scryfall-prints'),
            path('cards/register/', api.RegisterCardView.as_view(), name='cards-register'),
            path('sealed/search/', api.SealedSearchView.as_view(), name='sealed-search'),
            path('sealed/register/', api.RegisterSealedView.as_view(), name='sealed-register'),
            path('stock/', api.StockListView.as_view(), name='stock-list'),
            path('stock/move/', api.MoveView.as_view(), name='stock-move'),
        ]

    # --- User interface ---

    def _can(self, request, role: str, permission: str) -> bool:
        from users.permissions import check_user_role

        user = getattr(request, 'user', None)

        if user is None or not user.is_authenticated:
            return False

        return bool(user.is_superuser or check_user_role(user, role, permission))

    def get_ui_routes(self, request, context: dict, **kwargs):
        """Full pages: /web/plugin/cards-mtg/add and /web/plugin/cards-mtg/move."""
        if not self._can(request, 'part', 'view'):
            return []

        return [
            {
                'key': 'add',
                'title': 'Add MtG cards',
                'source': self.plugin_static_file('AddCardsPage.js:RenderAddPage'),
                'options': {'path': 'add'},
            },
            {
                'key': 'move',
                'title': 'Move MtG cards',
                'source': self.plugin_static_file('MoveCardsPage.js:RenderMovePage'),
                'options': {'path': 'move'},
            },
        ]

    def get_ui_navigation_items(self, request, context: dict, **kwargs):
        """Header tabs linking to the plugin pages."""
        if not self._can(request, 'part', 'view'):
            return []

        items = [
            {
                'key': 'mtg-add',
                'title': 'MtG: Add',
                'icon': 'ti:cards:outline',
                'options': {'url': f'plugin/{self.SLUG}/add'},
            }
        ]

        if self._can(request, 'stock', 'view'):
            items.append({
                'key': 'mtg-move',
                'title': 'MtG: Move',
                'icon': 'ti:arrows-exchange:outline',
                'options': {'url': f'plugin/{self.SLUG}/move'},
            })

        return items

    def get_ui_panels(self, request, context: dict, **kwargs):
        """'MtG' panel on stock location pages which hold (or are meant for) MtG stock."""
        from .services.config import to_pk

        if context.get('target_model') != 'stocklocation':
            return []

        if not self._can(request, 'stock', 'view'):
            return []

        pk = to_pk(context.get('target_id'))

        if pk is None or not self._location_has_cards(pk):
            return []

        return [
            {
                'key': 'mtg-cards',
                'title': 'MtG',
                'description': 'Magic: The Gathering cards in this location',
                'icon': 'ti:cards:outline',
                'context': {
                    'location': pk,
                    'can_move': self._can(request, 'stock', 'change'),
                },
                'source': self.plugin_static_file('LocationPanel.js:RenderLocationPanel'),
            }
        ]

    def _location_has_cards(self, pk: int) -> bool:
        """Show the panel for MtG container types, or locations holding MtG stock."""
        from stock.models import StockLocation

        from .services.stock import mtg_stock_queryset

        location = StockLocation.objects.filter(pk=pk).select_related('location_type').first()

        if location is None:
            return False

        if location.location_type and location.location_type.name in C.LOCATION_TYPES:
            return True

        return (
            mtg_stock_queryset()
            .filter(location__in=location.get_descendants(include_self=True))
            .exists()
        )
