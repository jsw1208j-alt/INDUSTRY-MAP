"""동결 5-B 실자료 시험. 네트워크 없이 보존 묶음만 읽는다."""
import unittest
from dataclasses import replace
from datetime import date
import pipeline as p
from canonical import KEYS,VALUE,midnight
from g5c.boundaries import archived_chain,gate
from g5c.currency_contract import contract
from g5c.replay import select_version
from m0_bridge_r6 import install
from replay_versions import Rule
C={c[0]:p.Case(*c) for c in p.CASES}
def fl(k,t): return {f.n:f for f in k.filings(t)}
def rule(f,parent,action='UNAFFECTED'): return Rule(f.n,f.digest,f.family,((parent.n,parent.digest),),action,(),tuple(KEYS),f.day,f.capture)
class Real(unittest.TestCase):
    def test_hl_conflict_is_one_answer_now(self):
        k=C['00299002']; t='2015-05-16'; rows=archived_chain(p.D,k.corp,k.period,k.code,date(2015,5,16))
        self.assertEqual(select_version(rows,date(2015,5,16))[0],'SELECTED')          # 옛 R3/R4 상태
        row,res=p.table_row(k,t); self.assertEqual((row[3],row[4]),('ORDER_EFFECT_OR_SOURCE_UNVERIFIED',None))
        self.assertEqual(k.facts['20150331000065'],k.facts['20150515002299'])           # 값이 같아도 효과 근거가 없으면 보류
    def test_table_disagreement_stops_the_run(self):
        con,_=contract(); install(con); k=C['00299002']; t='2015-05-16'
        con.execute("INSERT INTO r6_decision VALUES (?,?,?,NULL,NULL,'ORDER_EFFECT_OR_SOURCE_UNVERIFIED',0,false)",[k.corp,k.end,t])
        con.execute("INSERT INTO xbrl_pit_decision VALUES (?,?,?,'VERIFIED_XBRL_FACTS','20150515002299',false)",[k.corp,k.end,t])
        with self.assertRaises(p.RuleConflict): p.require_agreement(con)
        con.execute("UPDATE xbrl_pit_decision SET receipt=NULL")                         # 접수번호만 맞추면 통과하던 틈
        with self.assertRaises(p.RuleConflict): p.require_agreement(con)
        con.execute("UPDATE xbrl_pit_decision SET status='ORDER_EFFECT_OR_SOURCE_UNVERIFIED'"); self.assertEqual(p.require_agreement(con),1)
    def test_celltrion(self):
        k=C['00413046']; op=('CFS','dart_OperatingIncomeLoss')
        for t,head,v,src in (('2020-04-11','20200410002837',378058980939,'20200330003829'),('2022-05-12','20200410002837',378058980939,'20200330003829'),('2022-05-13','20220512000850',381532472575,'20220512000850')):
            r=k.decide(t); self.assertEqual((r['head'],r['cells'][op]),(head,[v,src]))
    def test_celltrion_without_registry_holds(self):
        old=p.REG['effects']; p.REG['effects']=[]
        try: self.assertNotEqual(C['00413046'].decide('2020-04-11')['status'],VALUE)
        finally: p.REG['effects']=old
    def test_enertork_same_day_rule_runs_on_real_facts(self):
        k=C['00169215']; self.assertEqual([len(k.facts[n]) for n in sorted(k.facts)],[4]*4); t='2024-04-05'; f=fl(k,t)
        o,a,b,c=(f[n] for n in sorted(f)); self.assertEqual(o.n,k.original)
        self.assertTrue(all(y['fiscal_q']==2 for y in k.staged.values()))
        r=k.decide(t); self.assertEqual((r['status'],r['cells']),('ORDER_EFFECT_OR_SOURCE_UNVERIFIED',{}))
        self.assertEqual({x['receipt'] for x in r['blocking'] if 'SAME_DAY_ORDER_UNPROVEN' in x['reasons']},{a.n,b.n})
        # 아래는 가상 근거를 넣은 반례다. 결과로 쓰지 않는다. 엔진의 같은 날 처리가 실제 값 위에서 도는지만 본다.
        self.assertEqual(k.decide(t,extra=[rule(a,o),rule(b,o)])['status'],'FORKED_LINEAGE')
        self.assertEqual(k.decide(t,extra=[rule(a,o),rule(b,a)])['status'],'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
        for one,two in ((a,b),(b,a)):   # 번호 순서와 반대여도 근거가 가리키는 순서를 따른다
            z=k.decide('2023-08-15',extra=[rule(one,o),rule(two,one)]); self.assertEqual((z['status'],z['head']),(VALUE,two.n))
        self.assertEqual(k.decide(t,extra=[rule(a,o),replace(rule(b,a),before=((a.n,'0'*64),))])['status'],'PREDECESSOR_BINDING_FAILED')
    def test_hylok_attachment_rule_runs_on_real_facts(self):
        k=C['00165060']; r=k.decide('2024-03-25'); self.assertEqual((r['status'],r['cells'][('CFS','ifrs-full_Revenue')]),(VALUE,[188839137919,'20240314000793']))
        r=k.decide('2024-03-26'); self.assertEqual(r['blocking'],[dict(receipt='20240325000794',role='ATTACHMENT',reasons=['SOURCE_UNAVAILABLE','ATTACHMENT_EFFECT_UNPROVEN'])])
        self.assertEqual([(x['status'],x['dart']) for x in k.evidence['20240325000794']['collection']],[('NO_DATA','014')]*2)
        f=fl(k,'2024-03-26'); x=f['20240325000794']; o=f['20240314000793']
        self.assertEqual(k.decide('2024-03-26',extra=[rule(x,o)])['status'],'EVIDENCE_BINDING_FAILED')
        from canonical import decide,original_rules
        y=replace(x,digest='1'*64)      # 원본이 있었다고 가정해도 첨부정정은 규칙으로 열 수 없다
        self.assertEqual(decide([o,y],original_rules([o],k.facts)+[rule(y,o)],{},family=k.family,t=midnight(date(2024,3,26)))['status'],'ACTION_ROLE_MISMATCH')
    def test_system_mode_never_backfills(self):
        self.assertFalse(any(k.decide(t,p.SYSTEM)['status']==VALUE for k in C.values() for t in k.dates))
    def test_frozen_index_completeness(self):
        by={}
        for k,hs in p.HOLDS.items():
            for h in hs: by.setdefault(h['reason'],set()).add(k[0]+'|'+k[2])
        self.assertEqual(len(by['REMARK_CORRECTION_NOT_IN_LIST']),10); self.assertEqual(len(by['AMENDMENT_PARENT_REMARK_MISSING']),7)
        self.assertLessEqual({'00164308|2021.01','00976615|2021.01'},by['PERIOD_LABEL_INCONSISTENT']); self.assertEqual(by['PERIOD_LABEL_SPLIT_COUNTERPART'],{'00164308|2021.12','00976615|2021.12'})
        self.assertEqual({l['row']['rcept_no'] for l in p.LEDGER},{'20220908000421','20200619000534','20200320001240'})
if __name__=='__main__': unittest.main(verbosity=2)
