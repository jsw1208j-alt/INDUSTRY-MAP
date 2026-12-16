"""실데이터 수정 전/후 저장소 비교 → ENTITY_DIFF.csv, BUILD_DIFF.csv, counts json.
usage: real_compare.py BEFORE AFTER_A AFTER_B OUT_DIR ASOF...
"""
import csv, hashlib, json, os, sys
import duckdb

before, after_a, after_b, out = sys.argv[1:5]
asofs = sys.argv[5:]


def table_fp(store):
    res = {}
    with duckdb.connect(store, read_only=True) as con:
        con.execute("SET threads=3")
        for (t,) in con.execute("SELECT table_name FROM duckdb_tables() ORDER BY 1").fetchall():
            cols = [r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()]
            n = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            # 정렬된 논리 행 지문: 행마다 문자열화 → 정렬 → sha256
            h = hashlib.sha256()
            for (s,) in con.execute(f"SELECT CAST(ROW({', '.join(chr(34)+c+chr(34) for c in cols)}) AS VARCHAR) AS s FROM {t} ORDER BY s").fetchall():
                h.update(s.encode()); h.update(b"\n")
            res[t] = {"rows": n, "cols": ",".join(cols), "sha256": h.hexdigest()}
    return res


def macro_fp(store, q, t):
    with duckdb.connect(store, read_only=True) as con:
        try:
            rs = con.execute(f"SELECT CAST(x AS VARCHAR) FROM (SELECT * FROM {q}(?)) x ORDER BY 1", [t]).fetchall()
        except duckdb.Error as e:
            return None, str(e)[:80]
    h = hashlib.sha256("\n".join(r[0] for r in rs).encode()).hexdigest()
    return len(rs), h


fa, fa2, fb = table_fp(after_a), table_fp(after_b), table_fp(before)
rows = []
for t in sorted(set(fa) | set(fa2) | set(fb)):
    A, A2, B = fa.get(t), fa2.get(t), fb.get(t)
    rows.append({"compare": "after_a_vs_after_b(double_build)", "object": t, "kind": "table",
                 "rows_x": A and A["rows"], "rows_y": A2 and A2["rows"], "sha_x": A and A["sha256"], "sha_y": A2 and A2["sha256"],
                 "identical": bool(A and A2 and A["sha256"] == A2["sha256"] and A["cols"] == A2["cols"]) if t != "store_meta" else "EXCLUDED(built_at)"})
    rows.append({"compare": "before_vs_after_a", "object": t, "kind": "table",
                 "rows_x": B and B["rows"], "rows_y": A and A["rows"], "sha_x": B and B["sha256"], "sha_y": A and A["sha256"],
                 "identical": bool(A and B and A["sha256"] == B["sha256"] and A["cols"] == B["cols"])})
MACROS = ["value_asof", "strict_value_asof", "research_eligible_value_asof", "filing_entities_asof", "entity_class_asof",
          "strict_listed_value_asof", "research_eligible_listed_value_asof", "security_link_asof", "qc_strict_value_asof"]
for t in asofs:
    for q in MACROS:
        na, ha = macro_fp(after_a, q, t)
        na2, ha2 = macro_fp(after_b, q, t)
        nb, hb = macro_fp(before, q, t)
        rows.append({"compare": "after_a_vs_after_b(double_build)", "object": f"{q}({t})", "kind": "macro",
                     "rows_x": na, "rows_y": na2, "sha_x": ha, "sha_y": ha2, "identical": ha == ha2})
        rows.append({"compare": "before_vs_after_a", "object": f"{q}({t})", "kind": "macro",
                     "rows_x": nb, "rows_y": na, "sha_x": hb, "sha_y": ha, "identical": ha == hb})
