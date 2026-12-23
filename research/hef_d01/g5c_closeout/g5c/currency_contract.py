"""R3 candidate SQL over native frozen M0 shapes; no deployment path."""
from __future__ import annotations
import ast,hashlib,json
from pathlib import Path
import duckdb
from .bridge import setup,SCOPES,ITEM,UPSTREAM_SHA
SOURCE='g5c_xbrl_unit_verified'
BASIS='xbrl.iso4217.explicit'
RESTRICTION='G5C_R3_CANDIDATE_ONLY'
KEY=['corp_key','period_end','scope','item_std','value_kind','currency','unit']
CANDIDATE_ITEMS=("'ifrs-full_Revenue','dart_OperatingIncomeLoss'")
SIDE_FIELDS=['corp_key','period_end','scope','item_std','value_kind','currency','unit','rcept_no','published_at','available_at','value','ingested_at','original_rcept_no','source_ref']
def contract():
 # Real columns, test instance, frozen macro kept under legacy name for comparison.
 con,legacy_guard,cols=setup()
 con.execute('CREATE TABLE xbrl_enrolled (corp_key VARCHAR, period_end VARCHAR, PRIMARY KEY(corp_key,period_end))')
 con.execute("""CREATE TABLE xbrl_pit_decision(
 corp_key VARCHAR, period_end VARCHAR, cutoff VARCHAR, status VARCHAR, receipt VARCHAR, approval BOOLEAN CHECK(approval IS FALSE),
 PRIMARY KEY(corp_key,period_end,cutoff))
 """)
 con.execute("""CREATE TABLE xbrl_verification(
 corp_key VARCHAR, period_end VARCHAR, scope VARCHAR, item_std VARCHAR, value_kind VARCHAR, currency VARCHAR, unit VARCHAR,
 rcept_no VARCHAR, published_at VARCHAR, available_at VARCHAR, value BIGINT, ingested_at VARCHAR, original_rcept_no VARCHAR,
 source_ref VARCHAR, approval BOOLEAN CHECK(approval IS FALSE),
 PRIMARY KEY(corp_key,period_end,scope,item_std,value_kind,currency,unit,rcept_no))
 """)
 # Route only the two formally mapped metrics through the XBRL consumer.
 routed=f"""f.scope IN ('CFS','OFS') AND f.value_kind='cur_cum' AND f.item_std IN ({CANDIDATE_ITEMS})
 AND EXISTS (SELECT 1 FROM xbrl_enrolled n WHERE n.corp_key=f.corp_key AND n.period_end=f.period_end)"""
 match=' AND '.join(f'v.{k} IS NOT DISTINCT FROM f.{k}' for k in SIDE_FIELDS)
 eligible=f"""f.source='{SOURCE}' AND f.pit_eligible IS TRUE AND f.use_restriction='{RESTRICTION}'
 AND f.currency_basis='{BASIS}' AND f.currency='KRW' AND f.unit='KRW_base_unit'
 AND f.corp_code=f.corp_key AND f.stock_code IS NULL AND f.grade='G5C_R3_CANDIDATE'
 AND f.available_at=f.published_at AND f.available_at IS NOT NULL AND try_cast(f.published_at AS DATE) IS NOT NULL
 AND regexp_full_match(f.rcept_no,'[0-9]{{14}}') AND replace(f.published_at,'-','')=left(f.rcept_no,8)
 AND f.original_rcept_no IS NOT NULL AND f.ingested_at IS NOT NULL
 AND f.value IS NOT NULL AND ({routed}) AND EXISTS (SELECT 1 FROM xbrl_verification v WHERE v.approval IS FALSE AND {match})"""
 # No fall-through for unknown sources masquerading as a candidate.
 legacy_ok=f"""f.source IS DISTINCT FROM '{SOURCE}' AND f.pit_eligible IS TRUE AND f.currency IS NOT NULL AND f.currency_basis='fshist.cur'"""
 con.execute(f"""CREATE VIEW r3_eligible_xbrl AS SELECT * FROM fact_version f WHERE ({eligible})""")
 con.execute("""CREATE VIEW r3_complete_xbrl AS
 SELECT corp_key,period_end,rcept_no,max(available_at) AS last_available FROM r3_eligible_xbrl GROUP BY corp_key,period_end,rcept_no
 HAVING count(*)=4 AND count(DISTINCT (scope,item_std))=4 AND count(DISTINCT available_at)=1""")
 con.execute(f"""CREATE VIEW r3_invalid_eligibility AS SELECT * FROM fact_version f
 WHERE f.pit_eligible IS TRUE AND coalesce((({eligible}) OR ({legacy_ok})),FALSE) IS FALSE""")
 upstream=Path('upstream/build_store.py').read_bytes();assert hashlib.sha256(upstream).hexdigest()==UPSTREAM_SHA
 t=ast.parse(upstream);n=next(n for n in t.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='VALUE_ASOF_SQL')
 sql=''.join(x.value if isinstance(x,ast.Constant) else ', '.join(KEY) for x in n.value.values)
 # Preserve all original tie-break/withdrawal semantics for legacy rows. This filter is equivalent
 # for rows that satisfy the preexisting independent currency guard.
 assert sql.count('FROM fact_version WHERE pit_eligible')==1
 qualified=sql.replace('MACRO value_asof(t)','MACRO r3_legacy_asof(t)').replace('FROM fact_version WHERE pit_eligible',f"FROM fact_version f WHERE ({legacy_ok})")
 con.execute(qualified)
 gs=', '.join('f.'+k for k in KEY)
 con.execute(f"""CREATE MACRO r3_decision(c,p,t) AS TABLE
 SELECT n.corp_key,n.period_end,
 CASE WHEN NOT coalesce(regexp_full_match(CAST(t AS VARCHAR),'[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}') AND try_cast(t AS DATE) IS NOT NULL,FALSE) THEN 'INVALID_KST_DATE_CUTOFF'
 WHEN d.status='VERIFIED_XBRL_FACTS' AND NOT EXISTS
      (SELECT 1 FROM r3_complete_xbrl x WHERE x.corp_key=n.corp_key AND x.period_end=n.period_end AND x.rcept_no=d.receipt AND x.last_available < CAST(t AS VARCHAR))
      THEN 'FACT_EVIDENCE_MISMATCH' ELSE coalesce(d.status,'PIT_GATE_UNVERIFIED') END AS status,d.receipt,false AS approval
 FROM xbrl_enrolled n LEFT JOIN xbrl_pit_decision d ON d.corp_key=n.corp_key AND d.period_end=n.period_end
 AND d.cutoff=CAST(t AS VARCHAR) AND d.approval IS FALSE WHERE n.corp_key=c AND n.period_end=p""")
 con.execute(f"""CREATE MACRO r3_value_asof(t) AS TABLE
 WITH x AS (
 SELECT {gs},min(f.available_at) AS available_at,
        CASE WHEN count(*)=1 THEN min(f.value) END AS value,
        CASE WHEN count(*)=1 THEN 'OK' ELSE 'CONFLICT' END AS status,
        list(DISTINCT f.grade) AS grades,list(DISTINCT f.rcept_no) AS rcepts,list(DISTINCT f.source) AS sources,
        min(f.published_at) AS latest_filed
 FROM r3_eligible_xbrl f JOIN xbrl_pit_decision d ON d.corp_key=f.corp_key AND d.period_end=f.period_end AND d.receipt=f.rcept_no
 WHERE d.cutoff=CAST(t AS VARCHAR) AND d.approval IS FALSE AND d.status='VERIFIED_XBRL_FACTS'
 AND EXISTS (SELECT 1 FROM r3_complete_xbrl v WHERE v.corp_key=f.corp_key AND v.period_end=f.period_end AND v.rcept_no=f.rcept_no AND v.last_available < CAST(t AS VARCHAR))
 AND regexp_full_match(CAST(t AS VARCHAR),'[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}') AND try_cast(t AS DATE) IS NOT NULL
 AND f.available_at < CAST(t AS VARCHAR) GROUP BY {gs}
 )
 SELECT * FROM r3_legacy_asof(t) f WHERE NOT ({routed})
 AND regexp_full_match(CAST(t AS VARCHAR),'[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}') AND try_cast(t AS DATE) IS NOT NULL
 UNION ALL SELECT * FROM x""")
 con.execute("CREATE OR REPLACE MACRO value_asof(t) AS TABLE SELECT * FROM r3_value_asof(t)")
 return con,cols
