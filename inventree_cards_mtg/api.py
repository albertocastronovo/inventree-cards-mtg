"""API endpoints of the plugin, served below /plugin/cards-mtg/."""

from functools import reduce
from operator import and_, or_

import structlog
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from rest_framework import permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.helpers import str2bool
from users.permissions import check_user_role

from . import PLUGIN_VERSION
from . import constants as C
from . import presenters, serializers
from .clients import scryfall
from .clients.cardmarket import CardmarketStore
from .services import bootstrap
from .services.cards import owned_quantities, register_printing
from .services.config import get_bool, get_model_setting, get_setting, to_pk
from .services.pricing import price_metric, resolve_price, supplier_link
from .services.sealed import owned_sealed, register_sealed
from .services.stock import (
    in_stock_filter,
    move_items,
    mtg_stock_queryset,
    validate_move_items,
)

logger = structlog.get_logger('inventree')

STAFF = 'staff'


class PluginPermission(permissions.BasePermission):
    """Check the roles a view declares for each HTTP method.

    view.required_roles = {'GET': ['part.view'], 'POST': ['part.add', 'stock.add']}
    The special value 'staff' requires a staff user.
    """

    def has_permission(self, request, view):
        """Return True if the user holds every required role."""
        user = request.user

        if not user or not user.is_authenticated:
            return False

        if user.is_superuser:
            return True

        method = 'GET' if request.method in ('HEAD', 'OPTIONS') else request.method
        required = getattr(view, 'required_roles', {}).get(method)

        if required is None:
            return False

        if required == STAFF:
            return bool(user.is_staff)

        return all(check_user_role(user, *role.split('.')) for role in required)


class PluginView(APIView):
    """Base class for the plugin endpoints."""

    permission_classes = [permissions.IsAuthenticated, PluginPermission]
    required_roles: dict = {}

    def handle_exception(self, exc):
        """Report Scryfall / validation errors as JSON with a sensible status code."""
        if isinstance(exc, scryfall.ScryfallError):
            code = exc.status if exc.status in (400, 404) else status.HTTP_502_BAD_GATEWAY
            return Response({'error': str(exc)}, status=code)

        if isinstance(exc, DjangoValidationError):
            exc = ValidationError(
                exc.message_dict if hasattr(exc, 'error_dict') else {'error': exc.messages}
            )

        return super().handle_exception(exc)


def _user_permissions(user) -> dict:
    def has(role, perm):
        return bool(user.is_superuser or check_user_role(user, role, perm))

    return {
        'is_staff': bool(user.is_staff or user.is_superuser),
        'can_register': has('part', 'add') and has('stock', 'add'),
        'can_move': has('stock', 'change'),
        'can_view_stock': has('stock', 'view'),
    }


class StatusView(PluginView):
    """Setup state, price data state and user defaults."""

    required_roles = {'GET': ['part.view']}

    def get(self, request):
        """Return the plugin status."""
        from stock.models import StockLocation

        structure = bootstrap.get_structure()
        store = CardmarketStore()
        location = get_model_setting('DEFAULT_LOCATION', StockLocation)

        setup = {'ok': structure is not None}

        if structure is not None:
            setup.update({
                'root_category': structure.root.pk,
                'cards_category': structure.cards.pk,
                'sealed_category': structure.sealed.pk,
                'card_base_part': structure.card_base.pk,
                'sealed_base_part': structure.sealed_base.pk,
                'supplier': structure.supplier.pk,
            })

        return Response({
            'version': PLUGIN_VERSION,
            'setup': setup,
            'prices': {
                **store.stats(),
                'metric': price_metric(),
                'metric_label': dict(C.PRICE_METRICS).get(price_metric(), ''),
                'currency': C.CURRENCY,
            },
            'defaults': {
                'location': presenters.location_summary(location),
                'condition': get_setting('DEFAULT_CONDITION', 'NM'),
                'language': get_setting('DEFAULT_LANGUAGE', 'EN'),
                'merge_on_move': get_bool('MERGE_ON_MOVE', True),
            },
            'choices': {
                'conditions': [{'value': c, 'label': n} for c, n in C.CONDITIONS],
                'languages': [{'value': c, 'label': n} for c, n in C.LANGUAGES],
                'finishes': [{'value': c, 'label': n} for c, n in C.FINISHES.items()],
            },
            'permissions': _user_permissions(request.user),
        })


