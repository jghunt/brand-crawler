"""Daily: a brand ticked in brand_list_v3 > scope with no products yet gets a full load.

Needs its website in the brands tab. Finds the shop's Shopify feed, adds the brand to brands.json and prints its id
so the workflow scrapes and loads it. Anything that stops it is written in the brand's last_error cell.
"""
import json, os, re, sys, urllib.request, urllib.parse
import sync_v3 as s
CONF = s.HERE + '/brands.json'
UA = {'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36', 'accept': 'application/json'}


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r: return json.loads(r.read()), r.geturl()


def probe(site):
    u = urllib.parse.urlsplit(site if '//' in site else 'https://' + site); last = 'no answer'
    for origin in dict.fromkeys([f'https://{u.netloc}', f"https://www.{u.netloc.removeprefix('www.')}", f"https://{u.netloc.removeprefix('www.')}"]):
        try:
            d, final = fetch(origin + '/products.json?limit=1')
            if isinstance(d.get('products'), list):
                f = urllib.parse.urlsplit(final); origin = f'https://{f.netloc}'
                try: cur = fetch(origin + '/meta.json')[0].get('currency')
                except Exception: cur = None
                return origin, cur, None
        except Exception as e: last = str(e)[:80]
    return None, None, last


def run(g, probe=probe, conf=CONF, state=s.STATE):
    scope = s.Tab(g, 'brands', 'scope', ['brand_id', 'brand_name', 'in_scope'])
    br = s.Tab(g, 'brands', 'brands', ['status', 'brand_id', 'brand_name', 'website', 'currency', 'platform', 'scrape_method', 'last_error'])
    have = set(s.Tab(g, 'collections', 'collection_items', ['brand_id']).col['brand_id'])
    cfg = json.load(open(conf)); known = {s.key_brand(c['brand']) for c in cfg}
    rules = s.load_json(s.HERE + '/brand_rules.json', {})      # per-brand filters, sizes and colours, see README
    log = s.load_json(state + '/new_brands.json', []); load = []
    for i in range(scope.n):
        raw = str(scope.col['brand_id'][i] or scope.col['brand_name'][i]).strip(); b = s.key_brand(raw)
        if not b or str(scope.col['in_scope'][i]).upper() != 'TRUE': continue
        name = str(scope.col['brand_name'][i] or raw).strip()
        if name == 'not in brands tab': name = raw                       # scope shows this until the brand has a row
        row = next((k for k in range(br.n) if s.key_brand(br.col['brand_id'][k]) == b), None)
        partial = row is not None and str(br.col['last_error'][row]).startswith('partial load')     # only some products were added by hand
        if (b in have or b in known) and not partial: continue
        if row is None:
            row = next((k for k in range(br.n) if not br.col['brand_id'][k] and not br.col['brand_name'][k]), None)
            if row is None:
                row = br.n; br.n += 1
                for v in br.col.values(): v.append('')
            for h, v in (('status', 'active'), ('brand_id', b), ('brand_name', name.lower())): br.set(h, row, v)
        def note(msg):
            br.set('last_error', row, msg)
            if not any(x['brand'] == b and x['status'] == msg for x in log): log.append({'brand': b, 'date': s.TODAY, 'status': msg})
        site = str(br.col['website'][row]).strip()
        if not site: note('new brand: fill in the website, then it loads by itself the next morning'); continue
        origin, cur, err = probe(site)
        cur = str(br.col['currency'][row] or cur or '').strip()
        if not origin: note(f'new brand: no open shopify feed ({err.lower()}); needs a hand-saved feed or a browser scrape'); continue
        if not cur: note('new brand: fill in the currency, then it loads by itself the next morning'); continue
        slug = b.replace(' ', '-'); cfg = [c for c in cfg if c['brand'] != slug]; cfg.append({'brand': slug, 'name': str(br.col['brand_name'][row] or name), 'origin': origin, 'cur': cur.upper(), **rules.get(slug, {})})
        for h, v in (('currency', cur.lower()), ('platform', 'shopify'), ('scrape_method', 'shopify json (github actions)')):
            if not br.col[h][row]: br.set(h, row, v)
        br.set('last_error', row, ''); load.append(slug); log.append({'brand': b, 'date': s.TODAY, 'status': 'full load started'})
    br.flush(); json.dump(cfg, open(conf, 'w'), indent=1); json.dump(log, open(state + '/new_brands.json', 'w'), indent=0)
    return load


if __name__ == '__main__':
    load = run(s.Google()); print('new brands to load:', load)
    if os.environ.get('GITHUB_OUTPUT'): open(os.environ['GITHUB_OUTPUT'], 'a').write(f"brands={' '.join(load)}\n")
