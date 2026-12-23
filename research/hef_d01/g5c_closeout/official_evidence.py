"""Content checks for the exact two public DART Celltrion correction notices."""
import hashlib,re,html
from pathlib import Path
URL='https://dart.fss.or.kr/report/viewer.do?'
DOC={
'20200410002837':('7285056','837','29494','8c80fadad1dff411463056cb0becb47388b90bbd4896d8c5b22a24941204bd6d'),
'20220512000850':('8656792','837','132874','a7f15447a189863545ca6387c11ce7d275351f3329c1a87d95e1f66c0247690f')}
def urls():
 return {r:f'{URL}rcpNo={r}&dcmNo={a}&eleId=1&offset={b}&length={c}&dtd=dart3.xsd' for r,(a,b,c,_) in DOC.items()}
def verify(dir):
 result={}
 for r,(_,_,_,digest) in DOC.items():
  b=(Path(dir)/(r+'.body.html')).read_bytes();h=hashlib.sha256(b).hexdigest()
  assert h==digest,(r,'primary bytes drift')
  s=html.unescape(re.sub('<[^>]+>',' ',b.decode('utf-8')))
  assert '사업보고서 (2019.12)' in s and '2020년 3월 30일' in s
  # Scope/cell text checks are pinned; values and dimensions independently checked
  # against exact XBRL facts in the inherited native M0 replay.
  if r.startswith('2020'):
   assert '타법인출자 현황' in s and '표 일부 기재 오류에 따른 부분 수정' in s and 'III. 재무에 관한 사항' not in s
  else:
   amounts=('378,058,980,939','381,532,472,575','359,917,605,596','363,391,097,232')
   assert all(re.search(r'영업이익\s+'+a,s) for a in amounts) and '재무제표 재작성' in s
  result[r]={'url':urls()[r],'sha256':h,'content_status':'PINNED_PRIMARY_BODY_MATCHED'}
 return result
def status(dir,registry):
 """원문이 있으면 해시와 문구를 확인하고, 없으면 확인하지 않았다고 적는다."""
 pinned={e['child']['receipt']:e['evidence'] for e in registry['effects']}
 assert set(pinned)==set(DOC) and all(pinned[r]['sha256']==DOC[r][3] and pinned[r]['url']==urls()[r] for r in DOC),'registry and pinned notices differ'
 have=[(Path(dir)/(r+'.body.html')).is_file() for r in DOC]
 if any(have):return verify(dir)
 return {r:{'url':urls()[r],'sha256':DOC[r][3],'content_status':'NOT_RECHECKED_THIS_RUN'} for r in DOC}
if __name__=='__main__':
 import sys,subprocess,json
 d=Path(sys.argv[1]);d.mkdir(parents=True,exist_ok=True)
 if '--fetch' in sys.argv:
  for r,url in urls().items():
   subprocess.run(['curl','-fLsS','--max-time','25',url,'-o',str(d/(r+'.body.html'))],check=True)
 print(json.dumps(verify(d),ensure_ascii=False,indent=2))
