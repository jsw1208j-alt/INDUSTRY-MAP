"""합성 자료 시험. 동결 입력 없이 돈다."""
import ast,copy,json,re,unittest
from dataclasses import replace
from datetime import date,timedelta
from hashlib import sha256
from pathlib import Path
import canonical,completeness,registry
from canonical import KEYS,VALUE,decide,filing,midnight,original_rules
from g5c.boundaries import gate
from g5c.exact_unit import EvidenceRejected,FactPin,verify_monetary_fact,POLICY,POLICY_SEGMENT
from g5c.replay import select_version
F=('99000001','11011','2023.12')
def row(n,tag='',rm='',period='2023.12',corp=F[0],code='11011',kind='사업보고서'):
    return dict(rcept_no=n,rcept_dt=n[:8],tags=tag,rm=rm,corp_code=corp,reprt_code=code,period=period,report_kind=kind,report_nm=(f'[{tag}]' if tag else '')+f'{kind} ({period})')
def h(x): return sha256(x.encode()).hexdigest()
V={k:i+1 for i,k in enumerate(sorted(KEYS))}
def ask(rows,t,holds=None,rules=()):
    fs=[filing(r,F,h(r['rcept_no'])) for r in rows]
    return decide(fs,original_rules(fs,{r['rcept_no']:V for r in rows})+list(rules),holds if holds is not None else completeness.scan(rows)[0],family=F,t=midnight(t))
