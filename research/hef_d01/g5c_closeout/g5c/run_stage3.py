"""R3 소비 계약 재실행. 판본 상태와 접수번호는 정본 판정(canonical.decide)에서만 온다."""
from __future__ import annotations
import json
from pathlib import Path
import duckdb
import pipeline
from pipeline import D,CASES,Case,table_row
from .bridge import setup
from .currency_contract import contract,insert_facts,insert_attestation
from .downstream_controls import downstream

con,cols=contract(); ref_con,_,ref_cols=setup()
assert list(cols)==list(ref_cols)
staged={}; evidence={}; decisions=[]; cases={}; canonical_out={}
for spec in CASES:
 k=Case(*spec); cases[k.corp]=k
 con.execute('INSERT INTO xbrl_enrolled VALUES (?,?)',[k.corp,k.end])
 for (n,(scope,item)),y in k.staged.items():
  key=(k.corp,k.end,scope,item,n);staged[key]=y
  evidence[key]=json.loads(y['source_ref'])|{'period_end':y['period_end'],'value_won':y['value'],'scope':y['scope'],'receipt':n,'original_receipt':y['original_rcept_no']}
 for cutoff in k.dates:
  row,res=table_row(k,cutoff);decisions.append(row)
  canonical_out[k.corp+'|'+cutoff]={'engine_status':res['engine_status'],'blocking':res['blocking'],'added_in_this_run':cutoff in k.added}
 print('archive & scoped facts',k.corp,'receipts with facts',len(k.facts),'without',k.incomplete,flush=True)
con.executemany('INSERT INTO xbrl_pit_decision VALUES (?,?,?,?,?,?)',decisions)
insert_facts(con,cols,([x.get(c) for c in cols] for x in staged.values()))
for x in staged.values():insert_attestation(con,x)
assert len(staged)==44 and len(decisions)==21
assert con.execute('SELECT count(*) FROM r3_invalid_eligibility').fetchone()[0]==0

def legacy(corp='00099991',per='2019-12-31',val=99,*,scope=None):
 return dict(source='api_latest',corp_key=corp,corp_code=corp,period_end=per,scope=scope or 'CFS',item_std='dart_OperatingIncomeLoss',value_kind='cur_cum',currency='KRW',unit='KRW_base_unit',currency_basis='fshist.cur',pit_eligible=True,available_at='2015-01-01',published_at='2015-01-01',rcept_no='20150101000099',value=val,grade='A2')
sentinels=[legacy(),legacy('01183407','2019-12-31',12345678),legacy('00169215','2023-06-30',22345678),legacy('00165060','2023-12-31',32345678),legacy('00165060','2023-12-31',123)|{'item_std':'ifrs-full_Assets','value_kind':'cur_balance'}]
insert_facts(con,cols,([r.get(c) for c in cols] for r in sentinels))
insert_facts(ref_con,ref_cols,([r.get(c) for c in ref_cols] for r in sentinels))
filings=sorted({(r['corp_key'],r['period_end'],r['published_at'],r['rcept_no'],True,True) for r in sentinels})
for db in (con,ref_con): db.executemany('INSERT INTO filing VALUES (?,?,?,?,?,?)',filings)
checks={}
for corp,period,t,stat,receipt,_ in decisions:
 v=con.execute("SELECT scope,item_std,value,rcepts,latest_filed FROM value_asof(?) WHERE corp_key=? AND period_end=? AND item_std IN ('ifrs-full_Revenue','dart_OperatingIncomeLoss') ORDER BY scope,item_std",[t,corp,period]).fetchall()
 g=con.execute('SELECT status,receipt,approval FROM r3_decision(?,?,?)',[corp,period,t]).fetchone()
 assert g==(stat,receipt,False),(corp,t,g)
 if stat=='VERIFIED_XBRL_FACTS':assert len(v)==4 and all(r[3]==[receipt] for r in v),(corp,t,v)
 else: assert v==[],(corp,t,v)
 old=ref_con.execute("SELECT * FROM value_asof(?) WHERE corp_key='00099991'",[t]).fetchall()
 new=con.execute("SELECT * FROM value_asof(?) WHERE corp_key='00099991'",[t]).fetchall()
 assert old==new and len(old)==1 and old[0][8:10]==(99,'OK')
 checks[f'{corp}|{t}']={'status':stat,'receipt':receipt,'rows':v}|canonical_out[f'{corp}|{t}']
