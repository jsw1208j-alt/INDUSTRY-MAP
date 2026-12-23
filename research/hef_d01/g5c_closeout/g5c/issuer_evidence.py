from __future__ import annotations
import ast,re
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from datetime import date
class Text(HTMLParser):
 def __init__(self):super().__init__();self.rows=[];self.current=None;self.all=[]
 def handle_starttag(self,t,a):
  if t=='tr':self.current=[]
 def handle_endtag(self,t):
  if t=='tr' and self.current is not None:self.rows.append(re.sub(r'\s+',' ',' '.join(self.current)).strip());self.current=None
 def handle_data(self,s):
  self.all.append(s)
  if self.current is not None:self.current.append(s)
def extract(p,sha):
 b=Path(p).read_bytes()
 assert sha256(b).hexdigest()==sha,(p,'archive drift')
 r=Text();r.feed(b.decode('utf-8-sig'));return r
def check_pages(one,two,three,four):
 a=extract('public_sources/celltrion_20180312.htm',one)
 row=[t for t in a.rows if '회사코드' in t and re.search(r'\b068270\b',t) and '셀트리온' in t]
 assert len(row)>=1,row
 b=extract('public_sources/celltrion_20190312.htm',two)
 assert any('2018년 2월 9일' in s and '유가증권시장' in s for s in b.all)
 c=extract('public_sources/celltrion_20220113.htm',four)
 assert any('회사코드' in t and re.search(r'\b068270\b',t) and '셀트리온' in t for t in c.rows)
 h=extract('public_sources/halla_20141107.htm',three)
 assert any(all(k in s for k in ('한라홀딩스','2014년 9월 1일','지주회사')) for s in h.all)
PINS=dict(one='efc492e336e3bbdd287a84ba4c09f53affd0d74ae077e1f9160f20772b384bb1',two='6716db889e4178a976a65fb0517f94fd10d22bbfcb1ee4b5fed4f352f2b71fa4',three='18d47559352c86d52795632c8be4240e4a6d6083018be953f1cf3737217e4f89',four='64d161d825beb097a13fd596818c1646fd8ee15062bf63274c4ddc07d47ecd64')
PAGES=('celltrion_20180312','celltrion_20190312','celltrion_20220113','halla_20141107')
def identity():
 one,two,three,four=(PINS[k] for k in ('one','two','three','four'))
 have=[Path('public_sources',p+'.htm').is_file() for p in PAGES]
 # 일부만 있으면 멈춘다. 하나도 없으면 고정 기록을 쓰되 재확인하지 않았다고 결과에 남긴다.
 if any(have):check_pages(**PINS)
 recheck='VERIFIED_THIS_RUN' if any(have) else 'NOT_RECHECKED_THIS_RUN'
 return {'00413046':{'ticker':'068270','historical_cross_reference_is_only_for_tested_cases':True,'public_date':'2018-03-12','ticker_source':'https://kind.krx.co.kr/external/2018/03/12/000072/20180312000191/00636.htm','ticker_sha256':one,'reconfirmation_date':'2022-01-13','reconfirmation_source':'https://kind.krx.co.kr/external/2022/01/13/000306/20220113000975/00636.htm','reconfirmation_sha256':four,
   'listing_history_source':'https://kind.krx.co.kr/external/2019/03/12/000725/20190312001852/00591.htm','listing_history_as_of':'2019-03-12','listing_history_sha256':two,'proof_scope':'BOUNDED_CORROBORATION_NOT_FULL_DB024','krx_pages':recheck},
  '00299002':{'ticker':None,'hold':'NO_VERIFIED_HISTORICAL_SECURITY_EDGE_USED','holding_event_as_source':'2014-09-01','public_date':'2014-11-07','holding_source':'https://kind.krx.co.kr/external/2014/11/07/000606/20141107001337/10001.htm','holding_sha256':three,'proof_scope':'COMPANY_CLASS_CONTEXT_NOT_A_DART_RECEIPT_JOIN'},
  **{c:{'ticker':None,'hold':'NO_VERIFIED_HISTORICAL_SECURITY_EDGE_USED'} for c in ('01183407','00169215','00165060')}}
def native(con):
 t=ast.parse(Path('upstream/build_store.py').read_bytes())
 upstream_sql=[n.value for n in ast.walk(t) if isinstance(n,ast.Constant) and isinstance(n.value,str)]
 for name in ('filing_entities_asof','entity_class_asof','strict_value_asof','research_eligible_value_asof'):
  stmt,=[s for s in upstream_sql if s.startswith('CREATE MACRO '+name+'(t)')]
  con.execute(stmt)
