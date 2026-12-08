"""HEF-D01 G5A-FINAL 의무 7 — 최종 표본 누수 검증 (DART 호출 없음, 읽기 전용).
strict_listed_value_asof(t) 결과에 (a) 미래 정보 (b) 격리·제외 대상 (c) 식별 미해결 종목이 한 건도 없는지 여러 시점에서 센다.
사용: final_sample_leak_check.py STORE GUARDS HOLDING_CSV LEDGER_CSV OUT_JSON [ASOF ...]
LEDGER_CSV: exclusion_ledger.py 의 exclusion_ledger.csv (reason_code=IDENTITY_OPEN 종목)
결과가 0이어야 하는 항목 키는 leak_ 로 시작한다. 하나라도 0이 아니면 종료 코드 3.
"""
import csv, json, sys
import duckdb

DEFAULT_ASOF = ["2017-06-30", "2020-12-31", "2023-12-31", "2026-12-07"]


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main():
    store, guards, holding, ledger, out = sys.argv[1:6]
    asofs = sys.argv[6:] or DEFAULT_ASOF
    con = duckdb.connect(store, read_only=True)
    con.execute("SET memory_limit='3GB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    open_ids = sorted({r["stock_code"] for r in rd(ledger) if r["reason_code"] == "IDENTITY_OPEN" and r["stock_code"]})
    con.execute("CREATE TEMP TABLE t_open(stock_code VARCHAR)")
    con.executemany("INSERT INTO t_open VALUES (?)", [(x,) for x in open_ids])
    con.execute(f"""CREATE TEMP TABLE t_mag AS SELECT DISTINCT stock_code::VARCHAR AS stock_code, period_end::VARCHAR AS period_end, report_type
        FROM read_csv('{guards}/magnitude_report_quarantine.csv', header=true, types={{'stock_code':'VARCHAR'}}) WHERE stock_code <> ''""")
    con.execute(f"""CREATE TEMP TABLE t_hold AS SELECT stock_code::VARCHAR AS stock_code, holding_from_period::VARCHAR AS hp
        FROM read_csv('{holding}', header=true, types={{'stock_code':'VARCHAR'}})""")
    res = {"identity_open_firms": len(open_ids), "asof": {}}
    bad = 0
    for t in asofs:
        con.execute(f"CREATE OR REPLACE TEMP TABLE s AS SELECT v.*, en.stock_code FROM strict_listed_value_asof('{t}') v JOIN entity en ON en.corp_code=v.corp_key")
        q = lambda sql: con.execute(sql).fetchone()[0]
        r = {
            "rows": q("SELECT count(*) FROM s"),
            "leak_future_available_at": q(f"SELECT count(*) FROM s WHERE available_at >= '{t}'"),
            "leak_future_rcept_date": q(f"SELECT count(*) FROM s, unnest(rcepts) AS x(rc) WHERE substr(rc,1,8) >= replace('{t}','-','')"),
            "leak_status_not_ok": q("SELECT count(*) FROM s WHERE status <> 'OK' OR value IS NULL"),
            "leak_u_grade": q("SELECT count(*) FROM s, unnest(grades) AS x(g) WHERE g = 'U'"),
            "leak_not_pit_eligible": q("""SELECT count(*) FROM s JOIN fact_version f ON f.corp_key=s.corp_key AND f.period_end=s.period_end
                  AND f.scope=s.scope AND f.item_std=s.item_std AND f.value_kind=s.value_kind AND f.currency=s.currency AND f.unit=s.unit
                  AND f.available_at=s.available_at WHERE NOT f.pit_eligible"""),
            "leak_currency_unconfirmed": q("""SELECT count(*) FROM s JOIN fact_version f ON f.corp_key=s.corp_key AND f.period_end=s.period_end
                  AND f.scope=s.scope AND f.item_std=s.item_std AND f.value_kind=s.value_kind AND f.currency=s.currency AND f.unit=s.unit
                  AND f.available_at=s.available_at WHERE f.use_restriction='CURRENCY_UNCONFIRMED'"""),
            "leak_accounting_quarantine": q("SELECT count(*) FROM s JOIN q_accounting a ON a.stock_code=s.stock_code AND a.scope=s.scope AND a.period_end=s.period_end AND a.currency=s.currency"),
            "leak_scope_mixed": q("SELECT count(*) FROM s JOIN q_scope_mixed m ON m.stock_code=s.stock_code AND m.period_end=s.period_end"),
            "leak_unit_scan": q("SELECT count(*) FROM s JOIN q_unit_scan u ON u.stock_code=s.stock_code AND u.period_end=s.period_end"),
            "leak_magnitude_report": q("SELECT count(*) FROM s JOIN t_mag m ON m.stock_code=s.stock_code AND m.period_end=s.period_end"),
            "leak_holding_revenue": q("SELECT count(*) FROM s JOIN t_hold h ON h.stock_code=s.stock_code WHERE s.item_std='ifrs-full_Revenue' AND s.period_end >= h.hp"),
            "leak_identity_open": q("SELECT count(*) FROM s WHERE stock_code IN (SELECT stock_code FROM t_open)"),
            "leak_not_listed_asof": q(f"SELECT count(*) FROM s WHERE stock_code NOT IN (SELECT stock_code FROM listed_asof('{t}'))"),
        }
        bad += sum(v for k, v in r.items() if k.startswith("leak_"))
        res["asof"][t] = r
    res["total_leaks"] = bad
    json.dump(res, open(out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    sys.exit(0 if bad == 0 else 3)


if __name__ == "__main__":
    main()