assert con.execute("SELECT count(*) FROM value_asof('2022-05-14') WHERE corp_key='00413046'").fetchone()[0]==0
assert con.execute("SELECT status FROM r3_decision('00413046','2019-12-31','2022-05-14')").fetchone()[0]=='PIT_GATE_UNVERIFIED'
assert con.execute("SELECT value FROM value_asof('2024-03-26') WHERE corp_key='00165060' AND item_std='ifrs-full_Assets'").fetchall()==[(123,)]
def op(k):return next(z[2] for z in checks[k]['rows'] if z[:2]==('CFS','dart_OperatingIncomeLoss'))
assert op('00413046|2022-05-12')==378058980939
assert op('00413046|2022-05-13')==381532472575
assert checks['00413046|2020-06-30']['receipt']=='20200410002837'
assert checks['00299002|2015-05-16']['status']=='ORDER_EFFECT_OR_SOURCE_UNVERIFIED'
guard=[]
pred="corp_key='00413046' AND rcept_no='20220512000850' AND scope='CFS' AND item_std='dart_OperatingIncomeLoss'"
def check_hold(label,sql):
 con.execute('BEGIN')
 try:
  for q in ([sql] if isinstance(sql,str) else sql):con.execute(q)
  cells=con.execute("SELECT count(*) FROM value_asof('2022-05-13') WHERE corp_key='00413046'").fetchone()[0]
  dec=con.execute("SELECT status FROM r3_decision('00413046','2019-12-31','2022-05-13')").fetchone()[0]
  assert cells==0 and dec=='FACT_EVIDENCE_MISMATCH',(label,cells,dec)
  guard.append([label,dec,0])
 finally:con.execute('ROLLBACK')
for label,change in (
 ('currency_USD',"currency='USD'"),('basis_spoof',"currency_basis='fshist.cur'"),('unit_scale',"unit='KRW_thousands'"),('value_substitution','value=value+1'),
 ('receipt_change',"rcept_no='20220512099999'"),('publication_backdated',"published_at='2020-04-01',available_at='2020-04-01'"),
 ('original_receipt_change',"original_rcept_no='20200330000001'"),('stock_code_injection',"stock_code='068270'"),
 ('source_ref_replaced',"source_ref='{}'"),('scope_swap',"scope='OFS'"),('basis_null',"currency_basis=NULL"),('missing_receipt_fact',"pit_eligible=false")):
 check_hold(label,"UPDATE fact_version SET "+change+" WHERE "+pred)
check_hold('missing_sql_attestation',"DELETE FROM xbrl_verification WHERE "+pred)
check_hold('duplicate_financial_row',"INSERT INTO fact_version SELECT * FROM fact_version WHERE "+pred)
check_hold('mixed_publication_with_matching_attestation',[
  "UPDATE fact_version SET published_at='2022-05-15',available_at='2022-05-15' WHERE "+pred,
  "UPDATE xbrl_verification SET published_at='2022-05-15',available_at='2022-05-15' WHERE "+pred])

# Gate approval cannot be turned on or omitted. Exact selected receipt still must be mature at cutoff.
for bad in ('TRUE','NULL'):
 try:con.execute("UPDATE xbrl_pit_decision SET approval="+bad)
 except duckdb.ConstraintException:guard.append(['approval_'+bad,'SQL_REJECTED',0])
 else:raise AssertionError('approval unexpectedly accepted')
con.execute('BEGIN')
con.execute("UPDATE xbrl_pit_decision SET receipt='20220512000850' WHERE corp_key='00413046' AND cutoff='2020-06-30'")
assert con.execute("SELECT count(*) FROM value_asof('2020-06-30') WHERE corp_key='00413046'").fetchone()[0]==0
con.execute('ROLLBACK');guard.append(['future_receipt_override','NOT_PUBLIC_AT_CUTOFF',0])
assert con.execute('SELECT count(*) FROM r3_invalid_eligibility').fetchone()[0]==0
for invalid in ('garbage','2022-05-12T23:59:59','2022-02-30'):
 assert con.execute('SELECT count(*) FROM value_asof(?)',[invalid]).fetchone()[0]==0
 assert con.execute("SELECT status FROM r3_decision('00413046','2019-12-31',?)",[invalid]).fetchone()[0]=='INVALID_KST_DATE_CUTOFF'
 guard.append([invalid,'INVALID_KST_DATE_CUTOFF',0])
assert len(guard)==21
chain=downstream(con)
assert len(chain)==8
result={'frozen_downstream_sql_controls':chain,'approval':False,'production_activated':False,'evidence_class':'BOUNDED_ARCHIVED_RESEARCH','version_rule':'replay_versions.replay@'+pipeline.RULE_SHA,'archived_facts_attested':len(staged),'native_sql_boundary_checks':len(decisions),'legacy_row_compatibility_checks':len(decisions),'negative_controls':guard,'unknown_cutoff':'PIT_GATE_UNVERIFIED','result':checks,'facts':list(evidence.values())}
Path('stage3_result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print('DuckDB',duckdb.__version__,f'XBRL facts {len(staged)}; SQL boundaries {len(decisions)}; negative SQL {len(guard)}; strict/M1 SQL {len(chain)}; approval=false',flush=True)