class SetupView(PluginView):
    """Create the categories, templates, parameters and supplier used by the plugin."""

    required_roles = {'POST': STAFF}

    def post(self, request):
        """Run the (idempotent) setup."""
        structure = bootstrap.ensure_structure(user=request.user)

        return Response({
            'root_category': structure.root.pk,
            'cards_category': structure.cards.pk,
            'sealed_category': structure.sealed.pk,
            'card_base_part': structure.card_base.pk,
            'sealed_base_part': structure.sealed_base.pk,
            'supplier': structure.supplier.pk,
        })


class RefreshPricesView(PluginView):
    """Download the Cardmarket data and re-price all MtG parts."""

    required_roles = {'POST': STAFF}

    def post(self, request):
        """Start the refresh (in the background worker if it is running)."""
        from InvenTree.tasks import offload_task

        data = serializers.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)

        result = offload_task(
            'inventree_cards_mtg.tasks.refresh_prices', force=data.validated_data['force']
        )

        return Response({
            'started': bool(result),
            'background': isinstance(result, str),
            'prices': CardmarketStore().stats(),
        })


class AutocompleteView(PluginView):
    """Card name suggestions."""

    required_roles = {'GET': ['part.view']}

    def get(self, request):
        """Return up to 20 matching card names."""
        return Response({'names': scryfall.autocomplete(request.query_params.get('q', ''))})


class FuzzyView(PluginView):
    """Resolve a misspelled card name."""

    required_roles = {'GET': ['part.view']}

    def get(self, request):
        """Return the exact card name best matching the query (or null)."""
        return Response({'name': scryfall.resolve_name(request.query_params.get('q', ''))})


class PrintsView(PluginView):
    """All paper printings of a card, with prices and owned quantities."""

    required_roles = {'GET': ['part.view']}

    def get(self, request):
        """Return the printings of the card with the given exact name."""
        name = request.query_params.get('name', '').strip()

        if not name:
            raise ValidationError({'name': 'This parameter is required'})

        cards = scryfall.prints(name)

        if not cards:
            return Response({'error': f"No printings found for '{name}'"}, status=404)

        store = CardmarketStore()
        guide_date = store.meta().get('created_at') if store.exists() else None
        rows = store.get_many([c.get('cardmarket_id') for c in cards if c.get('cardmarket_id')])
        owned = owned_quantities([c['id'] for c in cards])
        sets = scryfall.sets()

        prints = [presenters.print_summary(c, sets, rows, owned, guide_date) for c in cards]

        return Response({
            'name': cards[0].get('name', name),
            'oracle_id': scryfall.oracle_id(cards[0]),
            'prices_available': store.exists(),
            'guide_date': guide_date,
            'prints': prints,
        })


class RegisterCardView(PluginView):
    """Register copies of a card printing."""

    required_roles = {'POST': ['part.add', 'stock.add']}

    def post(self, request):
        """Create the parts (if needed) and the stock."""
        data = serializers.RegisterCardSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data

        card = scryfall.card(str(values['scryfall_id']))

        result = register_printing(
            card,
            values['finish'],
            values['quantity'],
            values['location'],
            request.user,
            condition=values.get('condition') or get_setting('DEFAULT_CONDITION', 'NM'),
            language=values.get('language') or get_setting('DEFAULT_LANGUAGE', 'EN'),
            purchase_price=values.get('purchase_price'),
            notes=values.get('notes', ''),
        )

        return Response(
            presenters.registration_summary(result, values['location']),
            status=status.HTTP_201_CREATED,
        )


class SealedSearchView(PluginView):
    """Search the Cardmarket sealed product catalogue."""

    required_roles = {'GET': ['part.view']}

    def get(self, request):
        """Return matching sealed products with their price and owned quantity."""
        store = CardmarketStore()

        if not store.exists():
            return Response({'available': False, 'results': []})

        products = store.search_sealed(request.query_params.get('q', ''), limit=50)
        ids = [p['id_product'] for p in products]
        rows = store.get_many(ids)
        owned = owned_sealed(ids)
        guide_date = store.meta().get('created_at')

        results = []

        for product in products:
            pid = product['id_product']
            price = resolve_price(
                pid, C.FINISH_NONFOIL, row=rows.get(pid, {}), guide_date=guide_date, sealed=True
            )

            results.append({
                **product,
                'price': price.as_dict() if price else None,
                'owned': owned.get(pid, 0),
                'url': supplier_link(pid),
            })

        return Response({'available': True, 'results': results})


