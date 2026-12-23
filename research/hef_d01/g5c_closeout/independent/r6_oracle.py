"""R6 independent policy oracle in a two-item restricted scope. NOT operations."""
from dataclasses import dataclass,field
from datetime import date,datetime
import re
from zoneinfo import ZoneInfo

KST=ZoneInfo('Asia/Seoul')
H=re.compile(r'[0-9a-f]{64}')
R=re.compile(r'[0-9]{14}')
UNIVERSE=frozenset({'revenue','ebit'})
FAMILY=('00000001','11011','2023.12')
CLASS='PRIMARY_REVIEW_REGISTRY_TEST_ONLY'

@dataclass(frozen=True)
class Filing:
    id:str
    day:date
    digest:str
    role:str
    family:tuple=FAMILY
    source_exact:datetime|None=None
    collected:datetime|None=None
    values:dict=field(default_factory=dict)
    scope:str='CFS'

@dataclass(frozen=True)
class Proof:
    child:str
    digest:str
    kind:str
    parents:tuple
    public:datetime
    scope:str='CFS'
    complete:bool=False
    affected:frozenset=frozenset()
    carry:frozenset=frozenset()
    restore:tuple|None=None
    observed:datetime|None=None
    classification:str=CLASS

@dataclass(frozen=True)
class Sequence:
    earlier:str
    later:str
    earlier_sha:str
    later_sha:str
    public:datetime
    scope:str='CFS'
    observed:datetime|None=None
    classification:str=CLASS

def aware(t):
    return isinstance(t,datetime) and t.utcoffset() is not None

def digest(s):
    return type(s) is str and bool(H.fullmatch(s))

def valid_filing(x):
    return (type(x.id) is str and bool(R.fullmatch(x.id))
            and x.id[:8]==x.day.strftime('%Y%m%d')
            and digest(x.digest) and isinstance(x.values,dict)
            and set(x.values)<=UNIVERSE
            and all(v is None or type(v) is int and -(2**63)<=v<2**63 for v in x.values.values()))

def timeline(l,r):
    if l.day!=r.day:return -1 if l.day<r.day else 1
    if l.source_exact is not None and r.source_exact is not None and l.source_exact!=r.source_exact:
        return -1 if l.source_exact<r.source_exact else 1
    return 0