def insert_facts(con,cols,rows):
 rows=list(rows)
 if rows: con.executemany("INSERT INTO fact_version VALUES ("+','.join('?' for _ in cols)+")",rows)
def envelope(e,f,orig,a):
 # The independent verifier returned this only after parsing the exact archived instance.
 assert e['approval'] is False and f['value_won']==a.pin.amount_won and a.measure=='{http://www.xbrl.org/2003/iso4217}KRW'
 assert f['entity_id']==e['corp_code'] and f['period_end'][:7].replace('-','.')==e['period']
 assert f['scope'] in SCOPES and f['fact'] in ITEM and e['instance_sha256']==a.pin.instance_sha256
 assert (a.pin.entity,a.pin.start,a.pin.end,a.pin.scope,a.pin.concept,a.pin.context_id,a.pin.unit_id,a.pin.decimals)==tuple(f[k] for k in ('entity_id','period_start','period_end','scope','concept_qname','context_id','unit_id','decimals'))
 source_doc={k:e[k] for k in ('source_document','source_list_path','source_list_sha256','source_zip_path','source_asset','source_asset_sha256','sha256','instance_name','instance_sha256','available_from_kst')}
 source_ref=json.dumps(source_doc|{'context_id':f['context_id'],'unit_id':f['unit_id'],'concept_qname':f['concept_qname'],'decimals':f['decimals'],'verified_unit':a.measure,'unit_policy':a.policy,'amount_lexical':a.lexical_amount},ensure_ascii=False,sort_keys=True,separators=(',',':'))
 return dict(source=SOURCE,corp_key=e['corp_code'],corp_code=e['corp_code'],stock_code=None,period_end=f['period_end'],scope=SCOPES[f['scope']],statement_raw='IS',item_code=ITEM[f['fact']],item_std=ITEM[f['fact']],value_kind='cur_cum',currency='KRW',unit='KRW_base_unit',currency_basis=BASIS,rcept_no=e['receipt'],original_rcept_no=orig,published_at=e['publication_date_kst'],available_at=e['publication_date_kst'],grade='G5C_R3_CANDIDATE',use_restriction=RESTRICTION,source_ref=source_ref,ingested_at=e['archived_fetch_utc'],transform_version='g5c-stage3-research',period_length_basis='DIRECT_SOURCE_PERIOD',fiscal_year=int(e['period'][:4]),fiscal_q=e.get('fiscal_q',4),value=a.pin.amount_won,pit_eligible=True)
def insert_attestation(con,row):
 con.execute('INSERT INTO xbrl_verification VALUES ('+','.join('?' for _ in range(len(SIDE_FIELDS)+1))+')',[row[k] for k in SIDE_FIELDS]+[False])
