"""R6 실제 M0 조회. 판정은 canonical.decide, 정정 효과 근거는 EFFECT_REGISTRY.json 에서만 온다."""
from datetime import date,timedelta
from hashlib import sha256
import json,sys
from pathlib import Path
from g5c import run_native_r4 as n
from g5c.currency_contract import insert_facts
from official_evidence import status
from m0_bridge_r6 import install
import pipeline
from pipeline import SYSTEM,VALUE,day,require_agreement
con=n.con; r3=n.r3; KEYS=pipeline.KEYS
official=status(sys.argv[1] if len(sys.argv)>1 else 'intake',pipeline.REG)
install(con)
def register(k):
    out={}; con.execute('INSERT INTO r6_enrolled VALUES (?,?)',[k.corp,k.end])
    for t in k.dates:
        res=k.decide(t); system=k.decide(t,SYSTEM)
        ok=res['status']==VALUE; h=res['head']
        con.execute('INSERT INTO r6_decision VALUES (?,?,?,?,?,?,?,false)',[k.corp,k.end,t,h,day(h[:8]).isoformat() if ok else None,res['status'],len(KEYS) if ok else 0])
        for key,(v,r) in res['cells'].items():
            z=k.staged[(r,key)]; assert v==z['value'],(v,r,key)
            con.execute('INSERT INTO r6_cells VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',[k.corp,k.end,t,*key,z['value_kind'],z['currency'],z['unit'],v,z['source'],r,z['available_at'],z['source_ref']])
        res['cells']=[dict(scope=q[0],item=q[1],won=v,source_receipt=r) for q,(v,r) in sorted(res['cells'].items())]
        sql=n.views(k.corp,k.end,t)
        if ok:
            strict=k.corp=='00413046'
            assert len(sql['value_asof'])==4,(k.corp,t,sql)
            assert len(sql['strict_value_asof'])==(4 if strict else 0) and len(sql['research_eligible_value_asof'])==(2 if strict else 0),(k.corp,t,sql)
        else: assert sql['value_asof']==sql['strict_value_asof']==sql['research_eligible_value_asof']==[],(k.corp,t,sql)
        out[t]=dict(public=res,system_status=system['status'],native_m0=sql,added_in_this_run=t in k.added)
        out[t]['class']='REAL'
    return out
real={c:register(k) for c,k in r3.cases.items()}
agreed=require_agreement(con)
# 에너토크·하이록 보류가 사실 미적재가 아니라 해당 규칙에서 나왔는지 확인한다.
def reasons(c,t): return {b['receipt']:b['reasons'] for b in real[c][t]['public']['blocking']}
assert all('SAME_DAY_ORDER_UNPROVEN' in reasons('00169215',t)[r] for t in ('2023-08-15','2023-09-30','2024-04-05') for r in ('20230814002191','20230814002449'))
assert reasons('00165060','2024-03-26')=={'20240325000794':['SOURCE_UNAVAILABLE','ATTACHMENT_EFFECT_UNPROVEN']}
assert real['00165060']['2024-03-25']['public']['head']=='20240314000793'
assert not any(z['public']['status']=='ORIGINAL_SCOPE_UNVERIFIED' for g in real.values() for z in g.values())
def val(t,item='dart_OperatingIncomeLoss',scope='CFS'):
    return next(x for x in real['00413046'][t]['native_m0']['value_asof'] if x[:2]==(scope,item))
