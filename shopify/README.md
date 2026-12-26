# v3 catalogue refresh

`.github/workflows/shopify-v2.yml` has three jobs (the copy on `main` is the one GitHub schedules; code and data live on `shopify-v2`):

| Job | When (Zurich, winter) | What |
|---|---|---|
| new-brands | daily 06:11 | brand ticked in brand_list_v3 > scope without products: full load (`new_brands.py`). Needs the website in the brands tab |
| weekly | Monday 02:23 | checks every shop, writes `out/weekly_report.md` (`weekly_check.py`). Changes no sheet |
| monthly | 1st, 03:47 | delta update of the three v3 sheets (`sync_v3.py`) |

1. `scrape.mjs` reads the public product feed of each shop in `brands.json` into `out/items_<brand>.tsv`.
2. `drive_imports.py` reads feeds saved by hand in Drive > feed_imports > `dfyne` / `alphalete` (shops that refuse the crawler).
3. `sync_v3.py` updates collections_list_v3, product_list_v3 and brand_list_v3. Rules are in its header.

State: `state/baseline/` last synced scrape, `state/misses.json` products missing once, `state/kept_out.json` products kept out (men's, unisex, shoes, removed by the owner). Delete an id from `kept_out.json` to let it in.

CHF prices use the same exchange rates as the rest of the sheet. New collections arrive with blank construction columns.
Update the sheets without scraping again: Actions > shopify-v2 > Run workflow > tick skip_scrape.

Per-brand rules live in `brand_rules.json` (women only, products to skip, sizes, lengths, colour in the title, type fixes) and are copied into `brands.json` when a brand is first loaded. To load a brand again in full, start its last_error cell with `partial load` and run new-brands: existing rows are kept, missing ones added. Any brand whose note starts that way is loaded, so check the column first.
