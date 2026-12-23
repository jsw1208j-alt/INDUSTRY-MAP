"""선택 실행: 비고 '정' 누락 의심 7개사와 짝이 되는 정정의 제목 연도가 XBRL 기간과 맞는지 본다.
필요한 묶음 7개(약 190MB)는 label_assets.txt 에 있다."""
import csv,hashlib,io,json,re,tarfile,zipfile
from collections import defaultdict
from pathlib import Path
PAIRS={'00111218':('20150331002479','20181109000291'),'00145686':('20190401001617','20240314000617'),'00308559':('20150515000808','20171201000317'),
 '01011526':('20220323001139','20230825000636'),'01098792':('20220322000967','20250305000334'),'01370863':('20240326000719','20250814001330'),'01494118':('20220809000215','20231215000374')}
import gzip
def rows(p): return list(csv.DictReader((gzip.open if p.endswith('gz') else open)(p,'rt',encoding='utf-8-sig')))
A={r['asset_name']:r['asset_sha256'] for r in rows('G5B_ASSET_MANIFEST.csv')}; S={r['raw_path']:r for r in rows('G5B_SOURCE_MANIFEST.csv')}; I={r['rcept_no']:r for r in rows('G5B_RECEIPT_INDEX.csv.gz')}
by=defaultdict(list)
for pair in PAIRS.values():
    for n in pair: p=f'xbrl/{n[:6]}/{n}.zip'; by[S[p]['asset_name']].append((n,p))
got={}
for a,want in by.items():
    b=Path('bundles',a).read_bytes(); assert hashlib.sha256(b).hexdigest()==A[a],a
    with tarfile.open(fileobj=io.BytesIO(b)) as t:
        for n,p in want:
            raw=t.extractfile(p).read(); assert hashlib.sha256(raw).hexdigest()==S[p]['sha256']
            with zipfile.ZipFile(io.BytesIO(raw)) as z: s=z.read(next(i for i in z.namelist() if i.endswith('.xbrl'))).decode('utf-8')
            got[n]=max(re.findall(r'DocumentPeriodEndDate[^>]*>(\d{4}-\d{2}-\d{2})<',s))
out=[]
for c,(o,m) in PAIRS.items():
    e=dict(corp_code=c)
    for role,n in (('marked_without_successor',o),('correction_whose_parent_is_unmarked',m)):
        e[role]=dict(receipt=n,title=I[n]['report_nm'],rm=I[n]['rm'],xbrl_period_end=got[n],title_matches_xbrl=got[n][:7].replace('-','.')==I[n]['period'])
    out.append(e)
Path('label_period_check.json').write_text(json.dumps(dict(approval=False,reading='제목 연도는 모두 XBRL 기간과 맞다. 정정이 전년도 보고서에 잘못 연결돼 비고 표시가 어긋났을 가능성이 있으나 DART 원문으로 확인하지 못했다.',pairs=out),ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
print(sum(e[r]['title_matches_xbrl'] for e in out for r in ('marked_without_successor','correction_whose_parent_is_unmarked')),'/ 14 titles match')
