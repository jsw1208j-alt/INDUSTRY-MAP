"""Independent counterexamples and archived data boundaries (stdlib Python)."""
from dataclasses import replace
from datetime import datetime,date,timedelta
from itertools import permutations
import hashlib,json,sys
from pathlib import Path
from r6_oracle import *

def at(s):return datetime.fromisoformat(s)
def d(s):return date.fromisoformat(s)
d1=d('2024-03-30');d2=d('2024-03-31');d3=d('2024-04-01');d4=d('2024-04-02')
def kin(day,h=0,m=0):return datetime(day.year,day.month,day.day,h,m,tzinfo=KST)
def f(n,day,role,values=None,exact=None,collected=None):
    return Filing(day.strftime('%Y%m%d')+f'{n:06}',day,hashlib.sha256(f'{day}/{n}'.encode()).hexdigest(),role,
                source_exact=exact,collected=collected,values=values or {})
o=f(1,d1,'ORIGINAL',{'ebit':30,'revenue':200})
p=f(2,d2,'PARTIAL',{'ebit':40})
p2=f(3,d3,'PARTIAL',{'revenue':250})
w=f(4,d3,'WITHDRAW')
q=f(5,d2,'PARTIAL',{'ebit':39})
full=f(6,d3,'FULL',{'ebit':42})
def pr(x,targets,kind=None,affected=None,carry=frozenset(),restore=None,public=None,complete=True,**kw):
    return Proof(x.id,x.digest,kind or x.role,tuple((r.id,r.digest) for r in targets),
            public or kin(x.day,18),complete=complete,affected=frozenset(x.values if affected is None else affected),
            carry=frozenset(carry),restore=(restore.id,restore.digest) if restore else None,**kw)
def rn(a,b,**kw):return Sequence(a.id,b.id,a.digest,b.digest,kw.pop('public',kin(b.day,19)),**kw)
PP=pr(p,[o],carry={'revenue'})
P2=pr(p2,[p],carry={'ebit'})
W=pr(w,[p])
Q=pr(q,[o],carry={'revenue'})
RESET=pr(full,[o,p,q],'FULL_RESET',UNIVERSE)
controls=[]
def check(label,want,rows,proofs=(),ranks=(),cut=kin(d4),head=None,**kw):
    resp=replay(rows,cut,proofs=proofs,ranks=ranks,**kw)
    assert resp['status']==want,(label,resp,want)
    if head is not None:assert resp['head']==head.id
    if want.startswith(('HOLD','WITHDRAW','NO_VISIBLE')):assert resp['head'] is None and resp['items']=={}
    assert resp['approval'] is False and resp['operational'] is False
    controls.append({'name':label,'status':resp['status'],'head':resp['head'],'scope':'synthetic'})
    return resp
def val(resp,key,n,source):
    assert resp['items'][key]['value']==n and resp['items'][key]['source']==source.id

