"""Read-only baseline probe and isolated, non-admitted fact_version staging."""
from __future__ import annotations
import ast,hashlib,json,re
from pathlib import Path
import duckdb
from .pit_facts import IFRS,DART,space,local
UPSTREAM_SHA='f45123318f139d07e647c513bbdd5609d9212c56daf37025072869bb749ecae5'
UPSTREAM_REF='7ea34130177e69105c0a6438f7f2fcf7a77d1615'
ITEM={'REVENUE':'ifrs-full_Revenue','OPERATING_PROFIT':'dart_OperatingIncomeLoss'}
SCOPES={'CONSOLIDATED':'CFS','SEPARATE':'OFS'}
def setup(p='upstream/build_store.py',*,hardened=True):
 p=Path(p);data=p.read_bytes()
 assert hashlib.sha256(data).hexdigest()==UPSTREAM_SHA,'M0 upstream digest mismatch'
 t=ast.parse(data)
 nodes={n.targets[0].id:n.value for n in t.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name)}
 key=ast.literal_eval(nodes['KEY'])
 # Interpret only the constant and f-string placeholder; do not execute the upstream program.
 sql=''.join(v.value if isinstance(v,ast.Constant) else key for v in nodes['VALUE_ASOF_SQL'].values)
 guard=ast.literal_eval(nodes['CURRENCY_GUARD_SQL'])
 cols=[v.value for v in nodes['FV_SCHEMA'].generators[0].iter.elts]
 cols.append('currency_hint')
 ext=next(n.value.args[0] for n in t.body if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Attribute)
     and isinstance(n.value.func.value,ast.Name) and n.value.func.value.id=='FV_SCHEMA' and n.value.func.attr=='update')
 types={'Int32':'INTEGER','Int8':'TINYINT','Int64':'BIGINT','Boolean':'BOOLEAN'}
 columns={c:'VARCHAR' for c in cols}|{k.value:types[v.attr] for k,v in zip(ext.keys,ext.values)}
 con=duckdb.connect(':memory:')
 hold_constraint=", CHECK (source IS DISTINCT FROM 'g5c_xbrl_research' OR (pit_eligible IS FALSE AND use_restriction IS NOT DISTINCT FROM 'G5C_RESEARCH_ONLY'))" if hardened else ""
 con.execute("CREATE TABLE fact_version("+','.join(f'{c} {typ}' for c,typ in columns.items())+hold_constraint+")")
 con.execute("""CREATE TABLE filing(corp_code VARCHAR, period_end VARCHAR, filed_date VARCHAR, rcept_no VARCHAR, value_bearing BOOLEAN, publication_verified BOOLEAN)""")
 con.execute(sql)
 gate_constraint=",CHECK (approval IS FALSE)" if hardened else ""
 con.execute("""CREATE TABLE g5c_case_gate(corp_key VARCHAR,period_end VARCHAR,query_date VARCHAR,rcept_no VARCHAR,status VARCHAR,approval BOOLEAN,PRIMARY KEY(corp_key,period_end,query_date)"""+gate_constraint+")")
 con.execute("""CREATE MACRO g5c_research_asof(c,p,t) AS TABLE
 SELECT g.status,g.rcept_no,f.scope,f.item_std,f.value,f.currency,f.source_ref,g.approval
 FROM g5c_case_gate AS g LEFT JOIN fact_version f ON
 g.status='FACTS_REPLAYED_RESEARCH' AND f.corp_key=g.corp_key AND f.period_end=g.period_end AND f.rcept_no=g.rcept_no
 AND f.source='g5c_xbrl_research' AND NOT f.pit_eligible AND f.use_restriction='G5C_RESEARCH_ONLY'
 WHERE g.corp_key=c AND g.period_end=p AND g.query_date=t AND g.approval IS FALSE""")
 return con,guard,columns
def staged_row(e,f,orig,cols):
 assert e['approval'] is False and f['currency']=='KRW' and f['amount_unit']=='won'
 assert f['entity_id']==e['corp_code'] and f['period_end'][:7].replace('-','.')==e['period']
 assert f['scope'] in SCOPES
 # Keep exact approved v0.6 item mappings; do not map IFRS alias to Revenue implicitly.
 qname=f['concept_qname']; symbol=local(qname);ns=space(qname);item=ITEM.get(f['fact'])
 if not ((f['fact']=='REVENUE' and symbol=='Revenue' and IFRS.fullmatch(ns)) or
         (f['fact']=='OPERATING_PROFIT' and symbol=='OperatingIncomeLoss' and DART.fullmatch(ns))):return None
 for h in ('sha256','instance_sha256','source_asset_sha256','source_list_sha256'):assert re.fullmatch('[0-9a-f]{64}',e[h]),h
 source_ref=json.dumps({k:e[k] for k in ('source_document','source_list_path','source_list_sha256','source_zip_path','source_asset','source_asset_sha256','sha256','instance_name','instance_sha256','available_from_kst')}|
 {'context_id':f['context_id'],'concept_qname':f['concept_qname'],'unit_id':f['unit_id'],'decimals':f['decimals'],'policy':'RESEARCH_ONLY_EXPLICIT_XBRL_UNIT_NOT_FSHIST'},ensure_ascii=False,sort_keys=True)
 x=dict(source='g5c_xbrl_research',corp_key=e['corp_code'],corp_code=e['corp_code'],stock_code=None,period_end=f['period_end'],scope=SCOPES[f['scope']],statement_raw='IS',item_code=item,item_std=item,value_kind='cur_cum',currency='KRW',unit='KRW_base_unit',currency_basis='xbrl.unit.measure',rcept_no=e['receipt'],original_rcept_no=orig,published_at=e['publication_date_kst'],available_at=e['publication_date_kst'],grade='U',grade_reason='G5C_NOT_ADMITTED',use_restriction='G5C_RESEARCH_ONLY',source_ref=source_ref,ingested_at=e['archived_fetch_utc'],transform_version='g5c-stage2-research',period_length_basis='DIRECT_SOURCE_PERIOD',fiscal_year=int(e['period'][:4]),fiscal_q=4,value=f['value_won'],pit_eligible=False)
 return [x.get(k) for k in cols]
