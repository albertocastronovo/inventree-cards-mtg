# inventree-cards-mtg

An [InvenTree](https://inventree.org) plugin for cataloguing a **Magic: The Gathering** collection:

- **Add cards** by name: type a name (Scryfall autocomplete, typos are tolerated) and pick
  the exact printing from a gallery of card images with set symbols, prices and how many you already own.
  Choose the finish (non-foil / foil / etched), condition and language, then add copies to a binder, box or deck.
- **Sealed products** (boosters, displays, decks…) come from Cardmarket's product catalogue.
- **Prices** are Cardmarket's **30-day average** (in EUR), refreshed daily from Cardmarket's free public price guide.
  They are stored as supplier prices, so InvenTree's own pricing (part pages, stock value, template ranges) uses them.
- **Move cards** between containers without barcodes. Gather cards from any number of binders into a basket,
  then move them in one go. Only MtG cards and products are listed: never your other parts.
- **Location panel.** An "MtG" tab on stock location pages lists the cards in that binder with their total value.
  You can move selected cards from there.

Batch import and recognising cards from photos are planned; for now cards are added one by one.

## Requirements

- InvenTree **1.7.0** or newer (developed against 1.7.3 / 1.8.0-dev).
- The InvenTree server needs outbound HTTPS to `api.scryfall.com`, `cards.scryfall.io` and `downloads.s3.cardmarket.com`.
- The browser loads card images and symbols from `cards.scryfall.io` and `svgs.scryfall.io`.
- The InvenTree background worker must be running (it is, in the standard Docker setup), for the daily price
  refresh and InvenTree's pricing updates.

No API keys are needed.

## Installation (Docker)

Plugins must be enabled in your `.env` (`INVENTREE_PLUGINS_ENABLED=True`).

1. Make the package available to pip, either way works:
   - **From a git host:** add this line to `plugins.txt` in the InvenTree data volume:
     ```
     inventree-cards-mtg @ git+https://<your-git-host>/<you>/inventree-cards-mtg.git
     ```
   - **From a local copy:** copy this folder into the data volume, e.g. `<data volume>/inventree-cards-mtg`, and add:
     ```
     /home/inventree/data/inventree-cards-mtg
     ```
2. Install the plugins and restart:
   ```
   docker compose run --rm inventree-server invoke plugins
   docker compose restart inventree-server inventree-worker
   ```
   `invoke update` also reinstalls everything listed in `plugins.txt`. Repeat these steps after updating the plugin.
3. In **Admin Center → Plugins**, activate **MtG Cards** (`cards-mtg`).
4. In **Admin Center → Plugin Settings**, enable:
   - **Enable URL integration** (the plugin API),
   - **Enable interface integration** (pages, header tabs, location panel),
   - **Enable schedule integration** (daily price refresh).
5. Prices are in EUR. Either set **Default Currency** to EUR, or make sure InvenTree has EUR exchange rates:
   InvenTree ignores a price whose currency it cannot convert. Keep **Use Supplier Pricing** enabled (the default).

The compiled frontend is part of the package: Node.js is not needed on the server.

## First use

- Open **MtG: Add** in the header. The first card you add creates everything the plugin needs:
  - the categories *Magic: The Gathering → Cards* and *→ Sealed Products*,
  - the *MtG Card* / *MtG Sealed Product* base templates,
  - the parameter templates and the *Cardmarket* supplier,
  - the location types *Binder*, *Deck Box*, *Deck* and *Storage Box*.
- Staff users can run this setup in advance with a `POST` to `/plugin/cards-mtg/setup/`.
  Existing objects are reused, and the setup can be run again safely.
- The Cardmarket price data is downloaded by the daily task. Until then, staff users see a **Download now** button on
  the Add page (about 27 MB, takes a few seconds). Cards can be added before that. They get Scryfall's EUR price,
  which is Cardmarket's *trend* price, and are re-priced after the download.
- Give your binders and boxes one of the MtG location types (or just put cards in them): their location page
  then shows the **MtG** panel.

## How cards are stored

| InvenTree | Example | Notes |
|---|---|---|
| Category | `Magic: The Gathering / Cards`, `… / Sealed Products` | flat; set, rarity etc. are parameters |
| Base template | `MtG Card` | `is_template` |
| Card template | `Lightning Bolt` | variant of the base template; shows the stock and price range of all printings |
| Printing × finish | `Lightning Bolt [SLD #2579]`, `Lightning Bolt [SLD #2579] (Foil)` | variant of the card template; IPN `SLD-2579`, `SLD-2579-F`, `-E` for etched |
| Sealed product | `Bloomburrow Collector Booster` | variant of `MtG Sealed Product`; IPN `CM-<Cardmarket ID>` |
| Stock item | quantity in a location | **batch code = condition-language**, e.g. `NM-EN`, `LP-IT` |
| Supplier part | Cardmarket, SKU `CM-905721-F` | its price break (quantity 1, EUR) is the market price |

Copies with a different condition or language are separate stock items: the batch code keeps them apart.

Printings carry parameters, prefixed with `MTG` so they never mix with your other templates:
- `MTG Set Code`, `MTG Set Name`, `MTG Collector Number`, `MTG Rarity`, `MTG Finish`, `MTG Release Date`;
- `MTG Type Line`, `MTG Mana Cost`, `MTG Mana Value`, `MTG Colors`, `MTG Color Identity`.

These parameters show up as columns in the category's parametric table. Card images are downloaded from Scryfall
(front face for double-faced cards).

**IPN pattern:** leave the global *IPN Regex* setting (`PART_IPN_REGEX`) empty. InvenTree checks the pattern on
every part, and cannot check a part without IPN. Card templates have no IPN, so adding a new card name fails with an
error explaining this while a pattern is set. A printing whose IPN does not fit the pattern would also need to be saved
without one, which fails the same way.

## Prices

- Source: Cardmarket's public price guide (`price_guide_1.json`, regenerated nightly), joined to Scryfall cards through
  Scryfall's `cardmarket_id`. It is stored in `MEDIA_ROOT/cards_mtg/cardmarket.sqlite3`, and only re-downloaded when it
  has changed.
- Metric: the **Price metric** setting (default *30-day average*). Foil and etched cards use Cardmarket's foil prices.
- **Price fallback** (on by default): if the metric is missing, the plugin tries the 7-day average, then the average
  sell price, then the trend price, then Scryfall's EUR price. Fallback prices are marked with `*` in the plugin pages.
- Sealed products: Cardmarket publishes no 30/7/1-day averages for them. Their price is the *average sell price*,
  which is not considered a fallback.
- Some printings (certain promos and Secret Lair items) have no Cardmarket ID on Scryfall and no EUR price.
  They are registered without a price.

The daily task updates a price only when it changed, so InvenTree recalculates pricing only for those parts.

## Settings

| Setting | Default | |
|---|---|---|
| Default location | – | pre-selected on the Add page |
| Default condition / language | NM / EN | |
| Price metric | 30-day average | 30/7/1-day average, average sell price, trend, lowest |
| Price fallback | on | see above |
| Card image size | normal | normal, large, or no images |
| Merge identical copies | on | default for the Move page; combines same part + batch at the destination |

The category, template and supplier settings are filled in by the setup. They can be changed to use other objects.

## Permissions

| Action | Required roles |
|---|---|
| Search cards, see prices | Part: view |
| Add cards / sealed products | Part: add + Stock: add |
| List MtG stock, location panel | Stock: view |
| Move cards | Stock: change |
| Setup, download prices now | staff |

## Development

```bash
# Backend tests (from InvenTree's src/backend/InvenTree, with the plugin installed: pip install -e .)
INVENTREE_PLUGINS_ENABLED=True INVENTREE_PLUGIN_TESTING=True INVENTREE_PLUGIN_TESTING_SETUP=True \
  python manage.py test inventree_cards_mtg.tests

# Frontend (React + Mantine, provided by InvenTree at runtime)
cd frontend
npm install
npm run typecheck
npm run build        # writes inventree_cards_mtg/static/ (committed)
npm run dev          # live reload; set plugin_dev: {slug: 'cards-mtg', host: 'http://localhost:5174'} in InvenTree's config
```

The tests use recorded Scryfall and Cardmarket responses (`inventree_cards_mtg/tests/fixtures/`) and make no network
requests. `python scripts/capture_fixtures.py` records them again from the live services: run it to check that
the external data still has the expected shape.

## Credits

Card data and images: [Scryfall](https://scryfall.com) (please respect their
[API guidelines](https://scryfall.com/docs/api)). Prices: [Cardmarket](https://www.cardmarket.com) public price guide.
This plugin is not affiliated with Wizards of the Coast, Scryfall or Cardmarket. Magic: The Gathering is a trademark
of Wizards of the Coast.

## License

MIT
