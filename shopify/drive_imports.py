"""Load products.json pages saved by hand (Drive > feed_imports > <brand_id>) for shops that refuse the crawler.

The owner opens https://<shop>/products.json?limit=250&page=1,2,3... in his own browser and drops the saved
pages in the brand's folder. Only the newest batch is read, and only once (state/imports.json).
Writes shopify/out/items_<brand>.tsv through scrape.mjs --file, and shopify/out/imports.json.
"""
import datetime as dt, json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = '1pYzD8kmHrCyQbqXDdurcn5ANdNhU5KoP'          # Drive > feed_imports
STATE, OUT = HERE + '/state/imports.json', HERE + '/out/imports.json'
PENDING = HERE + '/out/imports_state.json'          # becomes STATE once sync_v3.py has written the sheets
NOT_BEFORE = '2026-11-25T23:59:59'                   # v3 already holds data from 25 Nov: older files are ignored


def main():
    waiting = json.load(open(OUT)) if os.path.exists(PENDING) and os.path.exists(OUT) else []     # read earlier, not in the sheets yet
    json.dump(waiting, open(OUT, 'w'))
    import google.auth.transport.requests as tr
    from google.oauth2.service_account import Credentials
    cred = Credentials.from_service_account_info(json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']), scopes=['https://www.googleapis.com/auth/drive.readonly'])
    s = tr.AuthorizedSession(cred); api = 'https://www.googleapis.com/drive/v3/files'
    def ls(q):
        r = s.get(api, params={'q': q + ' and trashed=false', 'fields': 'files(id,name,mimeType,modifiedTime,createdTime)', 'pageSize': 1000}); r.raise_for_status(); return r.json()['files']
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    if waiting: state.update(json.load(open(PENDING)))
    loaded = list(waiting)
    for d in ls(f"'{ROOT}' in parents and mimeType='application/vnd.google-apps.folder'"):
        files = [f for f in ls(f"'{d['id']}' in parents") if f['name'].lower().endswith(('.json', '.txt'))]
        if not files: continue
        stamp = lambda f: f['createdTime'][:19]
        new = max(map(stamp, files))
        if new <= max(state.get(d['name'], ''), NOT_BEFORE): print(d['name'], 'nothing new since', new); continue
        cut = (dt.datetime.fromisoformat(new) - dt.timedelta(hours=12)).isoformat()
        batch = [f for f in files if stamp(f) >= cut]
        with tempfile.TemporaryDirectory() as t:
            paths = []
            for f in batch:
                r = s.get(f"{api}/{f['id']}", params={'alt': 'media'}); r.raise_for_status()
                paths.append(f"{t}/{f['id']}.json"); open(paths[-1], 'wb').write(r.content)
            subprocess.run(['node', HERE + '/scrape.mjs', '--file', d['name'], *paths], check=True)
        loaded += [d['name']] if d['name'] not in loaded else []; state[d['name']] = new
    json.dump(loaded, open(OUT, 'w')); json.dump(state, open(PENDING, 'w'), indent=0)
    print('imported', loaded)


if __name__ == '__main__':
    try: main()
    except Exception as e: print('hand-saved feeds skipped:', str(e)[:300]); sys.exit(0)
