# Changelog

## 0.1.0 (unreleased)

First version.

- "MtG: Add" page:
  - Card search with Scryfall autocomplete, and typo-tolerant lookup on Enter.
  - Printing gallery with set symbols, Cardmarket prices per finish and owned quantities.
  - Detail pane with finish choice, price paid, and double-faced card flip.
  - Condition / language / quantity / location remembered between visits, and a session log.
- "Sealed products" tab: search Cardmarket's product catalogue and add boosters, displays, decks.
- "MtG: Move" page:
  - Lists MtG stock only, with location / text / type / finish filters.
  - A basket that persists in the browser, moved in one go with partial quantities.
  - Optional merge of identical copies, which respects condition and language.
- "MtG" panel on stock location pages: the cards in the location (and below it), their value, and inline moves.
- Part structure:
  - *Magic: The Gathering* categories, and *MtG Card* / *MtG Sealed Product* base templates.
  - One template per card name, one part per printing and finish.
  - `MTG …` parameters, and MtG location types.
- Prices: Cardmarket price guide (30-day average by default, configurable), stored as Cardmarket supplier prices in EUR
  and refreshed daily. Fallback chain with Scryfall's EUR price as a last resort.
- Condition and language stored as the stock batch code (e.g. `NM-EN`).