val(check('root_visible_on_next_midnight','RESEARCH_SELECTED_ONLY',[o],cut=kin(d2),head=o),'revenue',200,o)
check('root_date_only_same_day_excluded','NO_VISIBLE',[o],cut=kin(d1,23))
check('omit_intermediate_visible_public_row','HOLD_INCOMPLETE_PREFIX',[o,p2],[P2],expected={o.id,p.id,p2.id})
r=check('complete_partial_changes_and_attested_carry','RESEARCH_SELECTED_ONLY',[o,p],[PP],head=p)
val(r,'ebit',40,p);val(r,'revenue',200,o)
assert r['items']['revenue']['decision']==p.id and r['items']['revenue']['source_hash']==o.digest
check('assume_partial_package_without_separate_proof','HOLD_EFFECT_UNPROVEN',[o,p])
check('partial_incomplete_affected_declaration','HOLD_AFFECTED_SET_INCOMPLETE',[o,p],[replace(PP,complete=False)])
check('partial_incomplete_carry_evidence','HOLD_UNPROVED_CARRY_FORWARD',[o,p],[replace(PP,carry=frozenset())])
check('value_not_within_affected_set','HOLD_UNPROVED_CARRY_FORWARD',[o,p],[replace(PP,affected=UNIVERSE)])
check('wrong_scope_proof_no_default_cfs_to_ofs','HOLD_EFFECT_UNPROVEN',[o,p],[replace(PP,scope='OFS')])
check('adapted_filing_supplied_flag_not_registry','HOLD_EFFECT_UNPROVEN',[o,p],[replace(PP,classification='CALLER_UNVERIFIED')])
check('pinned_parent_hash_not_equal','HOLD_DIGEST_BINDING',[o,p],[replace(PP,parents=((o.id,'1'*64),))])
check('wrong_parent_not_visible','HOLD_TARGET',[o,p],[replace(PP,parents=((p2.id,p2.digest),))])
check('later_publisher_cannot_backfill_earlier_cutoff','HOLD_EFFECT_UNPROVEN',[o,p],[replace(PP,public=kin(d4,10))],cut=kin(d4))
r=check('second_partial_keeps_origin_per_item','RESEARCH_SELECTED_ONLY',[o,p,p2],[PP,P2],head=p2)
val(r,'ebit',40,p);val(r,'revenue',250,p2)
pn=replace(p,values={'ebit':None})
val(check('partial_explicit_null_not_legacy_carry','RESEARCH_SELECTED_ONLY',[o,pn],[PP]),'ebit',None,pn)
val(check('whole_restatement_missing_is_null_no_old_carry','RESEARCH_SELECTED_ONLY',[o,p,full],[PP,pr(full,[p],affected=UNIVERSE)]),'revenue',None,full)
check('full_declares_partial_fields','HOLD_SCOPE',[o,full],[pr(full,[o])])
check('withdraw_amendment_without_reactivation_documents','HOLD_PREDECESSOR_REACTIVATION_PROOF',[o,p,w],[PP,W])
r=check('withdraw_amendment_explicit_parent_restore','RESEARCH_RESTORED_WITHDRAWAL',[o,p,w],[PP,pr(w,[p],restore=o)],head=o)
val(r,'ebit',30,o);assert r['items']['ebit']['decision']==w.id
check('withdraw_original_extinguishes_chain','WITHDRAWN_WHOLE_CHAIN',[o,p,w],[PP,pr(w,[o],restore=o)])
check('withdraw_amendment_with_inexact_parent','HOLD_PREDECESSOR_REACTIVATION_PROOF',[o,p,w],[PP,pr(w,[p],restore=p)])
exw=replace(w,source_exact=kin(d3,18))
check('same_exact_withdrawal_still_excluded','RESEARCH_SELECTED_ONLY',[o,p,exw],[PP,pr(exw,[o])],cut=kin(d3,18),head=p)
check('original_withdrawal_then_unproven_full_no_revive','WITHDRAWN_WHOLE_CHAIN',[o,p,w,replace(full,day=d4,id='20240402000006')],[PP,pr(w,[o])],cut=kin(d4)+timedelta(days=1))
older=f(0,d1,'ORIGINAL',{'ebit':20,'revenue':150})
check('two_originals_do_not_resolve_by_sort','HOLD_ORIGINAL_NOT_UNIQUE',[o,older])
check('later_full_not_legal_identity_resolution','HOLD_ORIGINAL_NOT_UNIQUE',[o,older,full],[pr(full,[o,older],'FULL_RESET',UNIVERSE)])
pe=replace(p,source_exact=kin(d2,14))
qe=replace(q,source_exact=kin(d2,14))
check('exact_same_instant_both_excluded','RESEARCH_SELECTED_ONLY',[o,pe,qe],[PP,Q],cut=kin(d2,14),head=o)
check('exact_equal_without_sequence_both_eligible_but_no_order','HOLD_ORDER_UNPROVEN',[o,pe,qe],[PP,Q])
Qe=pr(qe,[pe],carry={'revenue'})
r=check('exact_equal_authoritative_sequence_and_effect','RESEARCH_SELECTED_ONLY',[o,qe,pe],[PP,Qe],[rn(pe,qe)],head=qe)
val(r,'ebit',39,qe)
check('mixed_clock_same_day_research_needs_order','HOLD_ORDER_UNPROVEN',[o,pe,q],[PP,Qe])
check('two_dated_only_with_valid_separate_order','RESEARCH_SELECTED_ONLY',[o,p,q],[PP,Qe],[rn(p,q)],head=q)
check('bad_order_digest','HOLD_BAD_ORDER_PROOF',[o,pe,qe],[PP,Qe],[replace(rn(pe,qe),earlier_sha='b'*64)])
check('bidirectional_equal_time_edges_conflict','HOLD_ORDER_CONTRADICTION',[o,pe,qe],[PP,Qe],[rn(pe,qe),rn(qe,pe)])
qe2=replace(qe,source_exact=kin(d2,15))
check('order_proof_has_to_match_exact_clock','HOLD_ORDER_CONTRADICTION',[o,pe,qe2],[PP,Qe],[rn(qe2,pe)])
check('effect_cannot_be_known_before_later_precise_parent_clock','HOLD_EVIDENCE_CLOCK_CONTRADICTION',[o,qe2,p],[Q,pr(p,[qe2],carry={'revenue'},public=kin(d2,12))])
check('later_full_reset_needs_all_candidate_ids','HOLD_ORDER_UNPROVEN',[o,p,q,full],[pr(full,[o,p],'FULL_RESET',UNIVERSE)])
check('later_full_reset_needs_complete_scope','HOLD_ORDER_UNPROVEN',[o,p,q,full],[replace(RESET,complete=False)])
r=check('later_full_reset_bound_to_all_earlier_candidates','RESEARCH_FULL_RESET',[o,p,q,full],[RESET],head=full)
val(r,'revenue',None,full);val(r,'ebit',42,full)
check('later_full_same_day_cannot_override_without_order','HOLD_ORDER_UNPROVEN',[o,p,q,replace(full,id='20240331000006',day=d2)],[pr(replace(full,id='20240331000006',day=d2),[o,p,q],'FULL_RESET',UNIVERSE)])
check('later_full_not_visible_before_public_next_day','HOLD_ORDER_UNPROVEN',[o,p,q,full],[RESET],cut=kin(d3,23))
check('later_full_proof_not_yet_public','HOLD_ORDER_UNPROVEN',[o,p,q,full],[replace(RESET,public=kin(d4,5))])
check('misdated_exact_public_clock_held','HOLD_BAD_EXACT_CLOCK',[o,replace(p,source_exact=kin(d1,14))],[PP])
check('system_historical_collection_timestamp_missing','HOLD_UNRECORDED_SYSTEM_FILINGS',[o,p],[PP],mode='SYSTEM')
os=replace(o,collected=kin(d1,22)); ps=replace(p,collected=kin(d2,22))
check('proof_system_collection_equality_rejected','HOLD_EFFECT_UNPROVEN',[os,ps],[replace(PP,observed=kin(d4))],mode='SYSTEM')
check('adhoc_system_grade_not_substitute_for_proof','HOLD_EFFECT_UNPROVEN',[os,ps],[PP],mode='SYSTEM')
check('system_both_facts_and_proofs_known','RESEARCH_SELECTED_ONLY',[os,ps],[replace(PP,observed=kin(d2,20))],mode='SYSTEM',head=ps)
assert all(replay(seq,kin(d4),proofs=[RESET])==r for seq in permutations([o,p,q,full]))
assert replay([o,p],kin(d3),proofs=[PP])==replay([o,p,p2],kin(d3),proofs=[PP,P2])

