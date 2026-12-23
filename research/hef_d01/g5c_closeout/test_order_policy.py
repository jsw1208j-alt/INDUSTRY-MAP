from dataclasses import replace
import itertools,unittest
from datetime import date,datetime,timezone
from order_policy import *
F=('90000001','11012','2023.06')
W=date(2023,8,14)
D=date(2024,4,4)
def ts(day,h=0,m=0): return datetime.combine(day,time(h,m),KST)
C=ts(date(2023,8,15))
L=ts(date(2024,4,5))
P=ts(W,17)
H,J,K,M='a'*64,'b'*64,'c'*64,'d'*64
A=Receipt('20230814000099',W,F,'ORIGINAL',H,P)
B=Receipt('20230814000009',W,F,'AMENDMENT',J,P)
E=Receipt('20230814000001',W,F,'AMENDMENT',K,P)
Z=Receipt('20240404000001',D,F,'AMENDMENT',M,ts(D,16))
def proof(x,*parents,kind='REPLACE_HEAD',public=P,collect=P,scope='CFS'):
    return Effect(x.family,x.number,x.digest,scope,kind,tuple((p.number,p.digest) for p in parents),public,collect)
AB,BE=proof(B,A),proof(E,B)
def run(rows,e=(),c=C,mode=PUBLIC,scope='CFS'):
    o=resolve(rows,family=F,verified=e,cut=c,mode=mode,scope=scope)
    assert o['approval'] is False
    if o['status']!='SELECTED_RESEARCH_ONLY': assert o['receipt'] is None and o['selected_digest'] is None
    return o['status'],o['receipt']
