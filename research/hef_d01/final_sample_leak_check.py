"""HEF-D01 최종 표본 누수 검증 (G5A-FINAL-001 의무 7 → G5A-REAUDIT-FIX-001 의무 6 으로 재정의). DART 호출 없음, 읽기 전용.

두 표본을 따로 검사한다.
  PIT 표본  strict_listed_value_asof(t)     시점 t 에 알 수 있던 정보만으로 만든 표본. 누수 = t 에 알 수 없던 정보가 들어갔거나, t 에 알 수 있던 격리가 빠짐.
  QC  표본  qc_strict_listed_value_asof(t)  PIT 표본에 사후 원장(회계·범위·단위·크기·식별 미확정)을 더한 표본. 연구 표본 정리용. 누수 = 원장 대상이 남음.
항목마다 정의·대상·건수 0 의 뜻을 DEFINITIONS 에 적는다. 결과가 0이어야 하는 키는 leak_ 로 시작하고 하나라도 0이 아니면 종료 코드 3.
추가 항목(REAUDIT-FIX-001)
  leak_sample_selection_diff   t 이후 공시를 모두 뺀 저장소(격리 이력도 다시 계산)에서 만든 t 시점 표본과 전체 저장소의 t 시점 표본의 차이(대칭차 행 수). 표본 선택이 미래에 의존하면 0이 아니다.
  leak_source_currency_inherited  표본의 값이 원천(fshist.cur)에서 확인되지 않은 통화(이어받은·추정·미확인)에 의존하는 행 수, 그리고 저장소 전체 pit_eligible 값 중 같은 조건 행 수.
추가 항목(CLOSEOUT-002)
  leak_e2e_prefix_diff  원천(공시 목록·API 값·XBRL·지주사 근거)을 t 로 자르고 build_store 부터 다시 만든 저장소의 t 시점 조회와 전체 저장소의
                        t 시점 조회의 행 차이(prefix_invariance.py). 판본 판정·지주사 알려진 날·시점 격리까지 다시 계산하므로
                        이미 판정된 fact_version 만 자르는 leak_sample_selection_diff 와 별개다. --sources 를 줄 때만 실행한다.
  leak_holding_revenue_known_asof  (재정의) 근거 기간 이후 매출이면서 근거 공시가 t 이전인 행. 근거 기간 이전 매출은 일반 기업 매출이라 대상이 아니다.
  leak_qc_holding_revenue / leak_qc_version_expost  사후 QC 표본에 지주사 근거 기간 이후 매출 / 사후 판본 모호 기간이 남은 행.
양성 대조(positive controls): 항목마다 위반을 일부러 넣은 표본에 같은 검사 SQL 을 돌려 건수가 0보다 크게 나오는지 확인한다. 못 잡는 항목이 있으면 '0 건'이 증거가 못 되므로 실패(종료 코드 3).
사용: final_sample_leak_check.py STORE OUT_JSON [ASOF ...] [--sources CODE WORK L2 M1 G3 G4 FV HOLD GUARDS KRX [LINK_LEDGER [ENTITY_LEDGER]]]
"""
import argparse
from collections import Counter
import json
import os
import sys
import tempfile

import duckdb

import entity_listing_evidence as elx
import pit_flags
import prefix_invariance

DEFAULT_ASOF = ["2017-06-30", "2020-12-31", "2023-12-31", "2026-12-07"]
# 의존 순서대로 다시 만든다 (DB-024: security_link_asof → filing_entities_asof, listed_corps_asof → strict_listed_value_asof)
MACROS = ("value_asof", "security_link_asof", "filing_entities_asof", "entity_listing_asof", "entity_class_asof", "strict_value_asof",
          "listed_asof", "listed_corps_asof", "listed_entities_asof", "strict_listed_value_asof")
SAME_KEY = """f.corp_key=s.corp_key AND f.period_end=s.period_end AND f.scope=s.scope AND f.item_std=s.item_std AND f.value_kind=s.value_kind
  AND f.currency IS NOT DISTINCT FROM s.currency AND f.unit IS NOT DISTINCT FROM s.unit AND f.available_at=s.available_at AND list_contains(s.rcepts, f.rcept_no)"""
ACTIVE = "f.flagged_from < '{t}' AND (f.flagged_until IS NULL OR f.flagged_until >= '{t}')"