assert val('2020-06-30')[2:]==(378058980939,['20200330003829'])
assert real['00413046']['2020-06-30']['public']['head']=='20200410002837'
assert val('2022-05-12')[2:]==(378058980939,['20200330003829'])
assert val('2022-05-13')[2:]==(381532472575,['20220512000850'])
assert val('2022-05-13','ifrs-full_Revenue')[3]==['20200330003829']
assert not any(z['system_status']=='RESEARCH_VALUE' for group in real.values() for z in group.values())
assert n.views('00413046','2019-12-31','2022-05-14')['value_asof']==[]
# R3 only shadowed revenue/OP. R6 must close any metric for a registered family.
blocked=[]
for corp,period,t in [('00165060','2023-12-31','2024-03-26'),('00169215','2023-06-30','2023-08-15')]:
    con.execute('BEGIN')
    try:
        prev_day=(day(t)-timedelta(days=1)).isoformat()
        old=dict(source='api_latest',corp_key=corp,corp_code=corp,period_end=period,scope='CFS',item_std='ifrs-full_Assets',value_kind='cur_balance',currency='KRW',unit='KRW_base_unit',currency_basis='fshist.cur',pit_eligible=True,available_at=prev_day,published_at=prev_day,rcept_no=prev_day.replace('-','')+'999999',value=123,grade='A2')
        insert_facts(con,r3.cols,[[old.get(k) for k in r3.cols]])
        query='SELECT value,status FROM r3_legacy_asof(?) WHERE corp_key=? AND period_end=? AND item_std=?'
        params=[t,corp,period,'ifrs-full_Assets']
        base=con.execute(query,params).fetchall()
        assert len(base)==1 and base[0][0] in (None,123) and not n.views(corp,period,t)['value_asof'],(corp,base)
        # Counterfactual fixture: upstream filing metadata is absent. Never do this on the real database.
        con.execute('DELETE FROM filing WHERE corp_code=? AND period_end=?',[corp,period])
        con.execute('INSERT INTO filing VALUES (?,?,?,?,?,?,?)',[corp,period,prev_day,old['rcept_no'],True,True,None])
        sparse=con.execute(query,params).fetchall()
        assert sparse==[(123,'OK')] and not n.views(corp,period,t)['value_asof'],(corp,sparse)
        blocked.append({'corp':corp,'period_end':period,'cutoff':t,'legacy_with_recorded_filing_metadata':base,
                        'legacy_if_only_test_snapshot_is_filed':sparse,'r6_rows':0})
    finally:con.execute('ROLLBACK')

mut=[]
for label,q in [
 ('wrong_amt',"UPDATE fact_version SET value=value+1 WHERE rcept_no='20220512000850' AND scope='CFS' AND item_std='dart_OperatingIncomeLoss'"),
 ('no_proof',"DELETE FROM r6_cells WHERE corp='00413046' AND cut='2022-05-13' AND scope='CFS' AND item='dart_OperatingIncomeLoss'"),
 ('duplicate_match',"INSERT INTO fact_version SELECT * FROM fact_version WHERE rcept_no='20220512000850' AND scope='CFS' AND item_std='dart_OperatingIncomeLoss'"),
 ('wrong_ancestor',"UPDATE fact_version SET source_ref='DIFFERENT_SOURCE' WHERE rcept_no='20200330003829' AND scope='CFS' AND item_std='ifrs-full_Revenue'"),
 ('unqualified_effect',"UPDATE r6_decision SET status='HOLD' WHERE corp='00413046' AND cut='2022-05-13'"),
 ('unbound_effective_receipt',"UPDATE r6_decision SET head='20220512099999' WHERE corp='00413046' AND cut='2022-05-13'"),
 ('missing_enrollment',"DELETE FROM r6_enrolled WHERE corp='00413046' AND period='2019-12-31'"),
 ('missing_resolver',"DELETE FROM r6_decision WHERE corp='00413046' AND cut='2022-05-13'")]:
    con.execute('BEGIN')
    try:
        con.execute(q)
        sr=n.views('00413046','2019-12-31','2022-05-13')
        assert all(not sr[k] for k in ('value_asof','strict_value_asof','research_eligible_value_asof')),sr
        mut.append(label)
    finally: con.execute('ROLLBACK')
con.execute('BEGIN')
try:
    con.execute("UPDATE r6_decision SET cut='2022-05-13T12:00:00' WHERE corp='00413046' AND cut='2022-05-13'")
    con.execute("UPDATE r6_cells SET cut='2022-05-13T12:00:00' WHERE corp='00413046' AND cut='2022-05-13'")
    assert con.execute("SELECT count(*) FROM value_asof('2022-05-13T12:00:00')").fetchone()[0]==0
    mut.append('malformed_materialized_cutoff')
finally: con.execute('ROLLBACK')
assert len(n.views('00413046','2019-12-31','2022-05-13')['value_asof'])==4
j=dict(approval=False,qualified_gate_5c_close=False,production_changes=False,ruleset_sha256=sha256(Path('VERSION_RULE_R6.json').read_bytes()).hexdigest(),version_rule_code_sha256=pipeline.RULE_SHA,primary=official,registry_sha256=sha256(Path('EFFECT_REGISTRY.json').read_bytes()).hexdigest(),decision_tables_agree=agreed,real=real,mutations=mut,
  legacy_fallback_controls=blocked,real_native_query_boundaries=sum(map(len,real.values())),
  real_formal_fin_rows=0)
Path('r6_result.json').write_text(json.dumps(j,indent=2,ensure_ascii=False)+'\n')
print('R6 native paths:',j['real_native_query_boundaries'],'queries; finance approval 0;',len(mut)+len(blocked),'negative SQL controls.')
