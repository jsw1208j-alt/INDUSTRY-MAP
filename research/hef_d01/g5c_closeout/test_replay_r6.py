import unittest,itertools
from dataclasses import replace
from replay_versions import *
F=('99000001','11011','2023.12')
K={'sales','op'}
d0,d1,d2,d3=(date(2024,3,z) for z in range(1,5))
def instant(d,h=0):return datetime.combine(d,time(h),KST)
def doc(day,n,role,h):
 return Filing(day.strftime('%Y%m%d')+f'{n:06}',day,F,role,h*64,capture=instant(day)+timedelta(days=1,hours=1))
a=doc(d0,99,'ORIGINAL','a');b=doc(d1,99,'AMENDMENT','b');c=doc(d1,1,'AMENDMENT','c');w=doc(d2,11,'WITHDRAWAL','d');z=doc(d2,23,'AMENDMENT','e')
def p(f,action,parents=(),values=(),carry=(),**kw):
 return Rule(f.n,f.digest,F,tuple((x.n,x.digest) for x in parents),action,tuple(values),tuple(carry),f.day,f.capture,**kw)
o=p(a,'FULL',values=(('sales',100),('op',10)))
ab=p(b,'PARTIAL',[a],[('op',12)],['sales'])
bc=p(c,'PARTIAL',[b],[('sales',105)],['op'])
cw=p(w,'RESTORE',[c],target=c.n,target_digest=c.digest,restore=b.n,restore_digest=b.digest)
def run(rows,proof,t=instant(d3),mode=PUBLIC):
 x=replay(rows,proof,family=F,keys=K,t=t,mode=mode)
 assert x['approval'] is False
 if x['status']!='RESEARCH_VALUE': assert not x['cells']
 return x
class R6(unittest.TestCase):
 def test_date_only(self):
  self.assertEqual(run([a,b],[o,ab],instant(d1))['head'],a.n)
  self.assertEqual(run([a,b],[o,ab],instant(d2))['head'],b.n)
 def test_late_exact(self):
  x=replace(a,exact=instant(d0,14))
  y=replace(o,public=instant(d0,14))
  self.assertEqual(run([x],[y],instant(d0,14))['status'],'NO_VISIBLE_FILING')
  self.assertEqual(run([x],[y],instant(d0,15))['head'],a.n)
 def test_exact_same_time_conflict(self):
  x=replace(b,exact=instant(d1,15)); y=replace(c,exact=instant(d1,15))
  self.assertEqual(run([a,x,y],[o,ab,bc])['status'],'EVIDENCE_CLOCK_CONTRADICTION')
 def test_permutations_reverse_receipt(self):
  for rr in itertools.permutations([a,b,c]):
   for pp in itertools.permutations([o,ab,bc]):
    self.assertEqual(run(rr,pp)['cells'],{'op':[12,b.n],'sales':[105,c.n]})
 def test_fork(self):
  p2=p(c,'PARTIAL',[a],[('sales',105)],['op'])
  self.assertEqual(run([a,b,c],[o,ab,p2])['status'],'FORKED_LINEAGE')
 def test_missing_scope(self):
  self.assertEqual(run([a,b],[o,replace(ab,carry=())])['status'],'INCOMPLETE_PARTIAL_SCOPE')
 def test_overlap_scope(self):
  self.assertEqual(run([a,b],[o,replace(ab,carry=('op','sales'))])['status'],'INCOMPLETE_PARTIAL_SCOPE')
 def test_unaffected(self):
  e=p(b,'UNAFFECTED',[a],carry=sorted(K))
  x=run([a,b],[o,e]);self.assertEqual(x['head'],b.n);self.assertEqual(x['cells'],run([a],[o])['cells'])
 def test_missing_full(self):
  self.assertEqual(run([a],[replace(o,data=(('op',1),))])['status'],'INCOMPLETE_FULL_SCOPE')
 def test_two_originals(self):
  self.assertEqual(run([a,replace(b,role='ORIGINAL')],[o])['status'],'ORIGINAL_UNPROVEN')
 def test_unknown_or_missing_effect(self):
  self.assertEqual(run([a,b],[o])['status'],'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
 def test_withdrawal_no_evidence(self):
  self.assertEqual(run([a,b,c,w],[o,ab,bc])['status'],'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
 def test_withdrawal_immediate_restore(self):
  x=run([a,b,c,w],[o,ab,bc,cw]);self.assertEqual(x['head'],w.n);self.assertEqual(x['cells'],run([a,b],[o,ab])['cells'])
 def test_cannot_skip_restore_parent(self):
  self.assertEqual(run([a,b,c,w],[o,ab,bc,replace(cw,restore=a.n,restore_digest=a.digest)])['status'],'WITHDRAWAL_EFFECT_UNVERIFIED')
 def test_restore_wrong_digest(self):
  self.assertEqual(run([a,b,c,w],[o,ab,bc,replace(cw,restore_digest=a.digest)])['status'],'WITHDRAWAL_EFFECT_UNVERIFIED')
 def test_original_withdrawal_after_amendment(self):
  x=p(w,'CLOSE',[b],target=a.n,target_digest=a.digest)
  self.assertEqual(run([a,b,w],[o,ab,x])['status'],'ORIGINAL_WITHDRAWN')
 def test_no_revive_via_full(self):
  takeover=p(z,'SUPERSEDE',[a,b,w],values=o.data)
  self.assertNotEqual(run([a,b,w,z],[o,ab,takeover])['status'],'RESEARCH_VALUE')
 def test_later_full_can_resolve_only_all_siblings(self):
  takeover=p(z,'SUPERSEDE',[a,b,c],values=o.data)
  self.assertEqual(run([a,b,c,z],[o,takeover])['head'],z.n)
  incomplete=p(z,'SUPERSEDE',[a,b],values=o.data)
  self.assertEqual(run([a,b,c,z],[o,incomplete])['status'],'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
 def test_missing_predecessor_digest(self):
  self.assertEqual(run([a,b],[o,replace(ab,before=((a.n,c.digest),))])['status'],'PREDECESSOR_BINDING_FAILED')
 def test_foreign_effect_family(self):
  self.assertEqual(run([a,b],[o,replace(ab,family=('x','11011','2023.12'))])['status'],'EVIDENCE_BINDING_FAILED')
 def test_impossible_earlier_proof(self):
  bb=replace(b,exact=instant(d1,15)); cc=replace(c,exact=None)
  premature=replace(bc,public=instant(d1,12))
  self.assertEqual(run([a,bb,cc],[o,ab,premature])['status'],'EVIDENCE_CLOCK_CONTRADICTION')
 def test_system_separate_clock(self):
  self.assertEqual(run([a,b],[o,ab],instant(d2),SYSTEM)['status'],'SYSTEM_PREFIX_UNVERIFIED')
  self.assertEqual(run([a,b],[o,ab],instant(d3),SYSTEM)['head'],b.n)
  self.assertEqual(run([a,b],[o,replace(ab,capture=instant(d3))],instant(d3),SYSTEM)['status'],'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
 def test_future_prefix(self):
  base=run([a,b],[o,ab],instant(d2))
  self.assertEqual(base,run([a,b,z],[o,ab,p(z,'SUPERSEDE',[a,b],values=o.data)],instant(d2)))
 def test_wrong_original_full_amount(self):
  self.assertEqual(run([a],[replace(o,data=(('op',2**63),('sales',1)))])['status'],'AMOUNT_INVALID')
if __name__=='__main__': unittest.main(verbosity=2)