# DB-024 후속: (나) 법인 상장 시장 근거 경로를 원천 표(entity_listing_observation·security_link)로 직접 다시 판정한다.
ENTITY_PATH = ("EXISTS (SELECT 1 FROM entity_listing_observation o WHERE o.corp_code = s.corp_key AND o.reject_reason IS NULL "
               "AND o.known_at < '{t}' AND date_diff('day', CAST(o.known_at AS DATE), DATE '{t}') <= " + str(elx.MAX_AGE_DAYS) + " "
               "AND o.market_class IN ('KOSPI','KOSDAQ') "
               "AND NOT EXISTS (SELECT 1 FROM entity_listing_observation o2 WHERE o2.corp_code = o.corp_code AND o2.reject_reason IS NULL "
               "AND o2.known_at < '{t}' AND o2.known_at >= o.known_at AND o2.market_class IS DISTINCT FROM o.market_class) "
               "AND NOT EXISTS (SELECT 1 FROM security_link l2 WHERE l2.corp_code = s.corp_key AND l2.known_at < '{t}'))")

# (키, 표본, 정의, SQL). SQL 의 {S} 는 검사 대상 표본 테이블, {t} 는 시점. 반환값이 0 이어야 한다.
PIT_ITEMS = [
    ("leak_future_available_at", "표본 값의 공시 가능 시점(available_at)이 t 이후(같은 날 포함)인 행", "SELECT count(*) FROM {S} s WHERE s.available_at >= '{t}'"),
    ("leak_future_rcept_date", "표본 값을 만든 접수번호의 접수일(앞 8자리)이 t 이후인 행", "SELECT count(*) FROM {S} s, unnest(s.rcepts) AS x(rc) WHERE substr(rc,1,8) >= replace('{t}','-','')"),
    ("leak_status_not_ok", "상태가 OK 가 아니거나(충돌·정정 미복원 차단) 값이 비어 있는 행", "SELECT count(*) FROM {S} s WHERE s.status <> 'OK' OR s.value IS NULL"),
    ("leak_u_grade", "판 근거 불확실(U) 등급이 들어 있는 행", "SELECT count(*) FROM {S} s, unnest(s.grades) AS x(g) WHERE g = 'U'"),
    ("leak_not_pit_eligible", "값을 만든 판이 저장소에서 pit_eligible=false 인 행", f"SELECT count(*) FROM {{S}} s JOIN fact_version f ON {SAME_KEY} WHERE NOT f.pit_eligible"),
    ("leak_source_currency_inherited", "값을 만든 판의 통화가 원천(currency_basis=fshist.cur)이 아니거나 통화가 비어 있거나 통화 관련 제한(CURRENCY_*)이 걸린 행",
     f"SELECT count(*) FROM {{S}} s JOIN fact_version f ON {SAME_KEY} WHERE f.currency IS NULL OR f.currency_basis IS DISTINCT FROM 'fshist.cur' OR f.use_restriction LIKE 'CURRENCY%'"),
    ("leak_pit_flag_active", "t 시점에 이미 알 수 있던 시점별 격리(pit_flag_history: 회계 불일치·단위 오류·크기 이상·범위 혼합)가 걸려 있는 키가 남은 행",
     "SELECT count(*) FROM {S} s JOIN pit_flag_history f ON f.corp_key=s.corp_key AND f.period_end=s.period_end AND (f.scope='*' OR f.scope=s.scope) AND (f.currency='*' OR f.currency=s.currency) AND " + ACTIVE),
    ("leak_holding_revenue_known_asof", "지주사 근거 기간 이후(period_end >= holding_from_period) 매출이면서 근거 공시가 t 이전(holding_known_from < t)인 행",
     "SELECT count(*) FROM {S} s JOIN entity e ON coalesce(e.corp_code_561, e.corp_code)=s.corp_key WHERE s.item_std='ifrs-full_Revenue' AND e.holding_known_from IS NOT NULL AND e.holding_known_from < '{t}' AND s.period_end >= e.holding_from_period"),
    ("leak_not_listed_asof", "t 시점 상장 근거가 없는 법인의 행. 근거 = (가) t 시점에 근거가 있는(known_at < t, 효력 구간 안) 연결 증권 중 t 시점 KRX 상장 구간 안의 것, "
     "또는 (나) t 이전에 알려진 증권 연결 근거가 하나도 없는 법인에 한해 known_at < t·나이 " + str(elx.MAX_AGE_DAYS) + "일 이하·거절 없음인 가장 최근 상장 시장 관찰이 KOSPI·KOSDAQ 이고 "
     "그 날 이후(같은 날 포함) 다른 구분의 관찰이 없음 (원천 표 직접 대조, 조회 매크로 미사용)",
     "SELECT count(*) FROM {S} s WHERE NOT EXISTS (SELECT 1 FROM security_link l JOIN krx_listing k ON k.stock_code = l.stock_code "
     "WHERE l.corp_code = s.corp_key AND l.known_at < '{t}' AND l.valid_from <= '{t}' AND (l.valid_to IS NULL OR l.valid_to > '{t}') "
     "AND k.start_date <= '{t}' AND (k.end_date IS NULL OR k.end_date > '{t}')) AND NOT " + ENTITY_PATH),
    ("leak_link_not_known_asof", "DB-024: 표본 행에 붙은 종목코드의 법인-종목코드 연결 근거가 t 이전에 알려지지 않았거나 효력 구간 밖인 행(현재 스냅샷 소급 차단), "
     "또는 종목코드가 비었는데 (나) 법인 상장 시장 근거로 들어온 것이 아닌 행",
     "SELECT count(*) FROM {S} s WHERE (s.stock_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM security_link l WHERE l.corp_code = s.corp_key "
     "AND l.stock_code = s.stock_code AND l.known_at < '{t}' AND l.valid_from <= '{t}' AND (l.valid_to IS NULL OR l.valid_to > '{t}'))) "
     "OR (s.stock_code IS NULL AND NOT " + ENTITY_PATH + ")"),
]
QC_ITEMS = [
    ("leak_qc_accounting", "사후 회계 불일치 원장(범위·기간·통화 일치) 대상이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_accounting a ON a.stock_code=s.stock_code AND a.scope=s.scope AND a.period_end=s.period_end AND a.currency=s.currency"),
    ("leak_qc_scope_mixed", "사후 범위 혼합 원장 대상 기간이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_scope_mixed m ON m.stock_code=s.stock_code AND m.period_end=s.period_end"),
    ("leak_qc_unit_scan", "사후 단위 오류 원장(범위·통화 일치) 대상이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_unit_scan u ON u.stock_code=s.stock_code AND u.period_end=s.period_end AND u.scope=s.scope AND u.currency=s.currency"),
    ("leak_qc_magnitude_report", "크기 이상 보고서 원장 대상이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s JOIN q_magnitude_report g ON g.stock_code=s.stock_code AND g.period_end=s.period_end"),
    ("leak_qc_identity_open", "법인 동일성 미확정(IDENTITY_OPEN) 종목이 QC 표본에 남은 행", "SELECT count(*) FROM {S} s WHERE s.stock_code IN (SELECT stock_code FROM q_identity_open)"),
    ("leak_qc_holding_revenue", "지주사 근거 기간 이후 매출(공시 시점 무관, 사후 판정)이 QC 표본에 남은 행",
     "SELECT count(*) FROM {S} s JOIN entity e ON coalesce(e.corp_code_561, e.corp_code)=s.corp_key WHERE s.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL AND s.period_end >= e.holding_from_period"),
    ("leak_qc_version_expost", "전체 이력으로 보면 판본이 모호한(미확인 태그·복수 원공시) 기간이 QC 표본에 남은 행",
     "SELECT count(*) FROM {S} s JOIN q_version_expost x ON x.corp_key=s.corp_key AND x.period_end=s.period_end"),
]
DEFINITIONS = {k: d for k, d, _ in PIT_ITEMS + QC_ITEMS}
DEFINITIONS["leak_sample_selection_diff"] = "t 이후 공시를 뺀 저장소(격리 이력 재계산)에서 만든 t 시점 표본과 전체 저장소 표본의 다중집합 대칭차 행 수"
DEFINITIONS["leak_e2e_prefix_diff"] = "원천을 t 로 잘라 build_store 부터 다시 만든 저장소와 전체 저장소의 t 시점 조회(value_asof·strict·strict_listed·entity_class) 행 차이"
# 후속 스냅샷 대체로 닫힌 연결이 t 시점에 이미 닫혀 있다면, 닫은 관찰이 t 이전에 알려져 있어야 한다(관찰 당일 경계 누수 방지).
SUPERSEDE_SQL = ("SELECT count(*) FROM security_link r WHERE r.valid_to_basis = 'SUPERSEDED_BY_LATER_SNAPSHOT' "
                 "AND r.known_at < '{t}' AND r.valid_from <= '{t}' AND r.valid_to <= '{t}' "
                 "AND NOT EXISTS (SELECT 1 FROM security_link o WHERE o.evidence_type = 'CURRENT_SNAPSHOT' AND o.known_at < '{t}' "
                 "AND o.known_at > r.valid_from AND o.known_at < r.valid_to "
                 "AND ((o.corp_code = r.corp_code AND o.security_role = r.security_role AND o.stock_code <> r.stock_code) "
                 "OR (o.stock_code = r.stock_code AND o.corp_code <> r.corp_code)))")
