from __future__ import annotations
from collections import defaultdict
import ast,hashlib,io,json
from pathlib import Path
from zipfile import ZipFile
from . import run_stage3 as r3
from .issuer_evidence import identity,native
SHA={'build_store.py':'f45123318f139d07e647c513bbdd5609d9212c56daf37025072869bb749ecae5',
 'filing_evidence.py':'97dcd9a362b7ab82abfc0be12bd366fb9df6ea2f30220b02a2b79df29ed03a8c',
 'pit_flags.py':'ed82a23613dce34865611349ad664106b2130672b00622499f08b00905b5b065',
 'quarantine_guards.py':'20291845c81f9c9636fab49879555cc695b825341745d8266bf57a5583303966',
 'unit_scan.py':'ae1e43e236debd07277d7c3b82c9c648a78aaf42c7ba4c77e433f2846093b078'}
for n,h in SHA.items():assert hashlib.sha256(Path('upstream',n).read_bytes()).hexdigest()==h,(n,'upstream drift')
from .qc_actual import balance_rows,native_qc
issuer=identity(); con=r3.con
# R3 installed the same consumer shape with synthetic controls. Replace the controls with real evidence.
for n in ('research_eligible_value_asof','strict_value_asof','entity_class_asof'):
 con.execute('DROP MACRO TABLE '+n)
con.execute('DROP TABLE pit_flag_history')
con.execute('DROP TABLE control_entity_class')
# Remove compatibility fixtures; issue joins use the legal identifier, not an arbitrary ticker string.
con.execute("DELETE FROM fact_version WHERE source='api_latest'")
con.execute("DELETE FROM filing")
filings={}
for e in r3.staged.values():
 c=e['corp_code']; d=e['published_at']; k=e['rcept_no']; service=issuer[c]
 evidence=r3.D.member(json.loads(e['source_ref'])['source_list_path'])
 public=[v for v in json.loads(evidence)['list'] if v['rcept_no']==k]
 assert len(public)==1 and public[0]['corp_code']==c and public[0]['rcept_dt']==d.replace('-','')
 s=service['ticker'] if service['ticker'] is not None and d>service['public_date'] and public[0]['stock_code']==service['ticker'] else None
 # For the audited mapping only, the historical primary witness corroborates the frozen archived list's code.
 filings[(c,k)]=[c,e['period_end'],d,k,True,True,s]
con.execute('ALTER TABLE filing ADD COLUMN stock_code VARCHAR')
con.executemany('INSERT INTO filing VALUES (?,?,?,?,?,?,?)',list(filings.values()))
con.execute("CREATE TABLE entity(stock_code VARCHAR,corp_code_561 VARCHAR,holding_known_from VARCHAR,holding_from_period VARCHAR,holding_evidence_rcept_no VARCHAR,holding_evidence_sha256 VARCHAR)")
con.execute("CREATE TABLE legal_observation(corp_code VARCHAR,receipt VARCHAR,public_date VARCHAR,effective_date VARCHAR,legal_class VARCHAR,source_sha256 VARCHAR)")
tree=ast.parse(Path('upstream/filing_evidence.py').read_bytes())
p,=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='LEGAL_OBSERVATIONS' for x in n.targets)]
obs=ast.literal_eval(p.value);con.executemany('INSERT INTO legal_observation VALUES (?,?,?,?,?,?)',obs)
# Evidence for HL is contextual; no unsupported stock/receipt/holding backfill enters M0 here.
con.execute("""CREATE TABLE pit_flag_history(corp_key VARCHAR,period_end VARCHAR,scope VARCHAR,currency VARCHAR,rule VARCHAR,flagged_from VARCHAR,flagged_until VARCHAR,detail VARCHAR)""")
native(con)
balance={}; written={}; out={}
for row in r3.staged.values():
 k=row['rcept_no']
 if k in balance:continue
 ref=json.loads(row['source_ref'])
 with ZipFile(io.BytesIO(r3.D.member(ref['source_zip_path']))) as z:b=z.read(ref['instance_name'])
 assert hashlib.sha256(b).hexdigest()==ref['instance_sha256']
 balance[k]=balance_rows(b,ref|{'entity_id':row['corp_code'],'period_end':row['period_end'],'receipt':k})
assert len(balance)==11 and sum(map(len,balance.values()))==66
def active(cutoff):
 sql=r3.con.execute("""SELECT corp_key,period_end,scope,item_std,value_kind,currency,unit,value,rcepts,latest_filed
 FROM value_asof(?) WHERE status='OK'""",[cutoff]).fetchall()
 out=[]
 for c,p,s,i,k,cc,u,v,rr,a in sql:
  assert len(rr)==1
  out.append(dict(corp_key=c,period_end=p,scope=s,item_std=i,value_kind=k,currency=cc,unit=u,value=v,rcept_no=rr[0],available_at=a,pit_eligible=True))
  assert rr[0] in balance
 for r in {q['rcept_no'] for q in out}:out.extend(balance[r])
 return out
