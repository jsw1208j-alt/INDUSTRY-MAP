"""Research-only conservative daily PIT reference. No production modifications.
Inputs already normalized; real extraction, identity & lineage evidence are upstream requirements.
"""
from dataclasses import dataclass
from datetime import date
from typing import Optional
@dataclass(frozen=True)
class Filing:
    receipt: str
    published: date
    kind: str # ORIGINAL, CONTENT_AMEND, ATTACH_AMEND, ATTACH_ADD, WITHDRAW, UNKNOWN
    value: Optional[int]=None
    source: str='UNKNOWN' # XBRL_ORIGINAL, API, BULK
    proof: bool=False
    carry_proven: bool=False
    currency: str=''
    quality: bool=False
    supersedes: str=''

def asof(chain, cutoff, *, history_complete, historical_identity, approved_currencies):
    """Return status, grade, value, receipt; no data known on/after cutoff used."""
    fail=lambda reason: (reason,'U',None,None)
    if not history_complete or not historical_identity: return fail('INCOMPLETE_EVIDENCE')
    visible=[f for f in chain if f.published<cutoff]
    if not visible: return fail('NOT_PUBLIC')
    if any(f.kind not in {'ORIGINAL','CONTENT_AMEND','ATTACH_AMEND','ATTACH_ADD','WITHDRAW'} for f in visible): return fail('UNKNOWN_TAG')
    originals=[f for f in visible if f.kind=='ORIGINAL']
    if len(originals)!=1: return fail('AMBIGUOUS_ORIGINAL')
    if min(f.published for f in visible)<originals[0].published: return fail('BAD_LINEAGE')
    if len({f.receipt for f in visible})!=len(visible): return fail('DUPLICATE_RECEIPT')
    day=max(f.published for f in visible); latest=[f for f in visible if f.published==day]
    if len(latest)>1:
        # A unique terminal receipt plus explicit supersedes path must cover all same-day filings.
        targets={f.supersedes for f in latest if f.supersedes}; terminals=[f for f in latest if f.receipt not in targets]
        if len(terminals)!=1: return fail('SAME_DAY_CONFLICT')
        node=terminals[0]; seen=set(); by={f.receipt:f for f in latest}
        while node.receipt not in seen:
            seen.add(node.receipt)
            if node.supersedes not in by: break
            node=by[node.supersedes]
        if seen!=set(by): return fail('SAME_DAY_CONFLICT')
        current=terminals[0]
    else: current=latest[0]
    if current.kind=='WITHDRAW': return fail('WITHDRAWN')
    if current.kind in {'ATTACH_AMEND','ATTACH_ADD'} and not current.carry_proven: return fail('ATTACHMENT_EFFECT_UNKNOWN')
    if current.value is None or not current.proof or not current.quality: return fail('BLOCKED_MISSING_OR_INELIGIBLE_CURRENT_VINTAGE')
    if current.currency not in approved_currencies: return fail('CURRENCY_UNCONFIRMED')
    if current.source not in {'API','XBRL_ORIGINAL','XBRL_AMENDED'}: return fail('UNPROVEN_BULK')
    if current.kind=='ORIGINAL':
        if current.source=='XBRL_AMENDED': return fail('SOURCE_VERSION_CONFLICT')
        # Do not use future correction metadata to distinguish A2R at cutoff.
        grade='A1' if current.source=='XBRL_ORIGINAL' else 'A2'
    else:
        if current.source=='XBRL_ORIGINAL': return fail('SOURCE_VERSION_CONFLICT')
        grade='B'
    return ('OK',grade,current.value,current.receipt)
