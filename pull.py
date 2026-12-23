import json,gzip,time,urllib.request,urllib.error,os
UA={'user-agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36','accept':'application/json'}
def get(u):
    for k in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=40) as r: return json.loads(r.read()),r.geturl()
        except urllib.error.HTTPError as e:
            if e.code==429: time.sleep(65); continue
            raise
    raise RuntimeError('rate limited')
B={'echt':'https://www.echt.com.au','tlf':'https://tlfapparel.com','gymking':'https://thegymking.com','womensbest':'https://www.womensbest.com','pcheebum':'https://www.pcheebum.com'}
os.makedirs('raw',exist_ok=True); info={}
for b,o in B.items():
    i=info[b]={}
    try: m,u=get(o+'/meta.json'); i['meta']={k:m.get(k) for k in('name','currency','country','domain','url','published_products_count')}
    except Exception as e: i['meta_err']=str(e)
    P=[]
    try:
        for p in range(1,60):
            d,u=get(f'{o}/products.json?limit=250&page={p}'); i['final']=u
            if not d.get('products'): break
            P+=d['products']; time.sleep(3)
    except Exception as e: i['err']=str(e)
    i['n']=len(P); json.dump(P,gzip.open(f'raw/{b}.json.gz','wt'))
    print(b,i)
json.dump(info,open('raw/info.json','w'),indent=1)