with open(os.path.join(out, "BUILD_DIFF.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader(); w.writerows(rows)

# ENTITY_DIFF: 법인 × 시점
ed, counts = [], {}
for t in asofs:
    def per_corp(store, new):
        with duckdb.connect(store, read_only=True) as con:
            ent = {r[1]: r for r in con.execute(
                "SELECT stock_code, corp_code" + (", security_link_status, security_hold_reason" if new else ", NULL, NULL") +
                " FROM filing_entities_asof(?)", [t]).fetchall()}
            def cnt(q):
                return dict(con.execute(f"SELECT corp_key, count(*) FROM {q}(?) GROUP BY 1", [t]).fetchall())
            def per(q):
                return dict(con.execute(f"SELECT corp_key, count(DISTINCT period_end) FROM {q}(?) GROUP BY 1", [t]).fetchall())
            return ent, cnt("strict_value_asof"), cnt("strict_listed_value_asof"), cnt("research_eligible_listed_value_asof"), per("strict_listed_value_asof"), cnt("research_eligible_value_asof")
    eb, sb, lb, rb, pb, reb = per_corp(before, False)
    ea, sa, la, ra, pa, rea = per_corp(after_a, True)
    c = {"corps_before": len(eb), "corps_after": len(ea), "corps_only_before": sorted(set(eb) - set(ea)), "corps_only_after": sorted(set(ea) - set(eb)),
         "status_after": {}, "affected_corps": 0, "affected_periods_listed": 0, "fact_rows": {}}
    for corp in sorted(set(eb) | set(ea)):
        b, a = eb.get(corp), ea.get(corp)
        row = {"asof": t, "corp_code": corp,
               "before_stock_code": b and b[0], "after_stock_code": a and a[0],
               "after_link_status": a and a[2], "after_hold_reason": a and a[3],
               "before_strict_rows": sb.get(corp, 0), "after_strict_rows": sa.get(corp, 0),
               "before_strict_listed_rows": lb.get(corp, 0), "after_strict_listed_rows": la.get(corp, 0),
               "before_research_listed_rows": rb.get(corp, 0), "after_research_listed_rows": ra.get(corp, 0),
               "before_research_rows": reb.get(corp, 0), "after_research_rows": rea.get(corp, 0),
               "before_listed_periods": pb.get(corp, 0), "after_listed_periods": pa.get(corp, 0)}
        changed = [k[7:] for k in row if k.startswith("before_") and row[k] != row["after_" + k[7:]]]
        row["changed"] = "|".join(changed)
        ed.append(row)
        c["status_after"][row["after_link_status"] or "ABSENT"] = c["status_after"].get(row["after_link_status"] or "ABSENT", 0) + 1
        if changed:
            c["affected_corps"] += 1
        c["affected_periods_listed"] += max(0, row["before_listed_periods"] - row["after_listed_periods"])
    for q, B, A in (("strict_value_asof", sb, sa), ("strict_listed_value_asof", lb, la), ("research_eligible_listed_value_asof", rb, ra),
                    ("research_eligible_value_asof", reb, rea)):
        c["fact_rows"][q] = {"before": sum(B.values()), "after": sum(A.values())}
    counts[t] = c
with open(os.path.join(out, "ENTITY_DIFF.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(ed[0]), lineterminator="\n")
    w.writeheader(); w.writerows(ed)
with duckdb.connect(after_a, read_only=True) as con:
    counts["security_link_table"] = {
        "rows": con.execute("SELECT count(*) FROM security_link").fetchone()[0],
        "by_type_known_at": con.execute("SELECT evidence_type, known_at, count(*) FROM security_link GROUP BY ALL ORDER BY ALL").fetchall(),
        "valid_to_basis": con.execute("SELECT coalesce(valid_to_basis,'OPEN'), count(*) FROM security_link GROUP BY 1 ORDER BY 1").fetchall(),
        "interval_conflict": con.execute("SELECT count(*) FROM security_link WHERE interval_conflict").fetchone()[0],
        "rejected": con.execute("SELECT reason, count(*) FROM security_link_rejected GROUP BY 1").fetchall(),
        "store_meta": con.execute("SELECT store_version, link_evidence_mode FROM store_meta").fetchall()}
json.dump(counts, open(os.path.join(out, "real_counts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
print(json.dumps({t: {k: v for k, v in c.items() if k not in ("corps_only_before", "corps_only_after")} if isinstance(c, dict) and "corps_before" in c else c
                  for t, c in counts.items()}, ensure_ascii=False, default=str)[:4000])