DEFINITIONS["leak_link_closed_before_superseder_known"] = ("저장소 전체에서 후속 스냅샷 대체(SUPERSEDED_BY_LATER_SNAPSHOT)로 t 이전(같은 날 포함)에 효력이 끝난 연결 중, "
                                                         "그 연결을 닫을 수 있는 후속 관찰이 t 이전(known_at < t)에 하나도 알려지지 않은 행 수")
DEFINITIONS["leak_currency_basis_global"] = "저장소 전체에서 pit_eligible 인데 통화 근거가 원천(fshist.cur)이 아니거나 통화가 비어 있는 값 행 수"
COLS = ("corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at, value, status, grades, rcepts, sources, latest_filed, stock_code")
KEY_COLS = "corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at, value, status"


def count(con, sql, S, t):
    return con.execute(sql.format(S=S, t=t)).fetchone()[0]


def make_sample(con, name, macro, t):
    if macro.startswith("qc_"):
        # 사후 QC 표본: 현재 연결(entity) 의 종목코드를 붙인다(사후 원장이 종목코드 키라서). 시점 정보가 아니다.
        con.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS SELECT v.*, en.stock_code FROM {macro}('{t}') v JOIN entity en ON coalesce(en.corp_code_561, en.corp_code)=v.corp_key")
    else:
        # DB-024: PIT 표본의 종목코드는 t 시점에 근거가 있는 연결(filing_entities_asof)에서만 가져온다. 현재 스냅샷으로 과거를 채우지 않는다.
        con.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS SELECT v.*, en.stock_code FROM {macro}('{t}') v JOIN filing_entities_asof('{t}') en ON en.corp_code=v.corp_key")


