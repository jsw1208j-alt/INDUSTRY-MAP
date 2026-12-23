"""Bounded version/effect materializer. Verification maps are trusted review inputs.
No acceptance of filing-provided truth booleans. All opened states remain research."""
from dataclasses import dataclass
from datetime import date,datetime,time,timedelta
from order_policy import KST,is_aware,validhash,PUBLIC,SYSTEM
import re
@dataclass(frozen=True)
class Filing:
    n: str
    day: date
    family: tuple
    role: str
    digest: str|None
    exact: datetime|None=None
    capture: datetime|None=None

@dataclass(frozen=True)
class Rule:
    child: str
    child_digest: str
    family: tuple
    before: tuple # (receipt,digest) pairs bound by upstream reviewer
    action: str # FULL / PARTIAL / SUPERSEDE / RESTORE / CLOSE
    data: tuple # (leased scope fact key, exact integer KRW)
    carry: tuple
    public: datetime|date
    capture: datetime|None=None
    restore: str|None=None
    target: str|None=None
    target_digest: str|None=None
    restore_digest: str|None=None
    # See: primary attribution of legal target / restore state's effect is verified upstream.

def replay(rows, rules, *, family, keys, t, mode=PUBLIC):
    def out(s, head=None, cells=None):
        return dict(status=s,head=head,cells=cells or {},approval=False)
    def hold(s): return out(s)
    if mode not in (PUBLIC,SYSTEM) or not is_aware(t) or not keys:
        return hold('INVALID_QUERY')
    d=t.astimezone(KST).date()
    visible={}
    for f in rows:
        if type(f.day) is not date: return hold('INVALID_DAY')
        if f.day>d: continue
        if f.exact is None:
            if f.day>=d: continue
        elif not is_aware(f.exact) or f.exact.astimezone(KST).date()!=f.day:
            return hold('INVALID_PUBLIC_CLOCK')
        elif f.exact>=t: continue
        if f.family!=family or not re.fullmatch(r'[0-9]{14}',f.n) or f.n[:8]!=f.day.strftime('%Y%m%d'):
            return hold('MISBOUND_FILING')
        if f.n in visible: return hold('DUPLICATE_FILING')
        visible[f.n]=f
    if not visible: return hold('NO_VISIBLE_FILING')
    def received(f):
        return is_aware(f.capture) and f.capture<t and f.capture.astimezone(KST).date()>=f.day and (f.exact is None or f.capture>=f.exact)
    if mode==SYSTEM and not all(map(received,visible.values())):
        return hold('SYSTEM_PREFIX_UNVERIFIED')
    originals=[f for f in visible.values() if f.role=='ORIGINAL']
    if len(originals)!=1: return hold('ORIGINAL_UNPROVEN')
    orig=originals[0]
    if any(f.day<orig.day or (f.exact and orig.exact and f.exact<orig.exact) for f in visible.values()):
        return hold('ORIGINAL_NOT_FIRST')
    proof={}
    for e in rules:
        if e.child not in visible: continue
        if type(e.public) is date:
            if e.public>=d: continue
            clock=datetime.combine(e.public+timedelta(days=1),time.min,KST)
            proof_day=e.public
        elif is_aware(e.public):
            if e.public>=t: continue
            clock=e.public; proof_day=e.public.astimezone(KST).date()
        else: return hold('INVALID_EVIDENCE_CLOCK')
        if mode==SYSTEM and not (is_aware(e.capture) and clock<=e.capture<t): continue
        f=visible[e.child]; ps=dict(e.before); vals=dict(e.data)
        if e.family!=family or not validhash(f.digest) or e.child_digest!=f.digest or f.n in proof:
            return hold('EVIDENCE_BINDING_FAILED')
        if proof_day<f.day or (f.exact and clock<f.exact): return hold('EVIDENCE_CLOCK_CONTRADICTION')
        if len(ps)!=len(e.before) or len(vals)!=len(e.data) or len(set(e.carry))!=len(e.carry): return hold('DUPLICATE_SCOPE_OR_TARGET')
        if any(type(v) is not int or not -(2**63)<=v<2**63 for v in vals.values()): return hold('AMOUNT_INVALID')
        for a,h in ps.items():
            if a not in visible or a==f.n or not validhash(h) or visible[a].digest!=h: return hold('PREDECESSOR_BINDING_FAILED')
            p=visible[a]
            if p.day>f.day or (p.exact and (clock<p.exact or (f.exact and p.exact>=f.exact))): return hold('EVIDENCE_CLOCK_CONTRADICTION')
        role_actions={'ORIGINAL':{'FULL'},'AMENDMENT':{'FULL','PARTIAL','UNAFFECTED','SUPERSEDE'},'WITHDRAWAL':{'RESTORE','CLOSE'}}
        if e.action not in role_actions.get(f.role,set()): return hold('ACTION_ROLE_MISMATCH')
        if e.action in ('FULL','SUPERSEDE') and (set(vals)!=keys or e.carry): return hold('INCOMPLETE_FULL_SCOPE')
        if e.action=='PARTIAL' and (not vals or set(vals)&set(e.carry) or set(vals)|set(e.carry)!=keys):
            return hold('INCOMPLETE_PARTIAL_SCOPE')
        if e.action=='UNAFFECTED' and (vals or set(e.carry)!=keys): return hold('INCOMPLETE_CARRY_SCOPE')
        if e.action in ('RESTORE','CLOSE') and (vals or e.carry): return hold('WITHDRAWAL_MUST_NOT_CARRY_VALUES')
        if e.action in ('FULL','PARTIAL','UNAFFECTED','CLOSE','RESTORE') and len(ps)!=(0 if f==orig else 1):
            return hold('PARENT_COUNT_MISMATCH')
        proof[f.n]=(e,set(ps),vals)
    pending=set(visible)-{orig.n}
    full=[n for n in pending if n in proof and proof[n][0].action=='SUPERSEDE' and proof[n][1]==set(visible)-{n}]
    if full and not any(f.role=='WITHDRAWAL' for f in visible.values()):
        if len(full)!=1 or any(full[0] in q[1] for n,q in proof.items() if n!=full[0]):
            return hold('CONFLICTING_SUPERSESSION')
        h=full[0]; return out('RESEARCH_VALUE',h,{k:[v,h] for k,v in proof[h][2].items()})
    if orig.n not in proof: return hold('ORIGINAL_SCOPE_UNVERIFIED')
    state={k:[v,orig.n] for k,v in proof[orig.n][2].items()}
    head=orig.n; history={head:state}; prev={}; dead=set(); had_withdraw=False
    while pending:
        options=[n for n in pending if n in proof and proof[n][1]=={head} and proof[n][0].action!='SUPERSEDE']
        if len(options)!=1: return hold('FORKED_LINEAGE' if len(options)>1 else 'ORDER_EFFECT_OR_SOURCE_UNVERIFIED')
        n=options[0]; e,_,vals=proof[n]
        if e.action=='CLOSE':
            if (e.target!=orig.n or e.target_digest!=orig.digest or not validhash(e.target_digest)
                or e.restore is not None or e.restore_digest is not None or len(pending)!=1): return hold('WITHDRAWAL_EFFECT_UNVERIFIED')
            return out('ORIGINAL_WITHDRAWN',n)
        if e.action=='RESTORE':
            if (had_withdraw or e.target!=head or e.target_digest!=visible[head].digest or head not in prev
                or e.restore!=prev[head] or e.restore not in history or e.restore in dead
                or not validhash(e.restore_digest) or e.restore_digest!=visible[e.restore].digest):
                return hold('WITHDRAWAL_EFFECT_UNVERIFIED')
            state=history[e.restore].copy(); dead.add(head); had_withdraw=True
        elif e.action in ('PARTIAL','UNAFFECTED'): state={k:state[k] for k in e.carry}|{k:[v,n] for k,v in vals.items()}
        else: state={k:[v,n] for k,v in vals.items()}
        prev[n]=head; head=n; history[n]=state; pending.remove(n)
    return out('RESEARCH_VALUE',head,state)
