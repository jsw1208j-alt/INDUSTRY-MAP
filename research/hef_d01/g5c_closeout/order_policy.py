"""Research-only 5-C receipt resolver. No official FIN attestation or fact writes.
Trust boundary: `verified` is a separate review-side registry of validated evidence,
never a boolean read from filing payloads. Receipt.exact_public_at is also a
review-side input and not trusted from filings. No such proof is registered for live R5 cases.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
import re

KST=ZoneInfo("Asia/Seoul")
PUBLIC="PUBLIC_INFORMATION_PIT"
SYSTEM="SYSTEM_AS_KNOWN"
@dataclass(frozen=True)
class Receipt:
    number: str
    day: date
    family: tuple[str,str,str]  # corp_code, report_code, fiscal period
    role: str                 # ORIGINAL / AMENDMENT / ATTACHMENT / WITHDRAWAL
    digest: str | None       # exact archived source zip hash; None means unavailable
    collected_at: datetime | None = None
    exact_public_at: datetime | None = None # populated only by primary-source verifier
@dataclass(frozen=True)
class Effect:
    family: tuple[str,str,str]
    receipt: str
    digest: str
    scope: str
    kind: str   # REPLACE_HEAD / SUPERSEDES_ALL, exact scope, NOT a general amendment flag
    supersedes: tuple[tuple[str,str], ...] # (receipt, exact predecessor digest)
    public_at: datetime # time evidence itself became available publicly, not authorship date
    collected_at: datetime | None # mode SYSTEM requires own evidence acquisition too

def is_aware(t):
    return isinstance(t,datetime) and t.tzinfo is not None and t.utcoffset() is not None

def validhash(h):
    return isinstance(h,str) and re.fullmatch(r"[0-9a-f]{64}",h) is not None

def resolve(rows, *, family, scope, cut, mode, verified=()):
    result=dict(status=None,receipt=None,visible=[],selected_digest=None,approval=False)
    def end(status,receipt=None):
        return result|dict(status=status,receipt=receipt.number if receipt else None,
             selected_digest=receipt.digest if receipt else None)
    if not is_aware(cut) or mode not in (PUBLIC,SYSTEM):
        return end("INVALID_QUERY")
    if scope not in ("CFS","OFS"):
        return end("INVALID_SCOPE")
    visible={}
    for x in rows:
        if x.family!=family: return end("FOREIGN_FAMILY")
        if type(x.day) is not date: return end("PUBLICATION_DATE_UNKNOWN")
        if x.day>cut.astimezone(KST).date(): continue
        if x.exact_public_at is None:
            if x.day==date.max: continue
            if datetime.combine(x.day+timedelta(days=1),time.min,KST)>cut: continue
        elif not is_aware(x.exact_public_at) or x.exact_public_at.astimezone(KST).date()!=x.day:
            return end("PUBLICATION_CLOCK_UNPROVEN")
        elif not x.exact_public_at<cut: continue
        if not isinstance(x.number,str) or not re.fullmatch(r"[0-9]{14}",x.number) or x.number[:8]!=x.day.strftime("%Y%m%d"):
            return end("INVALID_VISIBLE_RECEIPT")
        if x.number in visible: return end("DUPLICATE_VISIBLE_RECEIPT")
        visible[x.number]=x
    result["visible"]=sorted(visible)
    if not visible: return end("NO_VISIBLE_FILING")
    if mode==SYSTEM and any(not is_aware(x.collected_at) or not (x.collected_at<cut) or x.collected_at.astimezone(KST).date()<x.day
                            or (x.exact_public_at is not None and x.collected_at<x.exact_public_at)
                            for x in visible.values()):
        return end("SYSTEM_VISIBLE_PREFIX_UNVERIFIED")
    if sum(x.role=="ORIGINAL" for x in visible.values())!=1:
        return end("ORIGINAL_UNPROVEN")
    if any(x.role=="WITHDRAWAL" for x in visible.values()):
        return end("WITHDRAWAL_EFFECT_UNSUPPORTED")
    origin=next(x for x in visible.values() if x.role=="ORIGINAL")
    if any(x.day<origin.day or (x.exact_public_at is not None and origin.exact_public_at is not None
           and x.exact_public_at<origin.exact_public_at) for x in visible.values()):
        return end("ORIGINAL_NOT_FIRST")
    effects={}
    for e in verified:
        if (e.family,e.scope)!=(family,scope) or e.receipt not in visible:
            continue
        if not is_aware(e.public_at): return end("EVIDENCE_CLOCK_INVALID")
        if not e.public_at<cut: continue
        if mode==SYSTEM and (not is_aware(e.collected_at) or not e.public_at<=e.collected_at<cut):
            continue
        if e.receipt in effects:
            return end("CONFLICTING_EFFECT_EVIDENCE")
        child=visible[e.receipt]
        if (child.role!="AMENDMENT" or not validhash(child.digest) or
            e.digest!=child.digest or e.kind not in ("REPLACE_HEAD","SUPERSEDES_ALL")
            or e.public_at.astimezone(KST).date()<child.day
            or (child.exact_public_at is not None and e.public_at<child.exact_public_at)):
            return end("EVIDENCE_BINDING_FAILED")
        targets=dict(e.supersedes)
        if not targets or len(targets)!=len(e.supersedes): return end("EFFECT_TARGET_INVALID")
        for target,h in targets.items():
            if target==e.receipt or target not in visible: return end("EFFECT_TARGET_INVALID")
            parent=visible[target]
            if parent.day>child.day or (parent.exact_public_at is not None and
                (e.public_at<parent.exact_public_at or
                (child.exact_public_at is not None and parent.exact_public_at>=child.exact_public_at))):
                return end("EFFECT_CLOCK_CONTRADICTION")
            if not validhash(h) or h!=parent.digest: return end("EVIDENCE_BINDING_FAILED")
        effects[e.receipt]=(e.kind,set(targets))
    # Full supersession can clear a historical fork for this scope only if it
    # expressly covers every other known-visible receipt, and no separate withdrawal.
    snapshots=[visible[n] for n,(kind,tg) in effects.items()
               if kind=="SUPERSEDES_ALL" and tg==set(visible)-{n}]
    if len(snapshots)>1: return end("CONFLICTING_EFFECT_EVIDENCE")
    if len(snapshots)==1:
        candidate=snapshots[0]
        if any(candidate.number in t for n,(k,t) in effects.items() if n!=candidate.number):
            return end("CONFLICTING_EFFECT_EVIDENCE")
        return end("SELECTED_RESEARCH_ONLY",candidate)
    remaining=set(visible)-{origin.number}
    head=origin
    while remaining:
        next_heads=[visible[n] for n in remaining if effects.get(n)==("REPLACE_HEAD",{head.number})]
        if len(next_heads)>1: return end("FORKED_EFFECT_CHAIN")
        if not next_heads:
            if any(visible[n].role=="ATTACHMENT" for n in remaining):
                return end("ATTACHMENT_EFFECT_UNPROVEN")
            day_counts={visible[n].day:0 for n in remaining|{head.number}}
            for n in remaining|{head.number}: day_counts[visible[n].day]+=1
            if any(v>1 for v in day_counts.values()):
                return end("SAME_DAY_ORDER_OR_EFFECT_UNPROVEN")
            return end("AMENDMENT_EFFECT_UNPROVEN")
        head=next_heads[0]
        remaining.remove(head.number)
    if not validhash(head.digest): return end("SOURCE_UNAVAILABLE")
    return end("SELECTED_RESEARCH_ONLY",head)
