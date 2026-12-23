"""Run frozen strict and M1-facing SQL against explicit isolated controlled QC inputs."""
import ast
from pathlib import Path

def downstream(con):
 t=ast.parse(Path('upstream/build_store.py').read_bytes())
 needles=('CREATE MACRO strict_value_asof(t)','CREATE MACRO research_eligible_value_asof(t)')
 constants=[n.value for n in ast.walk(t) if isinstance(n,ast.Constant) and isinstance(n.value,str)]
 con.execute("CREATE TABLE control_entity_class(corp_code VARCHAR, holding_known_from VARCHAR, holding_from_period VARCHAR, revenue_comparability_status VARCHAR)")
 con.execute("CREATE MACRO entity_class_asof(t) AS TABLE SELECT * FROM control_entity_class")
 con.execute("CREATE TABLE pit_flag_history(corp_key VARCHAR,period_end VARCHAR,scope VARCHAR,currency VARCHAR,flagged_from VARCHAR,flagged_until VARCHAR)")
 for needle in needles:
  sql,=[q for q in constants if q.startswith(needle)]
  con.execute(sql)
 def count(m,t):
  return con.execute(f"SELECT count(*) FROM {m}(?) WHERE corp_key='00413046'",[t]).fetchone()[0]
 out={}
 def test(name,expected,m='strict_value_asof',t='2022-05-13'):
  n=count(m,t);assert n==expected,(name,n,expected);out[name]=n
 # No fabricated company classifications in the observed archive run.
 test('no_entity_evidence_no_strict_output',0)
 # Controlled inputs below are synthetic and rolled back. These are not real holding/quality classifications.
 con.execute('BEGIN')
 try:
  con.execute("INSERT INTO control_entity_class VALUES ('00413046',NULL,NULL,'UNCONFIRMED')")
  test('known_entity_strict',4)
  test('unconfirmed_revenue_withheld_from_m1',2,'research_eligible_value_asof')
  con.execute("UPDATE control_entity_class SET revenue_comparability_status='CONFIRMED_OPERATING'")
  test('confirmed_operating_control_m1',4,'research_eligible_value_asof')
  con.execute("INSERT INTO pit_flag_history VALUES ('00413046','2019-12-31','*','KRW','2022-05-13',NULL)")
  test('future_or_same_day_flag_does_not_block',4)
  con.execute("UPDATE pit_flag_history SET flagged_from='2022-05-12'")
  test('active_flag_blocks_all',0)
  con.execute('DELETE FROM pit_flag_history')
  con.execute("UPDATE control_entity_class SET holding_known_from='2022-05-12',holding_from_period='2019-12-31'")
  test('holding_rule_removes_revenue',2)
 finally:
  con.execute('ROLLBACK')
 test('control_state_rolled_back',0,'research_eligible_value_asof')
 return out
