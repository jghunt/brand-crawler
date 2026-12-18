"""Push the Shopify scrape (shopify/out/items_*.tsv) into the v3 catalogue sheets.

Incremental and non-destructive. It never rebuilds or deletes rows:
  - existing items: only fields the SHOP changed since the last sync (new scrape vs state/baseline) are
    written, so hand corrections in the sheets stay. last_seen is refreshed.
  - new items: appended, with their collection / colour / measurement / variant rows when missing.
    Formula columns are copied from row 2. Construction columns stay blank (needs_assessment = true).
  - items gone from a shop: marked 'discontinued' once missing in 2 checks in a row (weekly checks count).
  - products scraped before but absent from the sheet were removed on purpose (men's, unisex, shoes): kept out.
  - a brand whose feed failed, or returned under 60% of its usual products, is skipped and noted in last_error.
Usage: sync_v3.py [--dry-run]
"""
import csv, datetime as dt, glob, json, os, re, shutil, sys, collections as C
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import idstd as T
csv.field_size_limit(10**9)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT, STATE = HERE + '/out', HERE + '/state'
BOOKS = {'collections': '1Kys1fgdYPDa5YDw9bJLTBJ-295gdVjZIbyyHLNwJ-Ac',
         'products': '1t5yhWX0A0fk6BykuhVBUrGKiXP7pjBnKFlM9oTpQf9Y',
         'brands': '1QERWxGSbXwg83pvEyX6LeTy_y8J0YeMLrTFJr1HAmXg'}
TODAY = dt.date.today().isoformat()
MIN_SHARE = 0.6
TRACKED = ['price_current', 'price_full', 'on_sale', 'colours', 'colour_count', 'sizes', 'size_range', 'fabric_blend']
NUM = {'price_current', 'price_full', 'price_full_chf', 'colour_count', 'elastane_pct', 'stated_inseam_in', 'stated_inseam_cm'}
GENDER = re.compile(r"\bunisexe?\b|\bbr:unisex\b|\bmen'?s?\b|\bmale\b|\bhommes?\b|\bherren\b|bvcategory:men\b|\w+men\b(?<!women)(?<!specimen)|size-chart-men\b", re.I)
SHOE = re.compile(r'\b(shoes?|sneakers?|trainers|boots?|slides|sandals?|slippers?)\b', re.I)
LOUNGE = re.compile(r'loung|sweat(shirt|pant|short)|jogger|hoodie|fleece|pyjama|\bpj\b|cosy|cozy|knit|cardigan', re.I)
ACCESSORY = re.compile(r'\baccessor|\bcarte cadeau|\bclaw clips?\b|\bhair\b|\bscar(f|ves)\b|\bmittens?\b|\bgloves?\b|\bear\s*(warmers?|muffs?)\b|\bbalaclavas?\b|\bflag\b|\bduffle\b|\bpouch\b|\bcosmetic\b|\bcrossbody\b|\bkey\s*chain|\bknee sleeves?\b|advent calendar|\bbody care\b|\bgift bundle\b', re.I)
JUNK = re.compile(r'\breward\b|\bpoints\b|gift\s*card|\bsample\b', re.I)
TITLE_COLOUR = {'bo tee': r' in ([a-z0-9][a-z0-9 /&-]+)$', 'born primitive': r'\(([^()]+)\)$'}      # shops that name the colour only in the title
LIMITED = re.compile(r'limited|capsule|collab|\bedition\b|\bx [a-z]', re.I)
WORDS = {'small': 's', 'medium': 'm', 'x-small': 'xs', 'extra small': 'xs', 'xsmall': 'xs', '2xs': 'xxs', 'xx-small': 'xxs', '2x-small': 'xxs', 'taille unique': 'one size', 'o/s': 'one size', 'os': 'one size'}
SIZES = {'xxs', 'xs', 's', 'm', 'one size', 'xxs-xs', 'xs-s', 's-m'}      # catalogue keeps sizes up to m
LENGTHS = {'short', 'regular', 'long', 'tall', 'petite'}