def sample_keys(con, macro, t):
    return sorted(tuple(r) for r in con.execute(f"SELECT {KEY_COLS} FROM {macro}('{t}')").fetchall())


def selection_diff(a, b):
    """두 표본(키 목록)의 행 다중집합 대칭차 행 수 (중복 행 차이 포함, IA-004-04)."""
    ca, cb = Counter(a), Counter(b)
    return sum((ca - cb).values()) + sum((cb - ca).values())


def _build_truncated_con(store, t):
    full = duckdb.connect(store, read_only=True)
    defs = {n: full.execute("SELECT macro_definition FROM duckdb_functions() WHERE function_name=? AND function_type='table_macro'", [n]).fetchone()[0] for n in MACROS}
    full.close()
    tc = duckdb.connect()
    tc.execute("SET memory_limit='4GB'")
    tc.execute("SET threads=2")
    tc.execute("SET preserve_insertion_order=false")
    tc.execute("SET temp_directory='/tmp/hef_leak_trunc'")
    tc.execute(f"ATTACH '{store}' AS src_store (READ_ONLY)")
    for tb in ("entity", "krx_listing", "krx_identity", "legal_observation", "holding_by_corp"):
        tc.execute(f"CREATE TABLE {tb} AS SELECT * FROM src_store.{tb}")
    # DB-024 후속: t 이후에 알려진 법인 상장 시장 관찰은 절단 저장소에 없다
    tc.execute(f"CREATE TABLE entity_listing_observation AS SELECT * FROM src_store.entity_listing_observation WHERE known_at < '{t}'")
    # DB-024: t 이후에 알려진 연결 근거는 절단 저장소에 없다
    tc.execute(f"CREATE TABLE security_link AS SELECT * FROM src_store.security_link WHERE known_at < '{t}'")
    tc.execute(f"CREATE TABLE fact_version AS SELECT * FROM src_store.fact_version WHERE available_at IS NULL OR available_at < '{t}'")
    tc.execute(f"CREATE TABLE filing AS SELECT * FROM src_store.filing WHERE filed_date < '{t}'")
    tc.execute("DETACH src_store")
    pit_flags.build(tc)
    for n in MACROS:
        tc.execute(f"CREATE MACRO {n}(t) AS TABLE {defs[n]}")
    return tc


def truncated_keys(store, t, tmp_dir=None):
    """t 이후 공시를 모두 뺀 저장소를 메모리에 다시 만들어 t 시점 PIT 표본 키를 돌려준다. 격리 이력도 잘린 데이터로 다시 계산한다."""
    tc = _build_truncated_con(store, t)
    keys = sample_keys(tc, "strict_listed_value_asof", t)
    tc.close()
    return keys


