"""5-C 판본 판정의 유일한 입구.

규칙은 replay_versions.replay(R6, 바이트 고정) 하나다. R3·R4·R6 실행기는 모두 decide()의 결과만 쓴다.
g5c.replay.select_version 과 g5c.boundaries.gate 는 과거 결과 비교용으로만 남아 있다.
"""
from collections import Counter
from datetime import date,datetime,time
from order_policy import KST,PUBLIC,SYSTEM
from replay_versions import Filing,Rule,replay
import completeness

KEYS=frozenset((s,i) for s in ('CFS','OFS') for i in ('ifrs-full_Revenue','dart_OperatingIncomeLoss'))
VALUE='RESEARCH_VALUE'
ROLES={'':'ORIGINAL','기재정정':'AMENDMENT','첨부정정':'ATTACHMENT','첨부추가':'ATTACHMENT_ADDITION'}

def role(tag):
    """모르는 꼬리표도 멈추지 않는다. 엔진이 어떤 행위도 허용하지 않아 보류된다."""
    if '철회' in tag: return 'WITHDRAWAL'
    return ROLES.get(tag,'UNMAPPED')
def day(s): return date.fromisoformat(s if '-' in s else f'{s[:4]}-{s[4:6]}-{s[6:8]}')
def midnight(d): return datetime.combine(d,time.min,KST)

def filing(row,family,digest,capture=None):
    return Filing(row['rcept_no'],day(row['rcept_dt']),family,role(row['tags']),digest,capture=capture)

def original_rules(filings,facts,keys=KEYS):
    """최초본은 통제 항목 전부가 그 접수번호의 XBRL에서 읽힌 경우에만 FULL."""
    out=[]
    for f in filings:
        vals=facts.get(f.n,{})
        if f.role=='ORIGINAL' and set(vals)==set(keys):
            out.append(Rule(f.n,f.digest,f.family,(),'FULL',tuple(sorted(vals.items())),(),f.day,f.capture))
    return out

def why(filings,rules,t):
    """보류를 일으킨 접수번호별 이유. 판정을 바꾸지 않는 설명이다."""
    d=t.astimezone(KST).date(); seen=[f for f in filings if f.day<d]; ruled={r.child for r in rules}
    per_day=Counter(f.day for f in seen); out=[]
    for f in sorted(seen,key=lambda f:(f.day,f.n)):
        if f.n in ruled: continue
        r=[]
        if per_day[f.day]>1: r.append('SAME_DAY_ORDER_UNPROVEN')
        if f.digest is None: r.append('SOURCE_UNAVAILABLE')
        r.append({'ORIGINAL':'ORIGINAL_SCOPE_UNVERIFIED','ATTACHMENT':'ATTACHMENT_EFFECT_UNPROVEN',
          'ATTACHMENT_ADDITION':'ATTACHMENT_ADDITION_EFFECT_UNPROVEN','AMENDMENT':'AMENDMENT_EFFECT_UNREGISTERED',
          'WITHDRAWAL':'WITHDRAWAL_EFFECT_UNREGISTERED'}.get(f.role,'TAG_UNMAPPED'))
        out.append(dict(receipt=f.n,role=f.role,reasons=r))
    return out

def decide(filings,rules,holds,*,family,t,keys=KEYS,mode=PUBLIC):
    """filings: 가족 전체 판본. rules: 최초본 FULL + 등록부 규칙. holds: completeness.scan 결과."""
    res=replay(filings,rules,family=family,keys=set(keys),t=t,mode=mode)
    res['blocking']=[]; res['engine_status']=res['status']; res['completeness']=None
    if res['status']=='NO_VISIBLE_FILING': return res
    h=completeness.active(holds,family,t.astimezone(KST).date())
    if h: return dict(status=h['reason'],head=None,cells={},approval=False,blocking=why(filings,rules,t),
                      engine_status=res['engine_status'],completeness=h)
    if res['status']!=VALUE: res['blocking']=why(filings,rules,t)
    return res