evidence=Path(sys.argv[1]); data=json.loads(evidence.read_text()); real=[]
def rck(label,want,rows,cut,**kw):
    r=replay(rows,at(cut),**kw)
    assert r['status']==want and r['approval'] is False,(label,r)
    real.append({'name':label,'cutoff':cut,'scope':'real_pinned_archive_no_effect_admission','status':r['status'],'head':r['head']})
    return r
fam=('00169215','11012','2023.06')
docs=data['by_issuer'][fam[0]]['versions']
seq=[]
for j,(rid,sample) in enumerate(docs.items()):
    kv=sample['sample_integer_KRW']
    vals={'ebit':kv['ifrs-full:ConsolidatedMember:OperatingIncomeLoss'],'revenue':kv['ifrs-full:ConsolidatedMember:Revenue']}
    pub=datetime.strptime(sample['date_KST'],'%Y%m%d').date()
    ac=at(sample['attempts'][0]['fetched_at_utc'])
    seq.append(Filing(rid,pub,sample['zip_sha256'],'ORIGINAL' if j==0 else 'PARTIAL',family=fam,collected=ac,values=vals))
rck('EnerTork date-only original & both same-day amendments invisible','NO_VISIBLE',seq,'2023-08-14T23:59:59.999999+09:00',family=fam)
rck('EnerTork after midnight no admitted complete effect','HOLD_ORDER_UNPROVEN',seq,'2023-08-15T00:00:00+09:00',family=fam)
rck('EnerTork pre-public minutes via UTC representation','NO_VISIBLE',seq,'2023-08-14T14:59:59.999999Z',family=fam)
rck('EnerTork actual system lack historical collection truth','HOLD_UNRECORDED_SYSTEM_FILINGS',seq,'2023-08-15T00:00:00+09:00',family=fam,mode='SYSTEM')
rck('EnerTork later archive date does not unlock lineage','HOLD_ORDER_UNPROVEN',seq,'2024-04-05T00:00:00+09:00',family=fam)
orig_hylok=data['by_issuer']['00165060']['versions']['20240314000793']
kv=orig_hylok['sample_integer_KRW']
vals={'ebit':kv['ifrs-full:ConsolidatedMember:OperatingIncomeLoss'],'revenue':kv['ifrs-full:ConsolidatedMember:Revenue']}
hf=('00165060','11011','2023.12')
h=Filing('20240314000793',d('2024-03-14'),orig_hylok['zip_sha256'],'ORIGINAL',family=hf,values=vals)
rck('Hy-lok true original at midnight prior to amendment','RESEARCH_SELECTED_ONLY',[h],'2024-03-15T00:00:00+09:00',family=hf)
assert data['same_day_02191_vs_02449_only_diff']['right']==['241813901','0']
print(json.dumps({'approval':False,'scope':'Independently designed two-item fixture oracle; explicit proof is synthesized only, not certified operation.',
                  'synthetic_controls_count':len(controls),'actual_cutoffs_count':len(real),'permutation_controls':24,
                  'prefix_invariance_control':True,'source_case_manifest_sha256':hashlib.sha256(evidence.read_bytes()).hexdigest(),
                  'actual_controls':real,'synthetic_controls':controls,
                  'actual_new_partial_withdrawal_or_full_promotions':0,'release_admission':False},ensure_ascii=False,indent=2))
