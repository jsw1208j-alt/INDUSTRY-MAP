"""수정 전후 적격 표본 변화량·사유 (HEF-D01-G5A-CLOSEOUT-002 종료 시험 6).

이전 저장소(수정 전 코드)와 새 저장소(수정 후 코드)를 같은 입력으로 만든 뒤 비교한다. 금액은 출력하지 않는다(키·건수만).
  delta_fact_version.csv   값 행 단위 적격 전환: (이전 적격, 새 적격, 이전 사유, 새 사유) 별 건수
  delta_grade.csv          판 등급 변화(이전 grade → 새 grade, 새 grade_expost) 별 건수
  delta_samples.csv        시점·조회별 이전/새 행 수, 추가·제거·값 동일 키의 속성만 바뀐 행, 사유별 분해
  delta_keys.csv           추가·제거 행의 키와 사유 (금액 없음)
사유
  HOLDING_PRE_EVIDENCE_PERIOD     지주사 근거 기간 이전 매출 — 이전에는 전 기간 일괄 비적격
  HOLDING_EVIDENCE_NOT_YET_FILED  근거 기간 이후 매출이지만 t 시점에 근거 보고서가 아직 공시 전(새 holding_known_from ≥ t)
  HOLDING_KNOWN_FROM_SHIFT        이전 120일 규칙 날짜와 새 공시일 기준 날짜가 t 를 사이에 두고 갈림
  PIT_FLAG_CHANGED                (기업, 기간)의 시점별 격리 활성 여부가 바뀜 (지주사 매출이 적격이 되어 시점 격리 입력이 바뀐 경우 등)
  VERSION_GRADE                   판 등급 판정이 바뀜(전체 이력 → 접두 이력)
  ATTRIBUTE_ONLY                  같은 키·같은 값인데 등급 목록 등 속성만 다름(예: A2R → A2)
  OTHER                           위로 설명되지 않음 (0 이어야 정상)
사용: python delta_report.py OLD_STORE NEW_STORE OUT_DIR [ASOF ...]
"""
import csv
import os
import sys
import tempfile

import duckdb

import prefix_invariance as P

DEFAULT_ASOF = ("2017-06-30", "2020-12-31", "2023-12-31", "2026-12-07")
KEY = ("corp_key", "period_end", "scope", "item_std", "value_kind", "currency", "unit")
MACROS = ("strict_value_asof", "qc_strict_value_asof")


