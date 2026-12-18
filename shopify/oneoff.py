"""18 Dec 2026, once: take out accessories the first sync added, and store last_scraped as a date."""
import glob, json, os, sync_v3 as s


def delete(g, book, tab, rows):
    sid, _ = g.grid(book, tab); runs = []
    for r in sorted(rows):
        if runs and runs[-1][1] == r: runs[-1][1] = r + 1
        else: runs.append([r, r + 1])
    g.batch(book, [{'deleteDimension': {'range': {'sheetId': sid, 'dimension': 'ROWS', 'startIndex': a - 1, 'endIndex': b - 1}}} for a, b in reversed(runs)])


def run(g):
    scr = {}
    for f in glob.glob(s.STATE + '/baseline/*.tsv'):
        for x in s.read_items(f): scr[(s.key_brand(x['brand_id']), str(x['source_product_id']))] = x
    items = s.Tab(g, 'collections', 'collection_items', ['item_id', 'collection_id', 'brand_id', 'source_product_id', 'first_seen'])
    colls = s.Tab(g, 'collections', 'collections', ['collection_id', 'source_note'])
    I = items.col
    out = [i for i in range(items.n) if I['first_seen'][i] == '2026-12-18' and (I['brand_id'][i], str(I['source_product_id'][i])) in scr
           and not s.wanted(scr[(I['brand_id'][i], str(I['source_product_id'][i]))])]
    print('accessories out', len(out), [I['item_id'][i] for i in out])
    assert len(out) < 80
    left = {c for i, c in enumerate(I['collection_id']) if i not in set(out)}
    C = colls.col
    gone = {C['collection_id'][i] for i in range(colls.n) if '2026-12-18' in C['source_note'][i] and 'shopify sync' in C['source_note'][i] and C['collection_id'][i] not in left}
    print('collections out', len(gone), sorted(gone)); assert len(gone) < 80
    delete(g, 'collections', 'collection_items', [i + 2 for i in out])
    delete(g, 'collections', 'collections', [i + 2 for i, c in enumerate(C['collection_id']) if c in gone])
    for book, tab in (('collections', 'collection_colours'), ('collections', 'collection_measurement'), ('products', 'variants')):
        t = s.Tab(g, book, tab, ['collection_id']); rows = [i + 2 for i, c in enumerate(t.col['collection_id']) if c in gone]
        print(tab, 'rows out', len(rows)); delete(g, book, tab, rows)
    k = s.load_json(s.STATE + '/kept_out.json', []); k += [f"{I['brand_id'][i]}|{I['source_product_id'][i]}" for i in out]
    json.dump(sorted(set(k)), open(s.STATE + '/kept_out.json', 'w'), indent=0)
    colls = s.Tab(g, 'collections', 'collections', ['source_note'])
    for i, v in enumerate(colls.col['source_note']):
        if 'nightly shopify sync' in str(v): colls.set('source_note', i, v.replace('nightly shopify sync', 'shopify sync'))
    colls.flush()
    b = s.Tab(g, 'brands', 'brands', ['last_scraped'])
    for i, v in enumerate(b.col['last_scraped']):
        if isinstance(v, str) and v: b.set('last_scraped', i, s.serial(v))
    b.flush()