def size_of(tok):
    t = re.sub(r'\s+', ' ', tok.lower().strip())
    length = ''
    m = re.fullmatch(r'(.+?)\s*(?:-|/|\s)\s*(short|regular|long|tall|petite)', t)
    if m: t, length = m.group(1).strip(), m.group(2)
    t = WORDS.get(t, t)
    parts = [WORDS.get(p.strip(), p.strip()) for p in re.split(r'\s*/\s*|\s+-\s+|(?<=s)-(?=[sm]$)', t)]
    if len(parts) == 2: t = '-'.join(parts)
    return (t, length) if t in SIZES else None


def split(v): return [x.strip() for x in str(v or '').split('|') if x.strip()]
def key_brand(b): return T.brand(b)


def a1(n):
    s = ''
    while n: n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s


def num(v):
    try:
        f = float(v); return int(f) if f == int(f) else f
    except (TypeError, ValueError): return v


class Google:
    def __init__(self):
        import gspread
        from google.oauth2.service_account import Credentials
        info = json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'])
        self.gc = gspread.authorize(Credentials.from_service_account_info(info, scopes=['https://www.googleapis.com/auth/spreadsheets']))
        self.sh = {k: self.gc.open_by_key(v) for k, v in BOOKS.items()}
    @staticmethod
    def retry(fn):
        import time, gspread
        for k in range(7):
            try: return fn()
            except gspread.exceptions.APIError as e:
                if e.response.status_code not in (429, 500, 502, 503) or k == 6: raise
                time.sleep(20 + 10 * k)
    def get(self, book, rng, formula=False): return self.many(book, [rng], formula)[0]
    def many(self, book, rngs, formula=False):
        r = self.retry(lambda: self.sh[book].values_batch_get(rngs, params={'valueRenderOption': 'FORMULA' if formula else 'UNFORMATTED_VALUE'}))
        return [x.get('values', []) for x in r['valueRanges']]
    def grid(self, book, tab):
        w = self.retry(lambda: self.sh[book].worksheet(tab)); return w.id, w.row_count
    def write(self, book, data, formulas=False):
        for i in range(0, len(data), 1500):
            self.retry(lambda i=i: self.sh[book].values_batch_update({'valueInputOption': 'USER_ENTERED' if formulas else 'RAW', 'data': [{'range': r, 'values': v} for r, v in data[i:i + 1500]]}))
    def batch(self, book, reqs):
        if reqs: self.retry(lambda: self.sh[book].batch_update({'requests': reqs}))


