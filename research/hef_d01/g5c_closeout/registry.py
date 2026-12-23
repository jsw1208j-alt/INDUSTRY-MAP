"""정정 효과 등록부를 읽고 규칙으로 바꾼다. 판정 근거는 EFFECT_REGISTRY.json 에만 있다.

등록부의 변경 항목·금액은 공시문 근거로 사람이 적은 값이다. XBRL 은 대조에만 쓰고,
XBRL 값 차이에서 변경 항목을 만들지 않는다. 어긋나면 규칙을 만들지 않아 판정은 보류된다.
"""
import json,re
from pathlib import Path
from replay_versions import Rule
from canonical import KEYS,day
HEX=re.compile('[0-9a-f]{64}')
class RegistryError(ValueError): pass
def need(ok,msg):
    if not ok: raise RegistryError(msg)

def load(path='EFFECT_REGISTRY.json'):
    j=json.loads(Path(path).read_text(encoding='utf-8'))
    need(j.get('approval') is False,'APPROVAL_MUST_BE_FALSE')
    seen=set()
    for e in j['effects']:
        need(e['child']['receipt'] not in seen,'DUPLICATE_CHILD'); seen.add(e['child']['receipt'])
        need(e['action'] in ('PARTIAL','UNAFFECTED'),'ACTION_NOT_SUPPORTED_BY_REGISTRY')
        for q in (e['child'],e['parent']): need(HEX.fullmatch(q['xbrl_zip_sha256']) is not None,'XBRL_HASH')
        ev=e['evidence']
        need(ev.get('kind')=='DART_CORRECTION_NOTICE' and ev['receipt']==e['child']['receipt'],'EVIDENCE_BINDING')
        need(HEX.fullmatch(ev['sha256']) is not None and ev['url'].startswith('https://dart.fss.or.kr/') and ev['statement'],'EVIDENCE_SOURCE')
        ch={(c['scope'],c['item']) for c in e['changed']}; ca={tuple(c) for c in e['carried']}
        need(len(ch)==len(e['changed']) and len(ca)==len(e['carried']) and not ch&ca and ch|ca==KEYS,'SCOPE_NOT_EXACT')
        need((e['action']=='UNAFFECTED')==(not ch),'ACTION_SCOPE')
        need(all(type(c[k]) is int for c in e['changed'] for k in ('before_won','after_won')),'AMOUNT_TYPE')
    return j

def rules_for(j,family,filings,facts):
    """(규칙 목록, 거절 목록). 거절된 항목은 규칙이 없으므로 그 정정부터 보류된다."""
    by={f.n:f for f in filings}; rules=[]; rejected=[]
    for e in j['effects']:
        if tuple(e['family'])!=tuple(family): continue
        c,p=by.get(e['child']['receipt']),by.get(e['parent']['receipt'])
        def no(why): rejected.append(dict(child=e['child']['receipt'],reason=why))
        if c is None or p is None: no('RECEIPT_NOT_IN_CHAIN'); continue
        if (c.digest,p.digest)!=(e['child']['xbrl_zip_sha256'],e['parent']['xbrl_zip_sha256']): no('XBRL_HASH_MISMATCH'); continue
        a,b=facts.get(p.n,{}),facts.get(c.n,{})
        if set(a)!=KEYS or set(b)!=KEYS: no('XBRL_SCOPE_INCOMPLETE'); continue
        want={(x['scope'],x['item']):x for x in e['changed']}
        if any(a[k]!=x['before_won'] or b[k]!=x['after_won'] for k,x in want.items()): no('NOTICE_AMOUNT_NOT_IN_XBRL'); continue
        if any(a[k]!=b[k] for k in KEYS-set(want)): no('UNDECLARED_XBRL_CHANGE'); continue
        rules.append(Rule(c.n,c.digest,tuple(family),((p.n,p.digest),),e['action'],
            tuple(sorted((k,x['after_won']) for k,x in want.items())),tuple(sorted(KEYS-set(want))),
            day(e['effective_public_day']),c.capture))
    return rules,rejected
