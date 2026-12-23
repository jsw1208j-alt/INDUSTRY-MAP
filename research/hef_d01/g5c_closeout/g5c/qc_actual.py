"""Actual archive balance witnesses and frozen M0 app functions, bounded pilot."""
from __future__ import annotations
from hashlib import sha256
from collections import defaultdict
from pathlib import Path
from decimal import Decimal
from . import exact_unit as x
from .bridge import setup
from .currency_contract import insert_facts
import pit_flags

class ArrowCompatibility:
 """Only bridges DuckDB 1.4.4 arrow method spelling; delegates all SQL and registration."""
 def __init__(self,db):self.db=db
 def __getattr__(self,k):return getattr(self.db,k)
 def execute(self,*a,**k):self.db.execute(*a,**k);return self
 def to_arrow_table(self):return self.db.fetch_arrow_table()

BI={'Assets','Liabilities','Equity'}
def scalar(f,env,p,end,corp):
 c=x.uniq(p,'context',f.attrib['contextRef'])
 parts=x.context_parts(c)
 if parts is None:return None
 entity,period,scenario,_=parts
 if not x.child_tags(period,['instant']) or x.txt(period[0])!=end:return None
 if len(scenario)!=1 or scenario[0].tag!=x.tag(x.XBD,'explicitMember'):return None
 rel=scenario[0]
 a,axis=x.qexpand(rel,rel.get('dimension',''),env); b,scope=x.qexpand(rel,x.txt(rel),env)
 if a!=b or not x.IFRS.fullmatch(a) or axis!='ConsolidatedAndSeparateFinancialStatementsAxis' or scope not in ('ConsolidatedMember','SeparateMember'):return None
 assert entity[0].attrib=={'scheme':x.DART_CIK} and x.txt(entity[0])==corp
 assert set(f.attrib)<={'id','contextRef','unitRef','decimals'} and not len(f)
 assert x.PREC.fullmatch(f.get('decimals',''))
 u=x.uniq(p,'unit',f.attrib['unitRef']); assert x.child_tags(u,['measure']) and not x.txt(u)
 item=u[0]; assert not item.attrib and not len(item) and not (item.tail or '').strip(x.XML_SPACE)
 assert x.qexpand(item,x.txt(item),env)==(x.ISO4217,'KRW')
 a=x.txt(f); assert x.DEC.fullmatch(a)
 n=Decimal(a);assert n==n.to_integral_value() and x.MIN_I64<=n<=x.MAX_I64
 return ('CFS' if scope=='ConsolidatedMember' else 'OFS',int(n),f.get('contextRef'),f.get('unitRef'),f.get('decimals'))
def balance_rows(instance,source):
 assert sha256(instance).hexdigest()==source['instance_sha256']
 p,env=x.parse_scoped(instance)
 end=source['period_end']; corp=source['entity_id'];rec=source['receipt'];out={}
 for f in p:
  if not f.tag.startswith('{'):continue
  ns,name=f.tag[1:].split('}',1)
  if not (x.IFRS.fullmatch(ns) and name in BI) or 'contextRef' not in f.attrib:continue
  r=scalar(f,env,p,end,corp)
  if r is None:continue
  scope,val,ctx,uid,dec=r
  k=(scope,name);assert k not in out,('duplicate balance fact',k)
  out[k]={'corp_key':corp,'period_end':end,'scope':scope,'item_std':'ifrs-full_'+name,'value_kind':'cur_balance','currency':'KRW','unit':'KRW_base_unit','pit_eligible':True,'rcept_no':rec,'available_at':rec[:4]+'-'+rec[4:6]+'-'+rec[6:8],'value':val,'context_id':ctx,'unit_id':uid,'decimals':dec,'qname':f.tag,'instance_sha256':source['instance_sha256']}
 assert len(out)==6,(corp,rec)
 for scope in ['CFS','OFS']:
  a,l,e=[out[(scope,k)]['value'] for k in ('Assets','Liabilities','Equity')]
  assert a-l-e==0,(corp,rec,scope,a,l,e)
 return list(out.values())
def native_qc(facts, mutate=False):
 db,_,cols=setup()
 xs=[dict(r) for r in facts]
 if mutate:
  i=next(i for i,r in enumerate(xs) if r['corp_key']=='00413046' and r['scope']=='CFS' and r['item_std']=='ifrs-full_Assets')
  xs[i]['value']+=100_000_000_000
 insert_facts(db,cols,([r.get(k) for k in cols] for r in xs))
 n=pit_flags.build(db if hasattr(db,"to_arrow_table") else ArrowCompatibility(db))
 rows=db.execute('SELECT * FROM pit_flag_history ORDER BY ALL').fetchall()
 cols2=[d[0] for d in db.description]
 result=[dict(zip(cols2,row)) for row in rows];assert len(result)==n
 db.close();return result