KEY=('corp_key','period_end','scope','currency','rule','flagged_from','flagged_until','detail')
def copy_flags(x):
 con.execute('DELETE FROM pit_flag_history')
 if x:con.executemany("INSERT INTO pit_flag_history VALUES (?,?,?,?,?,?,?,?)",[[q[k] for k in KEY] for q in x])
def views(c,p,t):
 s={}
 for m in ('value_asof','strict_value_asof','research_eligible_value_asof'):
  s[m]=con.execute(f'SELECT scope,item_std,value,rcepts FROM {m}(?) WHERE corp_key=? AND period_end=? ORDER BY scope,item_std',[t,c,p]).fetchall()
 s['entity']=con.execute('SELECT stock_code,entity_class,revenue_comparability_status FROM entity_class_asof(?) WHERE corp_code=?',[t,c]).fetchall()
 return s
cache={}
for c,p,t,stat,k,_ in r3.decisions:
 if t not in cache:
  inputs=active(t);cache[t]=native_qc(inputs)
  assert not cache[t],(t,cache[t])
 copy_flags(cache[t])
 v=views(c,p,t); out[c+'|'+t]={'fact_version_replay_status':stat,'native_views':v,'qc_flags':cache[t],
 'qc_coverage':'BALANCE_AND_MAGNITUDE_ON_SELECTED_RECEIPTS; ADJACENT_PERIOD_UNIT_SCOPE_INSUFFICIENT',
 'identity_method':'HISTORICAL_KRX_CORROBORATION' if c=='00413046' else 'NO_ADMITTED_SECURITY_LINK'}
 if c=='00413046' and stat=='VERIFIED_XBRL_FACTS':
  assert len(v['value_asof'])==len(v['strict_value_asof'])==4
  assert len(v['research_eligible_value_asof'])==2 and all(q[1]=='dart_OperatingIncomeLoss' for q in v['research_eligible_value_asof'])
  assert v['entity']==[('068270','UNCONFIRMED','UNCONFIRMED')]
 else:
  assert v['strict_value_asof']==v['research_eligible_value_asof']==[],(c,t,v)
 controls=[]
t='2022-05-13'; c='00413046'; p='2019-12-31'
flag=native_qc(active(t),mutate=True)
assert len(flag)==1 and flag[0]['rule']=='ACCOUNTING_MISMATCH' and flag[0]['scope']=='CFS'
copy_flags(flag); v=views(c,p,t)
assert len(v['strict_value_asof'])==2 and all(r[0]=='OFS' for r in v['strict_value_asof'])
controls.append({'label':'forced_balance_delta_100B','status':'CFS_ONLY_BLOCKED_BY_NATIVE_QC','native_flag':flag[0]})
copy_flags(cache[t]);assert len(views(c,p,t)['strict_value_asof'])==4
# Reused ticker and contradictory observations are controls, never facts about a real second issuer.
con.execute('BEGIN')
try:
 con.execute("INSERT INTO filing VALUES ('00099998','2019-12-31','2024-04-01','20240401000055',true,true,'068270')")
 assert len(views(c,p,t)['strict_value_asof'])==4
 assert con.execute("SELECT count(*) FROM filing_entities_asof('2024-04-02') WHERE stock_code='068270'").fetchone()[0]==0
 controls.append({'label':'ticker_reuse_future_and_later_collision','status':'PAST_UNCHANGED_LATER_BOTH_BLOCKED'})
finally:con.execute('ROLLBACK')
assert len(views(c,p,t)['strict_value_asof'])==4
assert con.execute("SELECT count(*) FROM entity").fetchone()[0]==0
print(f'native identity/strict/M1: {len(out)} cutoffs; balance facts {sum(map(len,balance.values()))}, identities {2*len(balance)}; real QC flags 0; synthetic controls PASS',flush=True)
j={'approval':False,'official_M0_consumption_authorized':False,'M1_fin_contract_admission':False,'source_sha256':SHA,
'identity_evidence':issuer,'balance_fact_count':sum(map(len,balance.values())),'balance_checks':2*len(balance),'real_timed_cases':len(out),'native_outputs':out,'qc_balances':balance,'control':controls,
'remaining':['DB024 universe-wide identity/reuse coverage','legal/general class and historical holding evidence on production path','adjacent periods/full scope for native unit/scope flags','FIN-001/F02 and operation approval']}
Path('r4_native_result.json').write_text(json.dumps(j,ensure_ascii=False,indent=2)+'\n')