def _w(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(rows)


def run(old, new, out, asofs=DEFAULT_ASOF):
    os.makedirs(out, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET memory_limit='3GB'")
    con.execute("SET threads=2")
    con.execute(f"ATTACH '{old}' AS o (READ_ONLY)")
    con.execute(f"ATTACH '{new}' AS n (READ_ONLY)")
    q = lambda sql: con.execute(sql).fetchall()
    # 값 행 대응 키. 비12월 결산 값은 period_end 가 NULL 이라 NULL 안전 비교로 잇는다.
    fk = ("source", "corp_key", "period_end", "scope", "statement_raw", "item_code", "value_kind", "rcept_no")
    on = " AND ".join(f"o.{k} IS NOT DISTINCT FROM n.{k}" for k in fk)
    fv = q(f"""SELECT o.pit_eligible, n.pit_eligible, coalesce(o.grade_reason, o.use_restriction, '-'), coalesce(n.grade_reason, n.use_restriction, '-'), count(*)
               FROM o.fact_version o JOIN n.fact_version n ON {on} GROUP BY ALL ORDER BY 5 DESC""")
    n_join = q(f"SELECT count(*) FROM o.fact_version o JOIN n.fact_version n ON {on}")[0][0]
    n_old, n_new = q("SELECT count(*) FROM o.fact_version")[0][0], q("SELECT count(*) FROM n.fact_version")[0][0]
    _w(os.path.join(out, "delta_fact_version.csv"), ["old_eligible", "new_eligible", "old_reason", "new_reason", "rows"],
       fv + [("ROWS_TOTAL", "", "", "", f"old={n_old} new={n_new} matched={n_join}")])
    gr = q(f"""SELECT o.grade, n.grade, n.grade_expost, count(*) FROM o.fact_version o JOIN n.fact_version n ON {on}
               GROUP BY ALL ORDER BY 4 DESC""")
    _w(os.path.join(out, "delta_grade.csv"), ["old_grade", "new_grade", "new_grade_expost", "rows"], gr)
    con.execute("CREATE TEMP TABLE ent AS SELECT corp_code, holding_from_period, holding_known_from, holding_known_from_rule FROM n.entity")
    con.execute(f"""CREATE TEMP TABLE gchg AS SELECT DISTINCT o.corp_key, o.period_end FROM o.fact_version o JOIN n.fact_version n ON {on}
                    WHERE o.grade IS DISTINCT FROM n.grade OR o.pit_eligible IS DISTINCT FROM n.pit_eligible""")
    con.execute("CREATE TEMP TABLE pfo AS SELECT * FROM o.pit_flag_history")
    con.execute("CREATE TEMP TABLE pfn AS SELECT * FROM n.pit_flag_history")
    srows, krows = [], []
    tmp = tempfile.mkdtemp(dir=out)
    key = ", ".join(KEY)
    for t in asofs:
        for m in MACROS:
            for tag, st in (("old", old), ("new", new)):
                c = duckdb.connect(st, read_only=True)
                c.execute(f"COPY (SELECT {P.VALUE_COLS} FROM {m}('{t}')) TO '{tmp}/{tag}.parquet' (FORMAT parquet)")
                c.close()
            con.execute(f"CREATE OR REPLACE TEMP TABLE a AS SELECT * FROM read_parquet('{tmp}/old.parquet')")
            con.execute(f"CREATE OR REPLACE TEMP TABLE b AS SELECT * FROM read_parquet('{tmp}/new.parquet')")
            act = lambda tb: f"""EXISTS (SELECT 1 FROM {tb} f WHERE f.corp_key=x.corp_key AND f.period_end=x.period_end
                                   AND (f.scope='*' OR f.scope=x.scope) AND (f.currency='*' OR f.currency=x.currency)
                                   AND f.flagged_from < '{t}' AND (f.flagged_until IS NULL OR f.flagged_until >= '{t}'))"""
            cause = f"""CASE
              WHEN x.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL AND x.period_end < e.holding_from_period THEN 'HOLDING_PRE_EVIDENCE_PERIOD'
              WHEN x.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL
                   AND (e.holding_known_from IS NULL OR e.holding_known_from >= '{t}') AND e.holding_known_from_rule < '{t}' THEN 'HOLDING_EVIDENCE_NOT_YET_FILED'
              WHEN x.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL
                   AND ((e.holding_known_from < '{t}') <> (e.holding_known_from_rule < '{t}')) THEN 'HOLDING_KNOWN_FROM_SHIFT'
              WHEN ({act('pfo')}) <> ({act('pfn')}) THEN 'PIT_FLAG_CHANGED'
              WHEN EXISTS (SELECT 1 FROM gchg g WHERE g.corp_key=x.corp_key AND g.period_end=x.period_end) THEN 'VERSION_GRADE'
              ELSE 'OTHER' END"""
            res = {}
            for side, X, Y in (("added", "b", "a"), ("removed", "a", "b")):
                rows = q(f"""SELECT {', '.join('x.' + k for k in KEY)}, {cause} AS cause
                             FROM (SELECT {key} FROM {X} EXCEPT SELECT {key} FROM {Y}) x LEFT JOIN ent e ON e.corp_code=x.corp_key""")
                res[side] = rows
                krows += [(t, m, side) + tuple(r) for r in rows]
            kon = " AND ".join(f"d.{k} IS NOT DISTINCT FROM k.{k}" for k in KEY)
            same_key_diff = q(f"""SELECT count(*) FROM (SELECT * FROM a EXCEPT SELECT * FROM b) d
                                  SEMI JOIN (SELECT DISTINCT {key} FROM b) k ON {kon}""")[0][0]
            na, nb = q("SELECT count(*) FROM a")[0][0], q("SELECT count(*) FROM b")[0][0]
            by = {}
            for side in ("added", "removed"):
                for r in res[side]:
                    by[(side, r[-1])] = by.get((side, r[-1]), 0) + 1
            srows.append((t, m, na, nb, nb - na, len(res["added"]), len(res["removed"]), same_key_diff,
                          "; ".join(f"{s}:{c}={n}" for (s, c), n in sorted(by.items()))))
    _w(os.path.join(out, "delta_samples.csv"), ["asof", "query", "rows_old", "rows_new", "net_change", "added", "removed",
                                                "same_key_attribute_changed", "by_cause"], srows)
    _w(os.path.join(out, "delta_keys.csv"), ["asof", "query", "side"] + list(KEY) + ["cause"], krows)
    for f in os.listdir(tmp):
        os.remove(os.path.join(tmp, f))
    os.rmdir(tmp)
    con.close()
    other = sum(1 for r in krows if r[-1] == "OTHER")
    return srows, other


def main():
    old, new, out = sys.argv[1:4]
    srows, other = run(old, new, out, tuple(sys.argv[4:]) or DEFAULT_ASOF)
    for r in srows:
        print(r)
    print("OTHER", other)
    return 0


if __name__ == "__main__":
    sys.exit(main())
