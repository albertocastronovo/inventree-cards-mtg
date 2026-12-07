"""Tests for the MtG Cards plugin.

Run from an InvenTree development environment (with this plugin pip-installed), with
INVENTREE_PLUGINS_ENABLED=1 INVENTREE_PLUGIN_TESTING=1 INVENTREE_PLUGIN_TESTING_SETUP=1:

    invoke dev.test -r inventree_cards_mtg.tests

All Scryfall / Cardmarket traffic is served from the recorded fixtures in
tests/fixtures (refresh them with scripts/capture_fixtures.py).
"""
