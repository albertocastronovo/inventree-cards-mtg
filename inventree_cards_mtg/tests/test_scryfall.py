"""Tests for the Scryfall client helpers (no database, no network)."""

from unittest import mock

from django.test import SimpleTestCase

from ..clients import scryfall

NAMES = [
    'Delver of Secrets // Insectile Aberration',
    "Delver's Torch",
    'Dungeon Delver',
    'Stealer of Secrets',
    'Thought Scour',
    'Thoughtseize',
    'Thoughts of Ruin',
]


def fake_autocomplete(query: str) -> list[str]:
    """Like Scryfall: names containing the query."""
    query = query.strip().lower()
    return [name for name in NAMES if query in name.lower()] if len(query) >= 2 else []


class ResolveNameTest(SimpleTestCase):
    """Typed names with typos are resolved to the intended card."""

    def setUp(self):
        """Scryfall's fuzzy lookup finds nothing; the autocomplete is faked."""
        self.autocomplete = mock.Mock(side_effect=fake_autocomplete)

        for name, value in (
            ('named_fuzzy', mock.Mock(return_value=None)),
            ('autocomplete', self.autocomplete),
        ):
            patch = mock.patch.object(scryfall, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_typos(self):
        """Typos at the end, in the middle, and in a single-word name."""
        cases = {
            'delver of secrts': 'Delver of Secrets // Insectile Aberration',
            'delvr of secrets': 'Delver of Secrets // Insectile Aberration',
            'thoughtsiez': 'Thoughtseize',
            '  Thoughtsieze ': 'Thoughtseize',
        }

        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual(scryfall.resolve_name(query), expected)

    def test_no_match(self):
        """Nothing similar enough: None."""
        self.assertIsNone(scryfall.resolve_name('qqqqqqqq'))
        self.assertIsNone(scryfall.resolve_name(''))

    def test_request_count(self):
        """The prefix search needs about log2(length) autocomplete requests."""
        scryfall.resolve_name('delver of secrts')
        self.assertLessEqual(self.autocomplete.call_count, 4)

    def test_fuzzy_first(self):
        """When Scryfall's fuzzy lookup succeeds, no autocomplete request is made."""
        with mock.patch.object(scryfall, 'named_fuzzy', return_value={'name': 'Thoughtseize'}):
            self.assertEqual(scryfall.resolve_name('thoughtseiz'), 'Thoughtseize')

        self.autocomplete.assert_not_called()