def selection_diff_vs_truncated(con, store, t):
    """DuckDB EXCEPT ALL 다중집합 대칭차로 전체 저장소 vs t 절단 저장소 PIT 표본 차이를 계산한다 (IA-004-04, IA-004-07)."""
    with tempfile.TemporaryDirectory(prefix="hef_sel_") as td:
        pf = os.path.join(td, "full.parquet")
        pt = os.path.join(td, "trunc.parquet")
        con.execute(f"COPY (SELECT {KEY_COLS} FROM strict_listed_value_asof('{t}')) TO '{pf}' (FORMAT parquet)")
        tc = _build_truncated_con(store, t)
        tc.execute(f"COPY (SELECT {KEY_COLS} FROM strict_listed_value_asof('{t}')) TO '{pt}' (FORMAT parquet)")
        oa = tc.execute(f"SELECT count(*) FROM (SELECT * FROM read_parquet('{pf}') EXCEPT ALL SELECT * FROM read_parquet('{pt}'))").fetchone()[0]
        ob = tc.execute(f"SELECT count(*) FROM (SELECT * FROM read_parquet('{pt}') EXCEPT ALL SELECT * FROM read_parquet('{pf}'))").fetchone()[0]
        tc.close()
        return oa + ob


# ---- 양성 대조: 위반을 일부러 넣은 표본에서 같은 검사가 0 이상을 내는지 ----
def _base_row(con, t):
    r = con.execute(f"SELECT {COLS} FROM s LIMIT 1").fetchone()
    return dict(zip([c.strip() for c in COLS.split(",")], r)) if r else None


