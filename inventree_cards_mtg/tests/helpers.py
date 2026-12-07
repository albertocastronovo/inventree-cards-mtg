"""Shared test helpers: fixture loading and fake external services.

Note: reloading the plugin registry purges the plugin package from sys.modules
and imports it again. The test modules keep references to the modules as they
were imported first, while the API views use the freshly imported ones. The
fakes are therefore installed on every loaded copy of the patched modules.
"""

import importlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.test import override_settings

from ..clients import cardmarket
from ..clients import scryfall as _scryfall_first
from ..constants import SLUG
from ..services import parts as _parts_first

FIXTURES = Path(__file__).resolve().parent / 'fixtures'

SCRYFALL_MODULE = 'inventree_cards_mtg.clients.scryfall'
PARTS_MODULE = 'inventree_cards_mtg.services.parts'

# Copies of the modules imported together with the test modules
_FIRST_IMPORTS = {SCRYFALL_MODULE: _scryfall_first, PARTS_MODULE: _parts_first}

# Lightning Bolt printings in the fixtures
BOLT_SLD = 'a050f085-dc6a-4715-8cd3-33daf3e27bfc'  # nonfoil + foil, cardmarket 905721
BOLT_PLST = '132dc07f-74e2-4bd7-bdb1-4f5d5253c7f2'  # nonfoil only, cardmarket 918135
BOLT_SLC_FOIL = '35187d28-3d8c-4120-8421-f5b1cb7c76b5'  # foil only, no cardmarket id
# Delver of Secrets (transform, double-faced)
DELVER_INR = '871c4ccc-5a14-4583-b4c7-6f2d2aeb8253'  # cardmarket 805249

SEALED_BOOSTER = 719679  # Wilds of Eldraine Draft Booster (no avg30 -> 'avg' 7.53)


def load(name: str):
    """Load a JSON fixture."""
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


def all_cards() -> dict:
    """All fixture card objects, keyed by Scryfall ID."""
    cards = {}

    for name in ('scryfall_prints_lightning_bolt.json', 'scryfall_prints_delver.json'):
        for card in load(name)['data']:
            cards[card['id']] = card

    return cards


def make_fake_scryfall_get(module):
    """A replacement for scryfall._get serving the fixtures (errors of 'module')."""

    def fake_get(path_or_url, params=None, allow_404=False):
        params = params or {}

        if path_or_url == '/cards/autocomplete':
            return load('scryfall_autocomplete.json')

        if path_or_url == '/cards/named':
            if 'bolt' in params.get('fuzzy', '').lower():
                return load('scryfall_named_fuzzy.json')
            return None

        if path_or_url == '/cards/search':
            query = params.get('q', '')

            if 'Lightning Bolt' in query:
                return load('scryfall_prints_lightning_bolt.json')
            if 'Delver of Secrets' in query:
                return load('scryfall_prints_delver.json')
            return None

        if path_or_url == '/sets':
            return load('scryfall_sets.json')

        if path_or_url.startswith('/cards/'):
            card = all_cards().get(path_or_url.split('/')[-1])

            if card is None and not allow_404:
                raise module.ScryfallError('Card not found', status=404)

            return card

        raise AssertionError(f'Unexpected Scryfall request: {path_or_url}')

    return fake_get


def fake_image(url):
    """A tiny PNG instead of downloading a card image."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new('RGB', (4, 6), (200, 30, 30)).save(buffer, format='PNG')
    return ContentFile(buffer.getvalue()), 'png'


def module_copies(name: str) -> list:
    """All loaded copies of a module (first import and current sys.modules entry)."""
    copies = [_FIRST_IMPORTS[name]]
    current = importlib.import_module(name)

    if current is not copies[0]:
        copies.append(current)

    return copies


def load_plugin():
    """Enable the plugin integrations, and activate the plugin in the (test) registry."""
    from common.models import InvenTreeSetting
    from plugin import registry

    for key in ('ENABLE_PLUGINS_INTERFACE', 'ENABLE_PLUGINS_URL', 'ENABLE_PLUGINS_SCHEDULE'):
        InvenTreeSetting.set_setting(key, True, change_user=None)

    # Load the registry, activate this plugin, then reload so its URLs are mounted
    registry.reload_plugins(full_reload=True, force_reload=True, collect=True)
    registry.set_plugin_state(SLUG, True)
    registry.reload_plugins(full_reload=True, force_reload=True, collect=True)


def build_fixture_store() -> dict:
    """Build the local Cardmarket price store from the fixtures."""
    path = cardmarket.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    return cardmarket.build_store(
        path,
        (FIXTURES / 'cardmarket_price_guide.json').read_bytes(),
        (FIXTURES / 'cardmarket_nonsingles.json').read_bytes(),
        {'etag': '"fixture"'},
    )


class ExternalServicesMixin:
    """Fake Scryfall and image downloads; temporary MEDIA_ROOT with the price store."""

    build_store = True

    def setUp(self):
        """Install the fakes."""
        super().setUp()

        self._media = tempfile.mkdtemp(prefix='cards_mtg_test_')
        media = override_settings(MEDIA_ROOT=self._media)
        media.enable()
        self.addCleanup(media.disable)
        self.addCleanup(shutil.rmtree, self._media, ignore_errors=True)

        cache.clear()

        # Shared mocks, so calls are counted whichever module copy is used
        self.scryfall_get = mock.Mock()
        self.download_image = mock.Mock(side_effect=fake_image)

        def recording(fake):
            def run(*args, **kwargs):
                self.scryfall_get(*args, **kwargs)
                return fake(*args, **kwargs)

            return run

        for module in module_copies(SCRYFALL_MODULE):
            patch = mock.patch.object(module, '_get', recording(make_fake_scryfall_get(module)))
            patch.start()
            self.addCleanup(patch.stop)

        for module in module_copies(PARTS_MODULE):
            patch = mock.patch.object(module, 'download_image', self.download_image)
            patch.start()
            self.addCleanup(patch.stop)

        if self.build_store:
            build_fixture_store()

    def card(self, scryfall_id: str) -> dict:
        """A fixture card object."""
        return all_cards()[scryfall_id]