class Tests(unittest.TestCase):
    def test_date_only_boundaries_kst_utc(self):
        for c in (ts(W),ts(W,23,59)):
            self.assertEqual(run([A],c=c),('NO_VISIBLE_FILING',None))
        self.assertEqual(run([A],c=C.astimezone(timezone.utc)),('SELECTED_RESEARCH_ONLY',A.number))
    def test_exact_time_strict(self):
        exact=replace(A,exact_public_at=P)
        for c,v in [(P,'NO_VISIBLE_FILING'),(P+timedelta(microseconds=1),'SELECTED_RESEARCH_ONLY')]:
            self.assertEqual(run([exact],c=c)[0],v)
    def test_without_links(self):
        self.assertEqual(run([A,B,E])[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_verified_reversed_number_permutations(self):
        for rows in itertools.permutations([A,B,E]):
            for proof_order in itertools.permutations([AB,BE]):
                self.assertEqual(run(rows,proof_order),('SELECTED_RESEARCH_ONLY',E.number))
    def test_partial_link(self):
        self.assertEqual(run([A,B,E],[AB])[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_fork(self):
        self.assertEqual(run([A,B,E],[AB,proof(E,A)])[0],'FORKED_EFFECT_CHAIN')
    def test_duplicate(self):
        self.assertEqual(run([A,B,B])[0],'DUPLICATE_VISIBLE_RECEIPT')
    def test_duplicate_proof(self):
        self.assertEqual(run([A,B],[AB,AB])[0],'CONFLICTING_EFFECT_EVIDENCE')
    def test_wrong_hash(self):
        self.assertEqual(run([A,B],[replace(AB,digest=K)])[0],'EVIDENCE_BINDING_FAILED')
    def test_wrong_parent_hash(self):
        self.assertEqual(run([A,B],[replace(AB,supersedes=((A.number,M),))])[0],'EVIDENCE_BINDING_FAILED')
    def test_wrong_scope(self):
        self.assertEqual(run([A,B],[AB],scope='OFS')[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_wrong_family(self):
        self.assertEqual(run([A,replace(B,family=('90000111','11012','2023.06'))],[AB])[0],'FOREIGN_FAMILY')
    def test_evidence_date_equal_future(self):
        for t in (C,C+timedelta(minutes=1)):
            self.assertEqual(run([A,B],[replace(AB,public_at=t)])[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_evidence_precedes_child(self):
        self.assertEqual(run([A,B],[replace(AB,public_at=P-timedelta(days=1))])[0],'EVIDENCE_BINDING_FAILED')
    def test_order_does_not_establish_effect(self):
        ax=replace(A,exact_public_at=ts(W,9)); bx=replace(B,exact_public_at=ts(W,10))
        self.assertEqual(run([ax,bx])[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_conflicting_clock(self):
        ax=replace(A,exact_public_at=ts(W,9)); bx=replace(B,exact_public_at=ts(W,15)); ex=replace(E,exact_public_at=ts(W,14))
        self.assertEqual(run([ax,bx,ex],[AB,BE])[0],'EFFECT_CLOCK_CONTRADICTION')
    def test_late_capture_public_vs_system(self):
        late=replace(B,collected_at=C)
        self.assertEqual(run([A,late],[AB])[1],B.number)
        self.assertEqual(run([A,late],[AB],mode=SYSTEM)[0],'SYSTEM_VISIBLE_PREFIX_UNVERIFIED')
        self.assertEqual(run([A,B],[replace(AB,collected_at=C)],mode=SYSTEM)[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
        self.assertEqual(run([A,B],[AB],mode=SYSTEM)[1],B.number)
    def test_future_prefix(self):
        base=run([A,B,E],[AB,BE])
        self.assertEqual(base,run([A,B,E,Z],[AB,BE,proof(Z,A,B,E,kind='SUPERSEDES_ALL',public=ts(D,18))]))
        self.assertEqual(base,run([A,B,E,replace(Z,digest=None,number='BROKEN_FUTURE')],[AB,BE]))
    def test_late_unattested(self):
        self.assertEqual(run([A,B,E,Z],c=L)[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_complete_late_supersedes_scoped(self):
        e=proof(Z,A,B,E,kind='SUPERSEDES_ALL',public=ts(D,18))
        self.assertEqual(run([A,B,E,Z],[e],c=L),('SELECTED_RESEARCH_ONLY',Z.number))
        self.assertEqual(run([A,B,E,Z],[e],c=L,scope='OFS')[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_incomplete_late_supersedes(self):
        e=proof(Z,A,B,kind='SUPERSEDES_ALL',public=ts(D,18))
        self.assertEqual(run([A,B,E,Z],[e],c=L)[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_withdrawal_not_revert(self):
        self.assertEqual(run([A,replace(B,role='WITHDRAWAL')],[AB])[0],'WITHDRAWAL_EFFECT_UNSUPPORTED')
    def test_attachment_not_fallback(self):
        self.assertEqual(run([A,replace(Z,role='ATTACHMENT',digest=None)],c=L)[0],'ATTACHMENT_EFFECT_UNPROVEN')
    def test_no_implicit_full_replacement(self):
        self.assertEqual(run([A,Z],c=L)[0],'AMENDMENT_EFFECT_UNPROVEN')
    def test_source_unavailable_not_fallback(self):
        self.assertEqual(run([replace(A,digest=None)])[0],'SOURCE_UNAVAILABLE')
    def test_naive_query_rejected(self):
        self.assertEqual(run([A],c=C.replace(tzinfo=None))[0],'INVALID_QUERY')
    def test_current_proof_cannot_authenticate_historical_effect(self):
        later=proof(E,B,public=ts(D,17))
        self.assertEqual(run([A,B,E],[AB,later])[0],'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_impossible_collection_and_proof_capture(self):
        self.assertEqual(run([replace(A,collected_at=P-timedelta(days=1))],mode=SYSTEM)[0],
                         'SYSTEM_VISIBLE_PREFIX_UNVERIFIED')
        self.assertEqual(run([A,B],[replace(AB,collected_at=P-timedelta(minutes=10))],mode=SYSTEM)[0],
                         'SAME_DAY_ORDER_OR_EFFECT_UNPROVEN')
    def test_partial_clock_edge_cannot_predate_exact_parent(self):
        ax=replace(A,exact_public_at=ts(W,15))
        premature=replace(AB,public_at=ts(W,12))
        self.assertEqual(run([ax,B],[premature])[0],'EFFECT_CLOCK_CONTRADICTION')
        self.assertEqual(run([ax,B],[AB])[1],B.number)
if __name__=='__main__':unittest.main(verbosity=2)
