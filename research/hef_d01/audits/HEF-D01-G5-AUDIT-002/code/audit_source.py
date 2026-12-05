import csv,sys,json,hashlib,collections
from pathlib import Path
root=Path(sys.argv[1]); manifest=json.loads((root.parent/'source_manifest.json').read_text())
for r in manifest:
 p=root/r['path'].split('research/hef_d01/',1)[1];b=p.read_bytes();assert hashlib.sha1(f'blob {len(b)}\\0'.encode().replace(b'\\0',b'\x00')+b).hexdigest()==r['git_blob_sha'],p
read=lambda p:list(csv.DictReader((root/p).open(encoding='utf-8')))
a=read('out/gate5a/api_pilot50_ledger.csv');h=read('out/gate5a/holding_firms.csv');g=read('out/gate3/accounting_material_gaps.csv')
assert len(a)==len({(r['corp_code'],r['period_end']) for r in a})==50
assert len(h)==len({r['stock_code'] for r in h})==102
n=0
for r in g:
 A,L,E=(int(r[x+'__cur_balance']) for x in ('assets','liabilities','equity'));d=A-L-E;n+=abs(d)>10**6 and abs(d)*1000>abs(A)
assert n==len(g)==57
print(json.dumps({'api':collections.Counter(r['verdict'] for r in a),'holding':collections.Counter(r['e1_ind715']+'|'+r['e2_revenue_equity_method'] for r in h),'accounting':n},ensure_ascii=False,indent=2))
