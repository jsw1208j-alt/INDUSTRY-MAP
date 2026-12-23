"""Read-only check of delivered R6 materializer. Separate from independent oracle."""
import sys,json,hashlib
from dataclasses import fields,replace
from pathlib import Path
from datetime import date,datetime
p=Path(sys.argv[1]).resolve();sys.path.insert(0,str(p))
from replay_versions import Filing,Rule,KST,PUBLIC,replay
F=('00000001','11011','2023.12'); keys={'ebit','revenue'}
DS=[date(2024,3,29),date(2024,3,30),date(2024,3,31),date(2024,4,1)]
def fl(j,role):
    return Filing(DS[j].strftime('%Y%m%d')+f'{j+1:06}',DS[j],F,role,str(j+1)*64)
o,a,b,w=(fl(i,'ORIGINAL' if i==0 else 'WITHDRAWAL' if i==3 else 'AMENDMENT') for i in range(4))
def rule(row,prev,kind,vals=(),carry=(),restore=None,target=None):
    supported={f.name for f in fields(Rule)}
    opt={k:v for k,v in {'restore_digest':restore.digest if restore else None,'target_digest':target.digest if target else None}.items() if k in supported}
    return Rule(row.n,row.digest,F,() if prev is None else ((prev.n,prev.digest),),kind,vals,carry,row.day,restore=restore.n if restore else None,target=target.n if target else None,**opt)
r0=rule(o,None,'FULL',(('ebit',2),('revenue',10)))
r1=rule(a,o,'PARTIAL',(('ebit',3),),('revenue',))
r2=rule(b,a,'PARTIAL',(('revenue',20),),('ebit',))
T=datetime(2024,4,2,tzinfo=KST)
results={}
for l,rows,rs in [('valid_before_withdrawal',[o,a,b],[r0,r1,r2]),('explicit_immediate_predecessor',[o,a,b,w],[r0,r1,r2,rule(w,b,'RESTORE',restore=a,target=b)]),('non_immediate_grandparent_restore',[o,a,b,w],[r0,r1,r2,rule(w,b,'RESTORE',restore=o,target=b)]),('original_withdrawal_after_one_amendment',[o,a,w],[r0,r1,rule(w,a,'CLOSE',target=o)])]:
    results[l]=replay(rows,rs,family=F,keys=keys,t=T,mode=PUBLIC)
if 'restore_digest' in {i.name for i in fields(Rule)}:
    bad=replace(rule(w,b,'RESTORE',restore=a,target=b),restore_digest='f'*64)
    results['explicit_immediate_predecessor_wrong_hash']=replay([o,a,b,w],[r0,r1,r2,bad],family=F,keys=keys,t=T,mode=PUBLIC)
    assert results['explicit_immediate_predecessor']['cells']=={'ebit':[3,a.n],'revenue':[10,o.n]}
    assert results['non_immediate_grandparent_restore']['status']=='WITHDRAWAL_EFFECT_UNVERIFIED'
    assert results['explicit_immediate_predecessor_wrong_hash']['status']=='WITHDRAWAL_EFFECT_UNVERIFIED'
    assert results['original_withdrawal_after_one_amendment']['status']=='ORIGINAL_WITHDRAWN'
print(json.dumps({'source_sha256':hashlib.sha256((p/'replay_versions.py').read_bytes()).hexdigest(),'expected_rule':'General RESTORE previous effective not any earlier; verified original withdrawal closes whole family. A HOLD yields no values but may not implement closed lineage effect.', 'results':results},ensure_ascii=False,indent=2))
