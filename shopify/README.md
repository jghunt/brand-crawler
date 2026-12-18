# Nightly v3 catalogue refresh

`.github/workflows/shopify-v2.yml` runs at 01:23 UTC. The copy on `main` is the one GitHub schedules; code and data live on `shopify-v2`.

1. `scrape.mjs` reads the public product feed of each shop in `brands.json` into `out/items_<brand>.tsv`.
2. `drive_imports.py` reads feeds saved by hand in Drive > feed_imports > `dfyne` / `alphalete` (shops that refuse the crawler).
3. `sync_v3.py` updates collections_list_v3, product_list_v3 and brand_list_v3. Rules are in its header.

State: `state/baseline/` last synced scrape, `state/misses.json` products missing once, `state/kept_out.json` products kept out (men's, unisex, shoes, removed by the owner). Delete an id from `kept_out.json` to let it in.

CHF prices use the same exchange rates as the rest of the sheet. New collections arrive with blank construction columns.
Update the sheets without scraping again: Actions > shopify-v2 > Run workflow > tick skip_scrape.