O=row('20240320000009',rm='정'); A=row('20240401000001','기재정정')
class Rule(unittest.TestCase):
    def test_original_then_unregistered_amendment(self):
        self.assertEqual(ask([O,A],date(2024,4,1))['head'],O['rcept_no'])
        r=ask([O,A],date(2024,4,2)); self.assertEqual(r['status'],'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
        self.assertEqual(r['blocking'],[dict(receipt=A['rcept_no'],role='AMENDMENT',reasons=['AMENDMENT_EFFECT_UNREGISTERED'])])
        self.assertEqual(select_version([O,A],date(2024,4,2))[0],'SELECTED')  # 옛 규칙은 값을 냈다
    def test_same_day_reason_does_not_use_receipt_order(self):
        a=row('20240401000001','기재정정',rm='정');b=row('20240401000002','기재정정')
        for rows in ([O,a,b],[b,O,a]):
            r=ask(rows,date(2024,4,2)); self.assertEqual(r['cells'],{}); self.assertTrue(all('SAME_DAY_ORDER_UNPROVEN' in x['reasons'] for x in r['blocking']))
    def test_every_tag_is_answered(self):
        for tag,want in (('첨부정정','ATTACHMENT_EFFECT_UNPROVEN'),('첨부추가','ATTACHMENT_ADDITION_EFFECT_UNPROVEN'),('처음보는꼬리표','TAG_UNMAPPED'),('기재정정|첨부추가','TAG_UNMAPPED'),('철회','WITHDRAWAL_EFFECT_UNREGISTERED')):
            r=ask([O,row('20240401000001',tag)],date(2024,4,2),{}); self.assertNotEqual(r['status'],VALUE); self.assertIn(want,r['blocking'][0]['reasons'])
    def test_attachment_cannot_be_opened_by_a_rule(self):
        c=row('20240401000001','첨부추가'); from replay_versions import Rule as R
        x=R(c['rcept_no'],h(c['rcept_no']),F,((O['rcept_no'],h(O['rcept_no'])),),'UNAFFECTED',(),tuple(KEYS),date(2024,4,1))
        self.assertEqual(ask([O,c],date(2024,4,2),{},[x])['status'],'ACTION_ROLE_MISMATCH')
    def test_future_rows_do_not_change_past(self):
        base=ask([O],date(2024,3,25),{}); bad=dict(A,rcept_dt='20240402')  # 뒤 날짜의 형식 오류
        self.assertEqual(ask([O,A,bad],date(2024,3,25),{}),base)
        with self.assertRaises(ValueError): select_version([O,bad],date(2024,3,25))  # 옛 규칙은 뒤 오류로 과거 답이 사라졌다
class Completeness(unittest.TestCase):
    def test_remark_without_successor_holds(self):
        r=ask([O],date(2024,3,21)); self.assertEqual(r['status'],completeness.NO_SUCCESSOR); self.assertEqual(r['cells'],{})
        self.assertEqual(r['engine_status'],VALUE)  # 이 검사가 없으면 값이 나왔다
        self.assertEqual(ask([O],date(2024,3,20))['status'],'NO_VISIBLE_FILING')
    def test_successor_clears_and_addition_does_not(self):
        self.assertEqual(ask([O,A],date(2024,3,25))['status'],VALUE)
        self.assertEqual(ask([O,row('20240401000001','첨부추가')],date(2024,3,25))['status'],completeness.NO_SUCCESSOR)
    def test_same_day_chain(self):
        a=row('20240401000009','기재정정',rm='정');b=row('20240401000001','기재정정')
        self.assertEqual(completeness.unmatched_remarks([O,a,b]),[])
        self.assertEqual(len(completeness.unmatched_remarks([O,a,dict(b,rm='정')])),2)
    def test_unmarked_parent(self):
        o=dict(O,rm=''); self.assertEqual(ask([o,A],date(2024,4,1))['status'],VALUE); self.assertEqual(ask([o,A],date(2024,4,2))['status'],completeness.PARENT_UNMARKED)
    def test_label_split_and_missing_period(self):
        y=[row(f'{n+1}0320000001',period=f'{n}.12') for n in (2018,2019,2020)]
        x=row('20220321000001',period='2021.01',rm='정'); z=row('20220321000002','기재정정',period='2021.12'); q=dict(row('20220908000001','기재정정',period=''),reprt_code='',report_kind='')
        holds,ledger=completeness.scan(y+[x,z,q])
        self.assertEqual({k[2]:[i['reason'] for i in v] for k,v in holds.items()},{'2021.01':[completeness.NO_SUCCESSOR,completeness.LABEL],'2021.12':[completeness.SPLIT]})
        self.assertEqual([l['reason'] for l in ledger],['CORRECTION_WITHOUT_PERIOD'])
class Registry(unittest.TestCase):
    def setUp(s):
        s.j=registry.load(); s.fam=('00413046','11011','2019.12'); e=s.j['effects'][1]
        def f(q,tag): n=q['receipt']; return replace(filing(row(n,tag),s.fam,q['xbrl_zip_sha256']),family=s.fam)
        s.fs=[f(s.j['effects'][0]['parent'],''),f(s.j['effects'][0]['child'],'기재정정'),f(e['child'],'기재정정')]
        a={k:7 for k in KEYS}; b=dict(a)
        for c in e['changed']: a[(c['scope'],c['item'])]=c['before_won']; b[(c['scope'],c['item'])]=c['after_won']
        s.facts={s.fs[0].n:a,s.fs[1].n:dict(a),s.fs[2].n:b}
    def go(s): return registry.rules_for(s.j,s.fam,s.fs,s.facts)
    def test_accepts_declared(s): r,x=s.go(); s.assertEqual((len(r),x),(2,[]))
    def test_undeclared_change_is_not_adopted(s):
        s.facts[s.fs[2].n][('CFS','ifrs-full_Revenue')]=8; r,x=s.go(); s.assertEqual((len(r),x[0]['reason']),(1,'UNDECLARED_XBRL_CHANGE'))
    def test_notice_amount_mismatch(s):
        s.facts[s.fs[2].n][('CFS','dart_OperatingIncomeLoss')]+=1; s.assertEqual(s.go()[1][0]['reason'],'NOTICE_AMOUNT_NOT_IN_XBRL')
    def test_unaffected_with_difference(s):
        s.facts[s.fs[1].n][('OFS','ifrs-full_Revenue')]=9; s.assertIn('UNDECLARED_XBRL_CHANGE',[q['reason'] for q in s.go()[1]])
    def test_hash_and_missing_scope(s):
        s.fs[1]=replace(s.fs[1],digest='0'*64); s.assertTrue(all(q['reason']=='XBRL_HASH_MISMATCH' for q in s.go()[1]))
    def test_malformed_registry(s):
        import tempfile
        for edit in (lambda j:j.update(approval=True),lambda j:j['effects'][0]['carried'].pop(),lambda j:j['effects'][1]['evidence'].update(sha256='x'),lambda j:j['effects'].append(copy.deepcopy(j['effects'][0])),lambda j:j['effects'][1].update(action='FULL')):
            j=copy.deepcopy(s.j); edit(j)
            with tempfile.NamedTemporaryFile('w',suffix='.json',encoding='utf-8') as f:
                json.dump(j,f); f.flush()
                with s.assertRaises(registry.RegistryError): registry.load(f.name)
class SingleEntry(unittest.TestCase):
    RUN=['pipeline.py','run_r6.py','canonical.py','registry.py','g5c/run_stage3.py','g5c/run_native_r4.py','g5c/run_fin_r4.py']
    def test_no_runner_uses_legacy_selectors(self):
        for f in self.RUN:
            if not Path(f).is_file(): continue   # 공개용 묶음에는 run_fin_r4 가 없다
            names={n.id for n in ast.walk(ast.parse(Path(f).read_text(encoding='utf-8'))) if isinstance(n,ast.Name)}|{a.name for n in ast.walk(ast.parse(Path(f).read_text(encoding='utf-8'))) if isinstance(n,ast.ImportFrom) for a in n.names}|{n.attr for n in ast.walk(ast.parse(Path(f).read_text(encoding='utf-8'))) if isinstance(n,ast.Attribute)}
            self.assertFalse(names&{'select_version','gate','evaluate'},f)
    def test_effect_facts_live_only_in_registry(self):
        for f in self.RUN:
            if Path(f).is_file(): self.assertIsNone(re.search(r"'(UNAFFECTED|PARTIAL)'",Path(f).read_text(encoding='utf-8').replace("e['action'] in ('PARTIAL','UNAFFECTED')",'').replace("(e['action']=='UNAFFECTED')",'')),f)
def xml(shape):
    dim='<xbrldi:explicitMember dimension="ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis">ifrs-full:ConsolidatedMember</xbrldi:explicitMember>'
    seg=f'<xbrli:segment>{dim}</xbrli:segment>' if shape in('segment','both') else ''; sc=f'<xbrli:scenario>{dim}</xbrli:scenario>' if shape in('scenario','both') else ''
    return f'''<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:ifrs-full="http://xbrl.ifrs.org/taxonomy/2021-03-24/ifrs-full"><xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="http://dart.fss.or.kr/ifrs/CIK">99000001</xbrli:identifier>{seg}</xbrli:entity><xbrli:period><xbrli:startDate>2023-01-01</xbrli:startDate><xbrli:endDate>2023-12-31</xbrli:endDate></xbrli:period>{sc}</xbrli:context><xbrli:unit id="u"><xbrli:measure>iso4217:KRW</xbrli:measure></xbrli:unit><ifrs-full:Revenue contextRef="c" unitRef="u" decimals="0">5</ifrs-full:Revenue></xbrli:xbrl>'''.encode()
class Shape(unittest.TestCase):
    def go(self,s):
        b=xml(s); return verify_monetary_fact(b,FactPin(sha256(b).hexdigest(),'99000001','2023-01-01','2023-12-31','CONSOLIDATED','{http://xbrl.ifrs.org/taxonomy/2021-03-24/ifrs-full}Revenue','c','u','0',5))
    def test_both_known_shapes(self): self.assertEqual((self.go('scenario').policy,self.go('segment').policy),(POLICY,POLICY_SEGMENT))
    def test_mixed_or_absent_rejected(self):
        for s in ('both','none'):
            with self.assertRaises(EvidenceRejected): self.go(s)
if __name__=='__main__': unittest.main(verbosity=2)
