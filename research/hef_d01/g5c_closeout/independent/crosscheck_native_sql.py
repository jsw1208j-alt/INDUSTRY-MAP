"""Disposable native DuckDB cross-check of enrollment and date cutoffs (no real data)."""
import sys,hashlib,json
from pathlib import Path
m=Path(sys.argv[1]); deps=Path(sys.argv[2])
sys.path[:0]=[str(m),str(deps)]
import duckdb
from m0_bridge_r6 import install
c=duckdb.connect(':memory:')
c.execute('''CREATE TABLE fact_version(corp_key VARCHAR,corp_code VARCHAR,period_end VARCHAR,scope VARCHAR,item_std VARCHAR,value_kind VARCHAR,currency VARCHAR,unit VARCHAR,value BIGINT,source VARCHAR,rcept_no VARCHAR,source_ref VARCHAR,available_at VARCHAR,published_at VARCHAR,pit_eligible BOOLEAN,currency_basis VARCHAR,use_restriction VARCHAR,grade VARCHAR)''')
c.execute('''CREATE TABLE filing(corp_code VARCHAR,period_end VARCHAR,rcept_no VARCHAR,filed_date VARCHAR,publication_verified BOOLEAN)''')
c.execute("INSERT INTO filing VALUES('00000001','2023-12-31','20240401000001','2024-04-01',true)")
c.execute("INSERT INTO fact_version VALUES('00000001','00000001','2023-12-31','CFS','ebit','cur_cum','KRW','KRW_base_unit',91,'g5c_xbrl_unit_verified','20240401000001','ref','2024-04-01','2024-04-01',true,'xbrl.iso4217.explicit','G5C_R3_CANDIDATE_ONLY','R')")
c.execute("CREATE MACRO r3_legacy_asof(t) AS TABLE SELECT '00000001' as corp_key,'2023-12-31' as period_end,'CFS' as scope,'ebit' as item_std,'cur_cum' as value_kind,'KRW' as currency,'KRW_base_unit' as unit,'2024-03-30' as available_at,77::BIGINT as value,'OK' as status,['U'] as grades,['20240330000002'] as rcepts,['fshist'] as sources,'2024-03-30' as latest_filed")
install(c)
def run(t):return c.execute('SELECT value FROM value_asof(?) ORDER BY value',[t]).fetchall()
def seed(d):
    c.execute("INSERT INTO r6_decision VALUES('00000001','2023-12-31',?,'20240401000001','2024-04-01','RESEARCH_VALUE',1,false)",[d])
    c.execute("INSERT INTO r6_cells VALUES('00000001','2023-12-31',?,'CFS','ebit','cur_cum','KRW','KRW_base_unit',91,'g5c_xbrl_unit_verified','20240401000001','2024-04-01','ref')",[d])
valid='2024-04-02'
out={'clean_legacy_before_staging':run(valid)}
seed(valid)
out['no_enrollment']=run(valid)
out['past_legacy_when_only_future_orphan']=run('2024-03-31')
c.execute("INSERT INTO r6_enrolled VALUES('00000001','2023-12-31')")
out['explicit_enrollment_with_valid_source']=run(valid)
seed('garbage');out['malformed_caller_with_orphan_seed']=run('garbage')
seed('2024-04-01T12:00:00+09:00');out['non_date_cutoff_same_publication_day']=run('2024-04-01T12:00:00+09:00')
c.execute("UPDATE r6_decision SET head='20240401000002' WHERE cut=?",[valid])
out['wrong_pinned_head']=run(valid)
print(json.dumps({'approval':False,'duckdb':duckdb.__version__,'source_sha256':hashlib.sha256((m/'m0_bridge_r6.py').read_bytes()).hexdigest(),'results':out},indent=2))
