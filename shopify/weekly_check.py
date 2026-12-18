"""Weekly: what changed on the brand sites since the last check? Writes out/weekly_report.{json,md}; touches no sheet.

Compares the fresh scrape with state/weekly.json. Also notes which products are gone (state/misses.json), so the
monthly update can mark them discontinued with confidence.
"""
import datetime as dt, glob, json, os, collections as C
import sync_v3 as s
TODAY = s.TODAY


def run(out=s.OUT, state=s.STATE):
    log = s.load_json(sorted(glob.glob(out + '/log_*.json'))[-1], [])
    imports = s.load_json(out + '/imports.json', [])
    old = s.load_json(state + '/weekly.json', {'date': None, 'items': {}})
    misses, kept = s.load_json(state + '/misses.json', {}), set(s.load_json(state + '/kept_out.json', []))
    rep = {'date': TODAY, 'since': old['date'], 'brands': {}, 'not_checked': {}, 'first_time': []}
    now = dict(old['items'])
    for x in log + [{'brand': b} for b in imports]:
        slug = x['brand']; b = s.key_brand(slug)
        if x.get('error') and slug not in imports: rep['not_checked'][b] = x['error']; continue
        p = f'{out}/items_{slug}.tsv'
        if not os.path.exists(p): continue
        cur = {}
        for it in s.read_items(p):
            pid = str(it['source_product_id'])
            if f'{b}|{pid}' in kept or not s.wanted(it): continue
            cur[pid] = [it['product_title'], s.num(it['price_current']), s.num(it['price_full']), it['currency'].lower(), it['product_url'], it['product_type'].lower()]
        prev = old['items'].get(b)
        if prev is None: now[b] = cur; rep['first_time'].append([b, len(cur)]); continue
        if len(cur) < s.MIN_SHARE * len(prev): rep['not_checked'][b] = f'only {len(cur)} of about {len(prev)} products returned'; continue
        new = [cur[k] for k in cur if k not in prev]; gone = [prev[k] for k in prev if k not in cur]
        down = [(prev[k][1], cur[k]) for k in cur if k in prev and s.num(cur[k][1]) < s.num(prev[k][1])]
        up = sum(1 for k in cur if k in prev and cur[k][1] > prev[k][1])
        for k in prev:
            if k not in cur: misses.setdefault(f'{b}|{k}', TODAY)
        for k in cur: misses.pop(f'{b}|{k}', None)
        now[b] = cur
        if new or gone or down or up:
            rep['brands'][b] = {'new': new, 'gone': gone, 'price_down': len(down), 'price_up': up,
                                'best_drop_pct': max([round(100 * (1 - c[1] / o)) for o, c in down if o], default=0)}
    B = rep['brands']; tot = {k: sum(len(v[k]) if isinstance(v[k], list) else v[k] for v in B.values()) for k in ('new', 'gone', 'price_down', 'price_up')}
    rep['totals'] = tot
    nb = [x for x in s.load_json(state + '/new_brands.json', []) if x['date'] >= (dt.date.fromisoformat(TODAY) - dt.timedelta(days=7)).isoformat()]
    rep['new_brands'] = nb
    sync = s.load_json(out + '/sync_report.json', {}); rep['last_update'] = {'date': sync.get('date'), 'totals': sync.get('totals')}
    L = [f"# Weekly brand check {TODAY}", '', f"Compared with {old['date'] or 'nothing (first check)'}.", '',
         f"- New products: {tot['new']}", f"- Gone: {tot['gone']}", f"- Price drops: {tot['price_down']}, rises: {tot['price_up']}",
         f"- Last update of the v3 sheets: {sync.get('date')}", '']
    if nb: L += ['## New brands', ''] + [f"- {x['brand']}: {x['status']}" for x in nb] + ['']
    L += ['## New products', '']
    for b, v in sorted(B.items(), key=lambda t: -len(t[1]['new'])):
        if v['new']:
            L += [f"### {b} ({len(v['new'])})", ''] + [f"- [{n[0]}]({n[4]}) {n[1]} {n[3]}, {n[5]}" for n in v['new'][:40]] + ([f"- and {len(v['new']) - 40} more"] if len(v['new']) > 40 else []) + ['']
    L += ['## Price drops', ''] + [f"- {b}: {v['price_down']} products, up to -{v['best_drop_pct']}%" for b, v in sorted(B.items(), key=lambda t: -t[1]['price_down']) if v['price_down']] + ['']
    L += ['## Gone', ''] + [f"- {b}: {len(v['gone'])}" for b, v in B.items() if v['gone']] + ['']
    L += ['## Not checked', ''] + [f'- {b}: {e}' for b, e in rep['not_checked'].items()] + ['- not in this check (no Shopify feed): adidas, fabletics, gymshark, lululemon, nikeskims, puma, rvrc, stronger, under armour', '']
    json.dump(rep, open(out + '/weekly_report.json', 'w'), ensure_ascii=False, indent=1); open(out + '/weekly_report.md', 'w').write('\n'.join(L))
    json.dump({'date': TODAY, 'items': now}, open(state + '/weekly.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump(misses, open(state + '/misses.json', 'w'), indent=0)
    print(tot, 'first time', rep['first_time'][:3], len(rep['first_time']), 'not checked', rep['not_checked'])
    return rep


if __name__ == '__main__': run()