def replay(filings,as_of,*,proofs=(),ranks=(),mode='PUBLIC',expected=None,family=FAMILY,scope='CFS'):
    """Proofs/ranks need a separately controlled verifier, not deserialization from filing fields.
    Real target, primary evidence byte hashes and actual known_at are verified upstream.
    """
    def out(status,head=None,items=None):
        return {'status':status,'head':head,'items':items or {},'approval':False,'operational':False}
    if not aware(as_of) or mode not in ('PUBLIC','SYSTEM') or scope not in ('CFS','OFS'):return out('HOLD_QUERY')
    qday=as_of.astimezone(KST).date(); visible={}
    for x in filings:
        if x.family!=family or x.scope!=scope:continue
        if type(x.day) is not date:return out('HOLD_PUBLIC_DAY_UNKNOWN')
        if x.day>qday:continue
        if x.source_exact is None:
            if x.day>=qday:continue
        else:
            if not aware(x.source_exact) or x.source_exact.astimezone(KST).date()!=x.day:return out('HOLD_BAD_EXACT_CLOCK')
            if x.source_exact>=as_of:continue
        if not valid_filing(x) or x.id in visible:return out('HOLD_RECEIPT_OR_DIGEST')
        visible[x.id]=x
    ids=set(visible)
    if expected is not None and ids!=set(expected):return out('HOLD_INCOMPLETE_PREFIX')
    if not ids:return out('NO_VISIBLE')
    if mode=='SYSTEM' and any(not aware(x.collected) or x.collected>=as_of or x.collected.astimezone(KST).date()<x.day or
                              (x.source_exact is not None and x.collected<x.source_exact) for x in visible.values()):
        return out('HOLD_UNRECORDED_SYSTEM_FILINGS')
    roots=[x for x in visible.values() if x.role=='ORIGINAL']
    if len(roots)!=1:return out('HOLD_ORIGINAL_NOT_UNIQUE')
    original=roots[0]
    if not all(x.role in ('ORIGINAL','PARTIAL','FULL','WITHDRAW') for x in visible.values()):
        return out('HOLD_ROLE')
    def evidence_visible(e):
        return (e.classification==CLASS and e.scope==scope and aware(e.public) and e.public<as_of
                and (mode!='SYSTEM' or aware(e.observed) and e.public<=e.observed<as_of))
    def evidence_clock(e, *rows):
        return all(e.public.astimezone(KST).date()>=x.day and
                   (x.source_exact is None or e.public>=x.source_exact) for x in rows)
    effects={}
    for e in proofs:
        if e.child not in ids or not evidence_visible(e):continue
        x=visible[e.child]
        need_kind=(e.kind==x.role or e.kind=='FULL_RESET' and x.role=='FULL')
        try: targets=dict(e.parents)
        except (ValueError,TypeError):return out('HOLD_PROOF')
        if e.child in effects or e.digest!=x.digest or not need_kind or len(targets)!=len(e.parents):
            return out('HOLD_PROOF')
        if not targets or e.child in targets or set(targets)-ids:return out('HOLD_TARGET')
        if any(visible[k].digest!=v for k,v in targets.items()):
            return out('HOLD_DIGEST_BINDING')
        if not evidence_clock(e,x,*(visible[k] for k in targets)):
            return out('HOLD_EVIDENCE_CLOCK_CONTRADICTION')
        effects[e.child]=(e,targets)
    # Physical document publication order and independently clocked, digest-bound ordinal proof.
    arcs={x:set() for x in ids}
    for a in ids:
        for b in ids:
            if timeline(visible[a],visible[b])<0:arcs[a].add(b)
    for r in ranks:
        if r.earlier not in ids or r.later not in ids or not evidence_visible(r):continue
        a,b=visible[r.earlier],visible[r.later]
        if a.id==b.id or r.earlier_sha!=a.digest or r.later_sha!=b.digest or not evidence_clock(r,a,b):
            return out('HOLD_BAD_ORDER_PROOF')
        if timeline(a,b)>0:
            return out('HOLD_ORDER_CONTRADICTION')
        arcs[a.id].add(b.id)
    def reachable(x,y):
        pending=list(arcs[x]); seen=set()
        while pending:
            j=pending.pop()
            if j==y:return True
            if j not in seen:
                seen.add(j); pending.extend(arcs[j]-seen)
        return False
    if any(reachable(x,x) for x in ids) or any(reachable(x,original.id) for x in ids-{original.id}):
        return out('HOLD_ORDER_CONTRADICTION')
    def snapshot(x,decision_id=None):
        return {item:{'value':x.values.get(item),'source':x.id,'source_hash':x.digest,'decision':decision_id or x.id}
                for item in sorted(UNIVERSE)}
    # A scope-complete reset can resolve an older unresolved sibling fork, but not a
    # different legal family/original or any withdrawal in this bounded model.
    resets=[visible[k] for k,(e,targets) in effects.items()
            if e.kind=='FULL_RESET' and e.complete is True and e.affected==UNIVERSE
            and not e.carry and set(targets)==ids-{k}
            and all(reachable(previous,k) for previous in ids-{k})]
    if len(resets)==1 and not any(x.role=='WITHDRAW' for x in visible.values()):
        return out('RESEARCH_FULL_RESET',resets[0].id,snapshot(resets[0]))
    unprocessed=set(ids); ordered=[]
    while unprocessed:
        possible={x for x in unprocessed if not any(x in arcs[y] for y in unprocessed)}
        if len(possible)!=1:return out('HOLD_ORDER_UNPROVEN')
        n=possible.pop();ordered.append(visible[n]);unprocessed.remove(n)
    if ordered[0]!=original:return out('HOLD_ORIGINAL_NOT_FIRST')
    if set(original.values)!=UNIVERSE:return out('HOLD_ORIGINAL_SCOPE_NOT_COMPLETE')
    head=original; state=snapshot(head); revoked=set(); history={}; restore_audit=None
    for x in ordered[1:]:
        e,targets=effects.get(x.id,(None,None))
        if e is None:return out('HOLD_EFFECT_UNPROVEN')
        if x.role=='WITHDRAW':
            if x.values or e.affected or e.carry:return out('HOLD_WITHDRAWAL_BINDING')
            if set(targets)=={original.id}:return out('WITHDRAWN_WHOLE_CHAIN')
            if set(targets)!={head.id} or head.id not in history:return out('HOLD_WITHDRAWAL_TARGET_NOT_HEAD')
            prev,old_state=history[head.id]
            if e.restore!=(prev.id,prev.digest) or prev.id in revoked:
                return out('HOLD_PREDECESSOR_REACTIVATION_PROOF')
            revoked.add(head.id); head=prev
            state={k:v|{'decision':x.id} for k,v in old_state.items()}
            restore_audit=x.id
            continue
        if e.kind=='FULL_RESET':return out('HOLD_INCOMPLETE_FULL_SUPERSESSION')
        if set(targets)!={head.id}:return out('HOLD_AMENDMENT_NOT_CURRENT_HEAD')
        if e.complete is not True:return out('HOLD_AFFECTED_SET_INCOMPLETE')
        if x.role=='PARTIAL':
            if not e.affected or e.affected!=set(x.values) or e.carry!=(UNIVERSE-e.affected):
                return out('HOLD_UNPROVED_CARRY_FORWARD')
            if not e.affected<=UNIVERSE or not e.carry<=state.keys():return out('HOLD_SCOPE')
            # A previously unknown or explicitly omitted field is not invented.
            fresh={k:(v if k in e.carry else
                      {'value':x.values[k],'source':x.id,'source_hash':x.digest,'decision':x.id})
                   for k,v in state.items()}
            fresh={k:v|{'decision':x.id} if k in e.carry else v for k,v in fresh.items()}
        elif x.role=='FULL' and e.affected==UNIVERSE and not e.carry:
            fresh=snapshot(x)
        else:
            return out('HOLD_SCOPE')
        history[x.id]=(head,state);state=fresh;head=x;restore_audit=None
    return out('RESEARCH_RESTORED_WITHDRAWAL' if restore_audit else 'RESEARCH_SELECTED_ONLY',head.id,state)