class RegisterSealedView(PluginView):
    """Register copies of a sealed product."""

    required_roles = {'POST': ['part.add', 'stock.add']}

    def post(self, request):
        """Create the part (if needed) and the stock."""
        data = serializers.RegisterSealedSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data

        result = register_sealed(
            values['id_product'],
            values['quantity'],
            values['location'],
            request.user,
            purchase_price=values.get('purchase_price'),
            notes=values.get('notes', ''),
        )

        return Response(
            presenters.registration_summary(result, values['location']),
            status=status.HTTP_201_CREATED,
        )


def _search_filter(text: str) -> Q:
    """Every word must match the part name, IPN, keywords, batch or location name."""
    words = [w for w in text.split() if w][:8]
    fields = ['part__name', 'part__IPN', 'part__keywords', 'batch', 'location__name']

    terms = [reduce(or_, [Q(**{f'{f}__icontains': w}) for f in fields]) for w in words]

    return reduce(and_, terms) if terms else Q()


class StockListView(PluginView):
    """MtG stock items (only parts below the MtG root category)."""

    required_roles = {'GET': ['stock.view']}

    ORDERING = {
        'name': ['part__name', 'batch', 'pk'],
        'location': ['location__name', 'part__name', 'pk'],
        'quantity': ['-quantity', 'part__name', 'pk'],
        'recent': ['-pk'],
    }

    def get(self, request):
        """List MtG stock items with their totals."""
        from stock.models import StockLocation

        params = request.query_params
        queryset = mtg_stock_queryset().filter(in_stock_filter())

        cascade = str2bool(params.get('cascade', 'true'))
        location_pk = to_pk(params.get('location'))

        if location_pk:
            location = StockLocation.objects.filter(pk=location_pk).first()

            if location is None:
                raise ValidationError({'location': 'Unknown location'})

            if cascade:
                queryset = queryset.filter(location__in=location.get_descendants(include_self=True))
            else:
                queryset = queryset.filter(location=location)

        exclude_pk = to_pk(params.get('exclude_location'))

        if exclude_pk:
            excluded = StockLocation.objects.filter(pk=exclude_pk).first()

            if excluded is not None:
                queryset = queryset.exclude(location__in=excluded.get_descendants(include_self=True))

        kind = params.get('kind')

        if kind in ('card', 'sealed'):
            key = C.KIND_PRINTING if kind == 'card' else C.KIND_SEALED
            queryset = queryset.filter(**{f'part__metadata__{C.META_KEY}__kind': key})

        finish = params.get('finish')

        if finish in C.FINISHES:
            queryset = queryset.filter(**{f'part__metadata__{C.META_KEY}__finish': finish})

        if params.get('search'):
            queryset = queryset.filter(_search_filter(params['search']))

        totals = presenters.stock_totals(queryset)

        try:
            limit = max(1, min(int(params.get('limit', 100)), 500))
            offset = max(0, int(params.get('offset', 0)))
        except ValueError:
            raise ValidationError({'limit': 'Invalid pagination'})

        ordering = self.ORDERING.get(params.get('ordering', 'name'), self.ORDERING['name'])

        page = (
            queryset.select_related('part', 'location')
            .order_by(*ordering)[offset : offset + limit]
        )

        return Response({
            'count': totals['items'],
            'totals': totals,
            'results': [presenters.stock_summary(item) for item in page],
        })


class MoveView(PluginView):
    """Move MtG stock items to another location."""

    required_roles = {'POST': ['stock.change']}

    def post(self, request):
        """Move the items (splitting partial quantities), then merge identical copies."""
        data = serializers.MoveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data

        items = validate_move_items([dict(item) for item in values['items']])

        merge = values.get('merge')

        if merge is None:
            merge = get_bool('MERGE_ON_MOVE', True)

        result = move_items(
            items,
            values['location'],
            request.user,
            notes=values.get('notes', ''),
            merge=merge,
        )

        return Response({
            **result,
            'location': presenters.location_summary(values['location']),
        })