def _insert_ctrl(con, row):
    con.execute(f"CREATE OR REPLACE TEMP TABLE s_ctrl AS SELECT {COLS} FROM s LIMIT 0")
    cols = [c.strip() for c in COLS.split(",")]
    con.execute(f"INSERT INTO s_ctrl VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])


def _from_fv(con, where):
    r = con.execute(f"""SELECT f.corp_key, f.period_end, f.scope, f.item_std, f.value_kind, f.currency, f.unit, f.available_at, f.value, 'OK',
                               [f.grade], [f.rcept_no], [f.source], NULL, e.stock_code
                        FROM fact_version f JOIN entity e ON coalesce(e.corp_code_561, e.corp_code)=f.corp_key WHERE {where} LIMIT 1""").fetchone()
    return dict(zip([c.strip() for c in COLS.split(",")], r)) if r else None


def positive_controls(con, t):
    """항목별로 (감지 건수 또는 'SKIPPED:사유'). 감지 건수가 0 이면 그 항목의 0 건 결과는 증거가 아니다."""
    out = {}
    make_sample(con, "s", "strict_listed_value_asof", t)
    base = _base_row(con, t)
    if base is None:
        return {k: "SKIPPED:표본 비어 있음" for k, _, _ in PIT_ITEMS + QC_ITEMS}

    def run(key, sql, row, tt=t):
        if row is None:
            out[key] = "SKIPPED:대조에 쓸 원천 행 없음"
            return
        _insert_ctrl(con, row)
        out[key] = count(con, sql, "s_ctrl", tt)

    nxt = lambda d: con.execute(f"SELECT (DATE '{d}' + 1)::VARCHAR").fetchone()[0]
    sqls = {k: s for k, _, s in PIT_ITEMS + QC_ITEMS}
    run("leak_future_available_at", sqls["leak_future_available_at"], {**base, "available_at": t})
    run("leak_future_rcept_date", sqls["leak_future_rcept_date"], {**base, "rcepts": [t.replace("-", "") + "000001"]})
    run("leak_status_not_ok", sqls["leak_status_not_ok"], {**base, "status": "BLOCKED_AMENDMENT_NOT_RESTORED", "value": None})
    run("leak_u_grade", sqls["leak_u_grade"], {**base, "grades": ["U"]})
    run("leak_not_pit_eligible", sqls["leak_not_pit_eligible"], _from_fv(con, "NOT f.pit_eligible AND f.available_at IS NOT NULL AND f.rcept_no IS NOT NULL AND f.value IS NOT NULL"))
    run("leak_source_currency_inherited", sqls["leak_source_currency_inherited"], _from_fv(con, "f.currency_basis IS DISTINCT FROM 'fshist.cur' AND f.available_at IS NOT NULL AND f.rcept_no IS NOT NULL"))
    fl = con.execute("SELECT corp_key, period_end, scope, currency, flagged_from FROM pit_flag_history LIMIT 1").fetchone()
    if fl:
        tt = nxt(fl[4])
        run("leak_pit_flag_active", sqls["leak_pit_flag_active"],
            {**base, "corp_key": fl[0], "period_end": fl[1], "scope": base["scope"] if fl[2] == "*" else fl[2], "currency": base["currency"] if fl[3] == "*" else fl[3]}, tt)
    else:
        out["leak_pit_flag_active"] = "SKIPPED:pit_flag_history 비어 있음"
    hd = con.execute("SELECT coalesce(corp_code_561, corp_code), stock_code, holding_known_from, holding_from_period FROM entity WHERE holding_known_from IS NOT NULL ORDER BY stock_code LIMIT 1").fetchone()
    if hd:
        ctl = {**base, "corp_key": hd[0], "stock_code": hd[1], "item_std": "ifrs-full_Revenue", "period_end": hd[3]}
        run("leak_holding_revenue_known_asof", sqls["leak_holding_revenue_known_asof"], ctl, nxt(hd[2]))
        run("leak_qc_holding_revenue", sqls["leak_qc_holding_revenue"], ctl)
    else:
        # CLOSEOUT-006 1항: 실데이터에 1차 공시 해시로 확정된 holding_known_from 이 없으면 임시 entity 복사본으로 동일 SQL 대조 수행
        con.execute("CREATE OR REPLACE TEMP TABLE entity AS SELECT * FROM main.entity")
        con.execute("UPDATE temp.entity SET holding_from_period = ?, holding_known_from = ? WHERE coalesce(corp_code_561, corp_code) = ?",
                    [base["period_end"], "2016-01-01", base["corp_key"]])
        ctl = {**base, "item_std": "ifrs-full_Revenue"}
        run("leak_holding_revenue_known_asof", sqls["leak_holding_revenue_known_asof"], ctl, "2016-01-02")
        run("leak_qc_holding_revenue", sqls["leak_qc_holding_revenue"], ctl)
        con.execute("DROP TABLE temp.entity")
    vx = con.execute("SELECT corp_key, period_end FROM q_version_expost LIMIT 1").fetchone()
    if vx:
        run("leak_qc_version_expost", sqls["leak_qc_version_expost"], {**base, "corp_key": vx[0], "period_end": vx[1]})
    else:
        # 실데이터에 사후 판본 모호 기간이 없을 수 있다 → 원장에 임시 행을 넣은 대조 (임시 테이블, 저장소는 읽기 전용)
        con.execute("CREATE OR REPLACE TEMP TABLE q_version_expost AS SELECT ?::VARCHAR AS corp_key, ?::VARCHAR AS period_end, 'CONTROL' AS reason",
                    [base["corp_key"], base["period_end"]])
        run("leak_qc_version_expost", sqls["leak_qc_version_expost"], base)
        con.execute("DROP TABLE temp.q_version_expost")
    run("leak_not_listed_asof", sqls["leak_not_listed_asof"], {**base, "corp_key": "99999999"})
    run("leak_link_not_known_asof", sqls["leak_link_not_known_asof"], {**base, "stock_code": "999999"})
    out.update(entity_path_controls(con, base, t, sqls))
    out.update(supersede_controls(con, t))
    for key, tb, cols in (("leak_qc_accounting", "q_accounting", "stock_code, scope, period_end, currency"), ("leak_qc_scope_mixed", "q_scope_mixed", "stock_code, period_end"),
                          ("leak_qc_unit_scan", "q_unit_scan", "stock_code, scope, currency, period_end"), ("leak_qc_magnitude_report", "q_magnitude_report", "stock_code, period_end"),
                          ("leak_qc_identity_open", "q_identity_open", "stock_code")):
        r = con.execute(f"SELECT {cols} FROM {tb} LIMIT 1").fetchone()
        if not r:
            out[key] = "SKIPPED:원장 비어 있음"
            continue
        run(key, sqls[key], {**base, **dict(zip([c.strip() for c in cols.split(",")], r))})
    return out


def supersede_controls(con, t):
    """후속 스냅샷 대체 경계 대조: 가상 법인의 연결 r 을 t 에 닫고, 닫은 관찰 o 를 (양성) t 당일 / (음성) t 하루 전에 둔다.
    양성은 1건이 더 잡혀야 하고, 음성은 더 잡히면 안 된다."""
    d = lambda k: con.execute(f"SELECT (DATE '{t}' - INTERVAL {k} DAY)::DATE::VARCHAR").fetchone()[0]
    cols = [c[0] for c in con.execute("DESCRIBE main.security_link").fetchall()]
    base_n = con.execute(SUPERSEDE_SQL.format(t=t)).fetchone()[0]
    out = {}
    for name, ok in (("same_day", d(0)), ("negative_day_before", d(1))):
        con.execute("CREATE OR REPLACE TEMP TABLE security_link AS SELECT * FROM main.security_link")
        rows = [dict(corp_code="99999997", stock_code="999997", security_role="PRIMARY", valid_from=d(100), valid_to=t,
                     valid_to_basis="SUPERSEDED_BY_LATER_SNAPSHOT", known_at=d(100), evidence_type="CURRENT_SNAPSHOT", interval_conflict=False),
                dict(corp_code="99999997", stock_code="999996", security_role="PRIMARY", valid_from=ok, valid_to=None,
                     valid_to_basis=None, known_at=ok, evidence_type="CURRENT_SNAPSHOT", interval_conflict=False)]
        for rw in rows:
            con.execute(f"INSERT INTO temp.security_link VALUES ({','.join('?' * len(cols))})", [rw.get(c) for c in cols])
        n = con.execute(SUPERSEDE_SQL.format(t=t)).fetchone()[0] - base_n
        con.execute("DROP TABLE temp.security_link")
        if name.startswith("negative_"):
            out[f"supersede_{name}"] = 1 if n == 0 else 0
        else:
            out[f"leak_link_closed_before_superseder_known__{name}"] = n
    return out


def entity_path_controls(con, base, t, sqls):
    """DB-024 후속 양성 대조: 연결 근거가 없는 가상 법인에 상장 시장 관찰을 임시로 넣고, 종목코드 없는 표본 행이
    (1) 관찰이 t 당일이면 (2) 나이가 한도+1일이면 (3) 그 뒤 기타법인 관찰이 있으면 (4) 같은 날 다른 시장 관찰이 있으면 (5) 거절된 관찰이면
    두 검사(leak_not_listed_asof·leak_link_not_known_asof) 모두 1을 내는지 본다. 음성 대조(적법한 관찰)는 0이어야 하며, 0이 아니면 대조 실패로 기록한다."""
    d = lambda k: con.execute(f"SELECT (DATE '{t}' - INTERVAL {k} DAY)::DATE::VARCHAR").fetchone()[0]
    fake = "99999998"
    cases = {
        "same_day": [(d(0), "KOSPI", None)],
        "stale": [(d(elx.MAX_AGE_DAYS + 1), "KOSPI", None)],
        "later_other": [(d(30), "KOSDAQ", None), (d(10), "OTHER", None)],
        "same_day_conflict": [(d(10), "KOSPI", None), (d(10), "KOSDAQ", None)],
        "rejected": [(d(10), "KOSPI", "CORP_CODE_MISMATCH")],
        "negative_valid_edge": [(d(elx.MAX_AGE_DAYS), "KOSPI", None)],
        "negative_valid_relisted": [(d(50), "OTHER", None), (d(1), "KOSDAQ", None)],
    }
    out = {}
    cols = elx.LEDGER_COLS
    for name, obs in cases.items():
        con.execute("CREATE OR REPLACE TEMP TABLE entity_listing_observation AS SELECT * FROM main.entity_listing_observation")
        for i, (k, mc, rj) in enumerate(obs):
            row = {c: None for c in cols}
            row.update(corp_code=fake, market_class=mc, known_at=k, rcept_no=k.replace("-", "") + f"9{i:05d}",
                       evidence_type=elx.EVIDENCE_TYPE, reject_reason=rj)
            con.execute(f"INSERT INTO temp.entity_listing_observation VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
        _insert_ctrl(con, {**base, "corp_key": fake, "stock_code": None})
        a = count(con, sqls["leak_not_listed_asof"], "s_ctrl", t)
        b = count(con, sqls["leak_link_not_known_asof"], "s_ctrl", t)
        con.execute("DROP TABLE temp.entity_listing_observation")
        if name.startswith("negative_"):
            # 적법한 근거는 잡으면 안 된다. 잡으면 0 을 기록해 controls_undetected 로 실패시킨다.
            out[f"entity_path_{name}"] = 1 if (a, b) == (0, 0) else 0
        else:
            out[f"leak_not_listed_asof__entity_{name}"] = a
            out[f"leak_link_not_known_asof__entity_{name}"] = b
    return out


def run_check(store, asofs, ctl_t=None, sources=None):
    e2e = None
    if sources:
        # 원천 절단 재생성은 저장소를 새로 만들므로 메모리를 위해 본 검사 연결을 열기 전에 끝낸다
        ns = argparse.Namespace(**sources)
        e2e = prefix_invariance.run(sources["code"], store, sources["work"], asofs, ns)
    con = duckdb.connect(store, read_only=True)
    con.execute("SET memory_limit='4GB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET temp_directory='/tmp/hef_leak_main'")
    res = {"definitions": DEFINITIONS, "asof": {}, "global": {}, "positive_controls": {}}
    res["global"]["leak_currency_basis_global"] = con.execute(
        "SELECT count(*) FROM fact_version WHERE pit_eligible AND (currency IS NULL OR currency_basis IS DISTINCT FROM 'fshist.cur')").fetchone()[0]
    bad = res["global"]["leak_currency_basis_global"]
    for t in asofs:
        make_sample(con, "s", "strict_listed_value_asof", t)
        make_sample(con, "sq", "qc_strict_listed_value_asof", t)
        r = {"pit_rows": count(con, "SELECT count(*) FROM {S}", "s", t), "qc_rows": count(con, "SELECT count(*) FROM {S}", "sq", t)}
        r["info_future_informed_exclusions"] = r["pit_rows"] - r["qc_rows"]
        for k, _, sql in PIT_ITEMS:
            r[k] = count(con, sql, "s", t)
        for k, _, sql in QC_ITEMS:
            r[k] = count(con, sql, "sq", t)
        r["leak_link_closed_before_superseder_known"] = con.execute(SUPERSEDE_SQL.format(t=t)).fetchone()[0]
        r["leak_sample_selection_diff"] = selection_diff_vs_truncated(con, store, t)
        if e2e:
            r["leak_e2e_prefix_diff"] = e2e["asof"][t]["diff_rows"]
        bad += sum(v for k, v in r.items() if k.startswith("leak_"))
        res["asof"][t] = r
    ctl_t = ctl_t or (asofs[-2] if len(asofs) > 1 else asofs[-1])
    res["positive_controls"] = positive_controls(con, ctl_t)
    res["positive_controls_asof"] = ctl_t
    # IA-004-04: 양성 대조는 행 추가뿐 아니라 중복 행 차이도 탐지함을 검증한다
    sample_row = con.execute(f"SELECT {KEY_COLS} FROM strict_listed_value_asof('{ctl_t}') LIMIT 1").fetchall()
    probe = [tuple(sample_row[0])] if sample_row else [("X",) * 10]
    res["positive_controls"]["leak_sample_selection_diff"] = selection_diff(probe, probe + probe)
    if e2e:
        res["e2e_prefix_invariance"] = e2e
        res["positive_controls"]["leak_e2e_prefix_diff"] = int(not e2e["controls_undetected"])
    res["controls_undetected"] = sorted(k for k, v in res["positive_controls"].items() if v == 0)
    res["controls_skipped"] = sorted(k for k, v in res["positive_controls"].items() if isinstance(v, str))
    res["total_leaks"] = bad
    con.close()
    return res


def passed(res) -> bool:
    """IA-004-05: 누수 0건, 미탐지 대조군 0건, 생략 대조군 0건일 때만 통과."""
    return res["total_leaks"] == 0 and not res["controls_undetected"] and not res["controls_skipped"]


SOURCE_KEYS = ("code", "work", "l2", "m1", "g3", "g4", "fv", "hold", "guards", "krx")


def main():
    args = sys.argv[1:]
    sources = None
    if "--sources" in args:
        i = args.index("--sources")
        vals, args = args[i + 1:], args[:i]
        if len(vals) not in (len(SOURCE_KEYS), len(SOURCE_KEYS) + 1, len(SOURCE_KEYS) + 2):
            raise SystemExit("--sources " + " ".join(k.upper() for k in SOURCE_KEYS) + " [LINK_LEDGER [ENTITY_LEDGER]]")
        sources = dict(zip(SOURCE_KEYS + ("link_ledger", "entity_ledger"), vals))
        for k in ("link_ledger", "entity_ledger"):
            if sources.get(k) in ("", "-"):
                sources[k] = None
    store, out = args[:2]
    res = run_check(store, args[2:] or DEFAULT_ASOF, sources=sources)
    json.dump(res, open(out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in res.items() if k != "definitions"}, indent=1, ensure_ascii=False))
    sys.exit(0 if passed(res) else 3)


if __name__ == "__main__":
    main()
