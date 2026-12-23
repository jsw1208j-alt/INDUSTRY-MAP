"""동결 5-B 입력 → 접수번호별 사실 → 정본 판정. R3·R4·R6 실행기가 함께 쓰는 한 벌."""
from datetime import date,datetime
import hashlib,io,json
from pathlib import Path
from zipfile import ZipFile
import canonical,completeness,registry
from canonical import KEYS,VALUE,day,midnight
from order_policy import PUBLIC,SYSTEM
from g5c.boundaries import archived_chain
from g5c.currency_contract import envelope
from g5c.exact_unit import FactPin,supports,verify_monetary_fact
from g5c.pit_facts import Dataset,Hold

PINS={'G5B_ASSET_MANIFEST.csv':'c51523dd4d3aba4ba55da08fef7a042ca30321d53ddf4fe040c35f67c052c08e',
'G5B_SOURCE_MANIFEST.csv':'58317d1176995b07f22a70c4978e8497f713340d9a286df46f429a02d2123ec5',
'G5B_COLLECTION_LEDGER.csv':'3c9ccb808a071b2e725ea870acc326f57864967832c186bffd7e51693a7fd1db',
'G5B_RECEIPT_INDEX.csv.gz':'49ecb672d020cf63a08347791c89bde06aea52cf098cf54bc93643c76e83a3d9'}
# R6 판본 규칙 파일. 한 바이트라도 바뀌면 멈춘다.
RULE_SHA='180207ad36bc111af98ea5054ed980d3ee9a9bd0a217c91489ccd8e008ff86df'
assert hashlib.sha256(Path('replay_versions.py').read_bytes()).hexdigest()==RULE_SHA,'R6 rule drift'
for _n,_h in PINS.items():
    with open(_n,'rb') as _p: assert hashlib.file_digest(_p,'sha256').hexdigest()==_h,_n
D=Dataset(Path('.'),Path('bundles'))
HOLDS,LEDGER=completeness.scan(D.receipts)
REG=registry.load()

# 회사, 기간, 보고서, 회계 시작, 종료, 기존 조회일, 이번에 더한 조회일
CASES=[
 ('00413046','2019.12','11011','2019-01-01','2019-12-31',['2020-03-30','2020-03-31','2020-04-10','2020-04-11','2020-06-30','2022-05-12','2022-05-13'],[]),
 ('00299002','2014.12','11011','2014-01-01','2014-12-31',['2015-03-31','2015-04-01','2015-05-15','2015-05-16'],[]),
 ('01183407','2019.12','11011','2019-01-01','2019-12-31',['2020-08-14','2020-08-15'],[]),
 ('00169215','2023.06','11012','2023-01-01','2023-06-30',['2023-08-14','2023-08-15','2023-09-30','2024-04-05'],[]),
 ('00165060','2023.12','11011','2023-01-01','2023-12-31',['2024-03-26'],['2024-03-14','2024-03-15','2024-03-25'])]

class Case:
    def __init__(s,corp,period,code,start,end,old,new):
        s.corp,s.period,s.code,s.start,s.end=corp,period,code,start,end
        s.family=(corp,code,period); s.dates=sorted(old+new); s.added=set(new)
        s.chain=archived_chain(D,corp,period,code); s.evidence={}; s.staged={}; s.facts={}; s.incomplete={}
        first=[r['rcept_no'] for r in s.chain if not r['tags']]
        s.original=first[0] if len(first)==1 else None
        for row in s.chain: s._load(row)
    def _load(s,row):
        n=row['rcept_no']; e=D.load_receipt(s.corp,s.code,s.period,s.start,s.end,row); s.evidence[n]=e
        if e['status']!='FACTS_REPLAYED_RESEARCH': s.incomplete[n]=e['status']; return
        want=[f for f in e['observations'] if supports(f['concept_qname'])]
        if len(want)!=4 or len({(f['fact'],f['scope']) for f in want})!=4: s.incomplete[n]='CONTROLLED_ITEMS_INCOMPLETE'; return
        with ZipFile(io.BytesIO(D.member(e['source_zip_path']))) as z: xml=z.read(e['instance_name'])
        for f in want:
            proof=verify_monetary_fact(xml,FactPin(e['instance_sha256'],f['entity_id'],f['period_start'],f['period_end'],f['scope'],f['concept_qname'],f['context_id'],f['unit_id'],f['decimals'],f['value_won']))
            y=envelope(e,f,s.original,proof); k=(y['scope'],y['item_std'])
            s.staged[(n,k)]=y; s.facts.setdefault(n,{})[k]=y['value']
    def filings(s,cut):
        """조회일에 보이는 목록만 다시 검증해 쓴다. 뒤 날짜의 공시는 읽지 않는다."""
        out=[]
        for row in archived_chain(D,s.corp,s.period,s.code,day(cut)):
            e=s.evidence[row['rcept_no']]; got=e.get('archived_fetch_utc')
            out.append(canonical.filing(row,s.family,e.get('sha256'),datetime.fromisoformat(got) if got else None))
        return out
    def decide(s,cut,mode=PUBLIC,extra=()):
        """extra 는 반례 시험에서만 쓰는 가상 규칙."""
        fs=s.filings(cut); seen={f.n for f in fs}; facts={n:v for n,v in s.facts.items() if n in seen}
        rr,rejected=registry.rules_for({'effects':[e for e in REG['effects'] if e['child']['receipt'] in seen]},s.family,fs,facts)
        res=canonical.decide(fs,canonical.original_rules(fs,facts)+rr+list(extra),HOLDS,family=s.family,t=midnight(day(cut)),mode=mode)
        res['registry_rejected']=rejected
        return res

def table_row(case,cut):
    """R3·R4 결정표 한 줄. 상태도 접수번호도 정본 판정에서만 온다."""
    res=case.decide(cut)
    if res['status']!=VALUE: return [case.corp,case.end,cut,res['status'],None,False],res
    own=case.facts.get(res['head'],{})
    # R3 표는 유효판 자신의 XBRL 을 보여준다. 정본의 항목별 값과 하나라도 다르면 열지 않는다.
    if own!={k:v for k,(v,_) in res['cells'].items()}: return [case.corp,case.end,cut,'HEAD_XBRL_DISAGREES_WITH_CANONICAL',None,False],res
    return [case.corp,case.end,cut,'VERIFIED_XBRL_FACTS',res['head'],False],res

class RuleConflict(AssertionError): pass
def require_agreement(con):
    """한 DB 안의 두 결정표가 상태와 접수번호 모두 같아야 한다. 접수번호만 비교하지 않는다."""
    bad=con.execute("""SELECT coalesce(a.corp_key,b.corp),coalesce(a.period_end,b.period),coalesce(a.cutoff,b.cut),a.status,a.receipt,b.status,b.head
     FROM xbrl_pit_decision a FULL JOIN r6_decision b ON a.corp_key=b.corp AND a.period_end=b.period AND a.cutoff=b.cut
     WHERE (CASE WHEN a.status='VERIFIED_XBRL_FACTS' THEN 'RESEARCH_VALUE' ELSE a.status END) IS DISTINCT FROM b.status
        OR a.receipt IS DISTINCT FROM b.head ORDER BY ALL""").fetchall()
    if bad: raise RuleConflict(bad)
    return con.execute('SELECT count(*) FROM r6_decision').fetchone()[0]