class Tab:
    """a tab read into memory, addressed by header name"""
    def __init__(self, g, book, tab, cols=None):
        self.g, self.book, self.tab = g, book, tab
        self.head = [str(x) for x in g.get(book, f'{tab}!1:1')[0]]
        self.ix = {h: i for i, h in enumerate(self.head)}
        self.col = {}
        cols = list(cols or self.head)
        for h, v in zip(cols, g.many(book, [f'{tab}!{a1(self.ix[h] + 1)}2:{a1(self.ix[h] + 1)}' for h in cols])):
            self.col[h] = [(r[0] if r else '') for r in v]
        self.n = max((len(v) for v in self.col.values()), default=0)
        for v in self.col.values(): v += [''] * (self.n - len(v))
        self.dirty = C.defaultdict(dict); self.new = []
    def set(self, h, i, v):
        if str(self.col[h][i]) != str(v): self.col[h][i] = v; self.dirty[h][i] = v
    def flush(self):
        data = []
        for h, cells in self.dirty.items():
            L = a1(self.ix[h] + 1); idx = sorted(cells); s = 0
            for e in range(1, len(idx) + 1):
                if e == len(idx) or idx[e] != idx[e - 1] + 1:
                    run = idx[s:e]; data.append((f'{self.tab}!{L}{run[0] + 2}:{L}{run[-1] + 2}', [[cells[i]] for i in run])); s = e
        self.g.write(self.book, data); self.dirty.clear()
    def append(self):
        f = (self.g.get(self.book, f'{self.tab}!2:2', formula=True) or [[]])[0]
        fx = {i: str(v) for i, v in enumerate(f) if str(v).startswith('=')}
        if self.new:
            sid, rows = self.g.grid(self.book, self.tab)
            a, b = self.n + 2, self.n + 1 + len(self.new)            # sheet rows, 1-based inclusive
            if b > rows: self.g.batch(self.book, [{'appendDimension': {'sheetId': sid, 'dimension': 'ROWS', 'length': b - rows}}])
            segs = []
            for i in (i for i in range(len(self.head)) if i not in fx):
                if segs and segs[-1][1] == i - 1: segs[-1][1] = i
                else: segs.append([i, i])
            for p in range(0, len(self.new), 2000):
                block = self.new[p:p + 2000]
                for x, y in segs:
                    self.g.write(self.book, [(f'{self.tab}!{a1(x + 1)}{a + p}:{a1(y + 1)}{a + p + len(block) - 1}', [[r.get(self.head[i], '') for i in range(x, y + 1)] for r in block])])
        if fx: self.fill_formulas(fx, self.n + len(self.new))
    def fill_formulas(self, fx, n):
        """give every data row without formulas the ones from row 2 (new rows, or rows left by an interrupted run)"""
        L = a1(min(fx) + 1)
        have = self.g.get(self.book, f'{self.tab}!{L}2:{L}', formula=True)
        todo = [i + 2 for i in range(n) if i >= len(have) or not have[i] or have[i][0] == '']
        runs = []
        for r in todo:
            if runs and runs[-1][1] == r - 1 and r - runs[-1][0] < 1000: runs[-1][1] = r
            else: runs.append([r, r])
        cols = []
        for i in sorted(fx):
            if cols and cols[-1][-1] == i - 1: cols[-1].append(i)
            else: cols.append([i])
        for x, y in runs:
            self.g.write(self.book, [(f'{self.tab}!{a1(c[0] + 1)}{x}:{a1(c[-1] + 1)}{y}', [[at_row(fx[i], r) for i in c] for r in range(x, y + 1)]) for c in cols], formulas=True)


def at_row(formula, r):
    """row-2 formula moved to row r: relative references only, text in quotes untouched"""
    return '"'.join(p if k % 2 else re.sub(r'(?<![A-Za-z0-9_$!:.])([A-Z]{1,3})2(?![0-9A-Za-z_(:])', rf'\g<1>{r}', p) for k, p in enumerate(formula.split('"')))


def read_items(path):
    R = list(csv.reader(open(path, encoding='utf-8'), delimiter='\t', quoting=csv.QUOTE_NONE))
    return [dict(zip(R[0], r)) for r in R[1:] if len(r) >= len(R[0])]


def load_json(p, default):
    return json.load(open(p)) if os.path.exists(p) else default


EPOCH = dt.date(1899, 12, 30)
def serial(d): return (dt.date.fromisoformat(d) - EPOCH).days                      # sheets date number
def iso(v): return (EPOCH + dt.timedelta(days=int(v))).isoformat() if isinstance(v, (int, float)) else str(v)


def wanted(it):
    """golden rules: women's only, no shoes; no accessories or gift cards"""
    t2 = it['product_title'] + ' ' + it['scope_category']
    return not (SHOE.search(t2) or JUNK.search(t2) or ACCESSORY.search(t2) or it['scope_category'].lower() == 'internal' or GENDER.search(re.sub(r'wom[ae]n\S*|damen', ' ', (t2 + ' ' + it['brand_tags']).lower())))


def chf_rate(cur):
    """only for a currency the sheet has never used"""
    import urllib.request
    try: return round(json.load(urllib.request.urlopen(f'https://api.frankfurter.dev/v1/latest?base={cur.upper()}&symbols=CHF', timeout=20))['rates']['CHF'], 4)
    except Exception as e: print('no chf rate for', cur, e); return None


def line_of(it, known):
    """product line without its colour; reuse the brand's existing line name when the title starts with one"""
    s = re.sub(r'\s*[‘’“”"\'][^‘’“”"\']+[‘’“”"\']\s*$', '', it['product_line']).strip()
    for c in sorted(split(it['colours']), key=len, reverse=True):
        s = re.sub(r'(?:\s+in|\s*[-–—/(])?\s*' + re.escape(c) + r'\)?\s*$', '', s).strip()
    s = re.sub(r'\s+in$', '', s).strip() or it['product_type']
    b = key_brand(it['brand_id'])
    return s, known.get((b, T.part(s), it['product_type']))


def run(g, dry=False, out=OUT, state=STATE):
    log = load_json(sorted(glob.glob(out + '/log_*.json'))[-1], [])
    errors = {key_brand(x['brand']): x['error'] for x in log if x.get('error')}
    good = [x['brand'] for x in log if not x.get('error')]
    imports = load_json(out + '/imports.json', [])               # brands loaded from hand-saved files
    good += [b for b in imports if b not in good]
    for b in imports: errors.pop(key_brand(b), None)
    stamps = {**load_json(state + '/imports.json', {}), **load_json(out + '/imports_state.json', {})}
    misses, kept_out = load_json(state + '/misses.json', {}), set(load_json(state + '/kept_out.json', []))

    items = Tab(g, 'collections', 'collection_items', ['item_id', 'collection_id', 'brand_id', 'status', 'product_line', 'product_type', 'source_product_id',
                'price_current', 'price_full', 'currency', 'price_full_chf', 'on_sale', 'colours', 'colour_count', 'sizes', 'size_range', 'fabric_blend', 'brand_updated_at', 'last_seen'])
    colls = Tab(g, 'collections', 'collections', ['collection_id', 'status'])
    cols = Tab(g, 'collections', 'collection_colours', ['collection_id', 'colour', 'colour_family', 'status', 'tone', 'seasons', 'sexualizing', 'cul_display', 'tétons_display'])
    meas = Tab(g, 'collections', 'collection_measurement', ['collection_id', 'size_code', 'length'])
    var = Tab(g, 'products', 'variants', ['variant_id', 'size_code', 'colour', 'colour_family', 'garment_group', 'size_key', 'assess_with', 'fit_id', 'her_size_code', 'her_cul_cut_code', 'size_vs_her', 'fit_check'])
    brands = Tab(g, 'brands', 'brands', ['brand_id', 'last_scraped', 'products_found', 'last_error'])
    tmap = {r[0]: r for r in g.get('collections', 'product_type_map!A2:H')}
    tmh = [str(x) for x in g.get('collections', 'product_type_map!1:1')[0]]

    I = items.col
    row = {(I['brand_id'][i], str(I['source_product_id'][i])): i for i in range(items.n)}
    by_page = {I['item_id'][i]: i for i in range(items.n)}
    per_brand = C.Counter(I['brand_id'])
    known, rate = {}, C.defaultdict(C.Counter)
    for i in range(items.n):
        known.setdefault((I['brand_id'][i], T.part(I['product_line'][i]), I['product_type'][i]), I['collection_id'][i])
        try: rate[I['currency'][i]][round(float(I['price_full_chf'][i]) / float(I['price_full'][i]), 3)] += 1
        except (ValueError, ZeroDivisionError): pass
    rate = {k: v.most_common(1)[0][0] for k, v in rate.items()}
    have_coll = set(colls.col['collection_id'])
    have_col = set(zip(cols.col['collection_id'], cols.col['colour']))
    have_col_id = {T.extend(a, b) for a, b in have_col}
    have_meas = {(a, str(b), str(c)) for a, b, c in zip(meas.col['collection_id'], meas.col['size_code'], meas.col['length'])}
    V = var.col; have_var = set(V['variant_id'])
    look, lookw = {}, C.defaultdict(C.Counter)
    K = cols.col
    for i in range(cols.n):
        t = tuple(K[h][i] for h in ('colour_family', 'tone', 'seasons', 'sexualizing', 'cul_display', 'tétons_display'))
        look.setdefault(K['colour'][i], t)
        for w in set(T.part(K['colour'][i]).split()): lookw[w][t] += 1
    def attrs(c):
        if c in look: return look[c]
        for w in reversed(T.part(c).split()):
            if w in lookw: return lookw[w].most_common(1)[0][0]
        return ('neutral', '', '', 'false', 'false', 'false')
    her = {V['fit_id'][i]: (V['her_size_code'][i], V['her_cul_cut_code'][i]) for i in range(var.n)}
    vs = {(V['fit_id'][i], str(V['size_code'][i])): (V['size_vs_her'][i], V['fit_check'][i]) for i in range(var.n)}
    def tm(pt, name):
        r = tmap.get(pt); i = tmh.index(name) if name in tmh else -1
        return r[i] if r and 0 <= i < len(r) else ''

    rep = {'date': TODAY, 'brands': {}, 'failed': errors, 'new_products': []}
    touched, done = set(), []
    def ensure(cid, it, b):
        """colour, measurement and variant rows for one product"""
        pt = it['product_type']; gg, sk, aw = tm(pt, 'garment_group'), tm(pt, 'size_key'), tm(pt, 'assess_with')
        sizes = [s for s in dict.fromkeys(size_of(x) for x in split(it['sizes'])) if s]
        for n, c in enumerate(split(it['colours'])):
            a = attrs(c); colid = T.extend(cid, c)
            if (cid, c) not in have_col and colid not in have_col_id:
                have_col.add((cid, c)); have_col_id.add(colid)
                cols.new.append({'collection_id': cid, 'colour': c, 'colour_family': a[0], 'status': 'live', 'is_hero': 'false',
                                 'image_url': split(it['image_urls'])[0] if split(it['image_urls']) else '', 'tone': a[1], 'seasons': a[2], 'sexualizing': a[3], 'cul_display': a[4], 'tétons_display': a[5]})
            for s, l in sizes:
                vid = T.extend(cid, s, l, c)
                if vid in have_var: continue
                have_var.add(vid); fit = T.join(b, sk) if sk else ''; h = her.get(fit, ('', '')); v = vs.get((fit, s), ('', ''))
                var.new.append({'variant_id': vid, 'collection_id': cid, 'size_code': s, 'length': l, 'colour': c, 'colour_id': colid, 'colour_family': a[0],
                                'measurement_id': T.extend(cid, s, l), 'brand_id': b, 'garment_group': gg, 'size_key': sk, 'assess_with': aw, 'fit_id': fit,
                                'her_size_code': h[0], 'her_cul_cut_code': h[1], 'size_vs_her': v[0], 'fit_check': v[1]})
        for s, l in sizes:
            if (cid, s, l) not in have_meas and s in ('xxs', 'xs', 's', 'm'):
                have_meas.add((cid, s, l)); meas.new.append({'collection_id': cid, 'size_code': s, 'length': l, 'measurement_source': 'brand chart'})

    for slug in good:
        b = key_brand(slug); p = f'{out}/items_{slug}.tsv'
        if not os.path.exists(p): errors[b] = 'no file'; continue
        scr = {}
        for it in read_items(p): scr.setdefault(str(it['source_product_id']), it)
        bp = f'{state}/baseline/items_{slug}.tsv'
        base = {str(x['source_product_id']): x for x in read_items(bp)} if os.path.exists(bp) else {}
        usual = len(base) or per_brand[b]
        if len(scr) < MIN_SHARE * usual:
            errors[b] = f'only {len(scr)} of about {usual} products returned'; continue
        for pid in base:
            if (b, pid) not in row: kept_out.add(f'{b}|{pid}')
        for pid, it in scr.items():                              # relisted: same page, new shop id
            i = by_page.get(T.item(it['product_key'].lower()))
            if (b, pid) not in row and i is not None and str(I['source_product_id'][i]) not in scr:
                del row[(b, str(I['source_product_id'][i]))]; row[(b, pid)] = i; items.set('source_product_id', i, pid)
        st = C.Counter(found=0)
        for cur in {x['currency'].lower() for x in scr.values()} - set(rate): rate[cur] = chf_rate(cur)
        for pid, it in scr.items():
            it = {k: (v if k in ('product_url', 'image_urls') else v.lower()) for k, v in it.items()}
            k = f'{b}|{pid}'; i = row.get((b, pid))
            if i is not None:
                st['found'] += 1; old = base.get(pid); changed = []
                for f in (TRACKED if old is not None else ['price_current', 'price_full', 'on_sale', 'sizes', 'size_range']):
                    nv = it.get(f, '')
                    if nv == '' or (old is not None and str(old.get(f, '')).lower() == nv): continue
                    if str(num(nv) if f in NUM else nv) == str(I[f][i]): continue
                    items.set(f, i, num(nv) if f in NUM else nv); changed.append(f)
                if I['currency'][i] != it['currency']:                 # row was priced in another store's currency
                    items.set('currency', i, it['currency'])
                    for f in ('price_current', 'price_full'): items.set(f, i, num(it[f]))
                    changed += ['currency', 'price_full']
                if 'price_full' in changed and rate.get(it['currency']): items.set('price_full_chf', i, round(float(it['price_full']) * rate[it['currency']], 2))
                if changed: st['changed'] += 1; st['price_changed'] += any(f.startswith('price') for f in changed); items.set('brand_updated_at', i, it['brand_updated_at'])
                if I['status'][i] == 'discontinued': items.set('status', i, 'live'); st['back'] += 1; touched.add(I['collection_id'][i])
                items.set('last_seen', i, TODAY); misses.pop(k, None)
                if 'colours' in changed or 'sizes' in changed:
                    ensure(I['collection_id'][i], {**it, 'colours': I['colours'][i], 'product_type': I['product_type'][i]}, b)
                continue
            if k in kept_out: continue
            if not wanted(it): kept_out.add(k); st['kept_out'] += 1; continue
            m = re.search(TITLE_COLOUR.get(b, '$^'), it['product_title'])
            if m and not it['colours']: it['colours'], it['colour_count'] = m.group(1).strip(), '1'
            line, cid = line_of(it, known)
            if not cid: cid = T.join(b, line, it['product_type']); known[(b, T.part(line), it['product_type'])] = cid
            if cid not in have_coll:
                have_coll.add(cid); st['new_collections'] += 1
                colls.new.append({'collection_id': cid, 'brand_id': b, 'collection_name': line, 'product_type': it['product_type'],
                    'category': 'loungewear' if LOUNGE.search(it['product_title']) else 'activewear', 'status': 'live',
                    'line_type': 'limited' if LIMITED.search(it['product_title']) else 'core', 'usp': re.split(r'(?<=[.!?])\s', it['description'])[0][:200],
                    'fabric_name': it['fabric_name'] or 'not named by brand', 'fabric_blend': it['fabric_blend'], 'elastane_source': 'brand page' if it['fabric_blend'] else '',
                    'stated_features': it['stated_features'], 'squat_proof_claim': it['squat_proof_claim'] or 'false', 'source_url': it['product_url'],
                    'source_note': f'added by the shopify sync on {TODAY}; construction columns still to be assessed'})
            iid = T.item(it['product_key'])
            if iid in by_page: continue
            by_page[iid] = -1
            r = {h: it.get(h, '') for h in items.head}
            r.update(item_id=T.item(it['product_key']), collection_id=cid, brand_id=b, scraped_brand_name=it['brand_name'], product_line=line,
                     price_full_chf=round(float(it['price_full'] or 0) * rate[it['currency']], 2) if rate.get(it['currency']) else '', source='shopify json', first_seen=TODAY, last_seen=TODAY, needs_assessment='true')
            for f in NUM: r[f] = num(r.get(f, ''))
            items.new.append(r); st['new'] += 1; rep['new_products'].append([b, it['product_title'], cid]); ensure(cid, it, b)
        for (bb, pid), i in row.items():
            if bb != b or pid in scr or I['status'][i] != 'live': continue
            k = f'{b}|{pid}'; first = misses.setdefault(k, TODAY); st['missing'] += 1
            if first < (stamps[slug][:10] if slug in imports and slug in stamps else TODAY):      # a hand-saved file counts as one check
                items.set('status', i, 'discontinued'); st['discontinued'] += 1; touched.add(I['collection_id'][i]); misses.pop(k)
        rep['brands'][b] = dict(st); done.append((slug, b, st))

    # collections and colours with nothing live any more
    live = C.Counter(); livec = set()
    for i in range(items.n):
        if I['status'][i] == 'live':
            live[I['collection_id'][i]] += 1; livec |= {(I['collection_id'][i], c) for c in split(I['colours'][i])}
    for r in items.new: live[r['collection_id']] += 1; livec |= {(r['collection_id'], c) for c in split(r['colours'])}
    for i, c in enumerate(colls.col['collection_id']):
        if c in touched: colls.set('status', i, 'live' if live[c] else 'not listed')
    for i, c in enumerate(K['collection_id']):
        if c in touched: cols.set('status', i, 'live' if (c, K['colour'][i]) in livec else 'not listed')

    bi = {v: i for i, v in enumerate(brands.col['brand_id']) if v}
    def note(i, msg):
        keep = [s for s in str(brands.col['last_error'][i]).split('; ') if s and not re.match(r'\d{4}-\d\d-\d\d |rows are from |nothing in the catalogue', s)]
        brands.set('last_error', i, '; '.join(keep + ([msg] if msg else [])))
    newc = C.Counter(r['brand_id'] for r in items.new)
    for slug, b, st in done:
        if b in bi: brands.set('last_scraped', bi[b], serial(TODAY)); brands.set('products_found', bi[b], st['found'] + newc[b]); note(bi[b], '')
    for b, e in errors.items():
        if b in bi: note(bi[b], f"{TODAY} run failed ({e.lower()}); " + (f"rows are from the {iso(brands.col['last_scraped'][bi[b]])} scrape" if per_brand[b] else 'nothing in the catalogue yet'))

    rep['totals'] = {'brands_ok': len(done), 'new_products': len(items.new), 'new_collections': len(colls.new), 'new_colours': len(cols.new),
                     'new_measurements': len(meas.new), 'new_variants': len(var.new), 'changed': sum(s['changed'] for _, _, s in done),
                     'price_changed': sum(s['price_changed'] for _, _, s in done), 'missing': sum(s['missing'] for _, _, s in done), 'discontinued': sum(s['discontinued'] for _, _, s in done)}
    print(json.dumps(rep['totals'])); print('failed', errors)
    if not dry:
        # parents before children; a re-run after a crash adds only what is still missing
        for t in (colls, cols, meas, items, var): t.append()
        for t in (items, colls, cols, brands): t.flush()
        json.dump(misses, open(state + '/misses.json', 'w'), indent=0); json.dump(sorted(kept_out), open(state + '/kept_out.json', 'w'), indent=0)
        os.makedirs(state + '/baseline', exist_ok=True)
        for slug, _, _ in done: shutil.copy(f'{out}/items_{slug}.tsv', state + '/baseline/')
        if os.path.exists(out + '/imports_state.json'): shutil.move(out + '/imports_state.json', state + '/imports.json')
        json.dump([], open(out + '/imports.json', 'w'))
        json.dump(rep, open(out + '/sync_report.json', 'w'), indent=1, ensure_ascii=False)
    return rep, dict(items=items, colls=colls, cols=cols, meas=meas, var=var, brands=brands)


if __name__ == '__main__':
    try: g = Google()
    except PermissionError: sys.exit('NO ACCESS: share collections_list_v3, product_list_v3 and brand_list_v3 (Editor) with the service account, then re-run with skip_scrape')
    run(g, dry='--dry-run' in sys.argv)
