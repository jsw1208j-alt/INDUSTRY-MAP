"""DB024-02 선택 '날짜 있는 근거' 실데이터 비교 → BUILD_DIFF_ENTITY.csv, ENTITY_LISTING_DIFF.csv, entity_listing_counts.json.
usage: entity_compare.py BEFORE AFTER_A AFTER_C AFTER_D KRX_DIR OUT_DIR ASOF...
  BEFORE   수정 전(7ea3413) 저장소: 현재 종목코드를 과거로 소급하던 결과. 비교용(QC)일 뿐 기준이 아니다.
  AFTER_A  DB-024 수정(2bbedd4) 저장소: 증권 연결 근거만.
  AFTER_C  이번 수정 저장소: + 법인 상장 시장 시점 근거(XBRL DEI). AFTER_D 는 같은 입력으로 두 번째 생성(재현성).
  KRX_DIR  KRX 상장 구간. 사후 QC 대조(현재 종목코드로 본 상장 여부)에만 쓴다. PIT 판단에 쓰지 않는다.
개인 연락처 등 원장 밖 정보는 읽지 않는다. 저장소는 읽기 전용으로만 연다.
"""
import csv
import hashlib
import json
import os
import sys
from collections import Counter

import duckdb

before, after_a, after_c, after_d, krx_dir, out = sys.argv[1:7]
asofs = sys.argv[7:]
MAX_AGE = None


def table_fp(store):
    res = {}
    with duckdb.connect(store, read_only=True) as con:
        con.execute("SET threads=3")
        for (t,) in con.execute("SELECT table_name FROM duckdb_tables() ORDER BY 1").fetchall():
            cols = [r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()]
            if t == "store_meta":
                cols = [c for c in cols if c != "built_at"]
            n = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            h = hashlib.sha256()
            for (s,) in con.execute(f"SELECT CAST(ROW({', '.join(chr(34) + c + chr(34) for c in cols)}) AS VARCHAR) AS s FROM {t} ORDER BY s").fetchall():
                h.update(s.encode())
                h.update(b"\n")
            res[t] = {"rows": n, "cols": ",".join(cols), "sha256": h.hexdigest()}
    return res


def macro_fp(store, q, t):
    with duckdb.connect(store, read_only=True) as con:
        try:
            rs = con.execute(f"SELECT CAST(x AS VARCHAR) FROM (SELECT * FROM {q}(?)) x ORDER BY 1", [t]).fetchall()
        except duckdb.Error as e:
            return None, str(e)[:80]
    return len(rs), hashlib.sha256("\n".join(r[0] for r in rs).encode()).hexdigest()


fa, fc, fd = table_fp(after_a), table_fp(after_c), table_fp(after_d)
rows = []
for t in sorted(set(fa) | set(fc) | set(fd)):
    A, C, D = fa.get(t), fc.get(t), fd.get(t)
    rows.append({"compare": "after_c_vs_after_d(double_build)", "object": t, "kind": "table", "rows_x": C and C["rows"], "rows_y": D and D["rows"],
                 "sha_x": C and C["sha256"], "sha_y": D and D["sha256"], "identical": bool(C and D and C["sha256"] == D["sha256"] and C["cols"] == D["cols"])})
    rows.append({"compare": "after_a_vs_after_c", "object": t, "kind": "table", "rows_x": A and A["rows"], "rows_y": C and C["rows"],
                 "sha_x": A and A["sha256"], "sha_y": C and C["sha256"], "identical": bool(A and C and A["sha256"] == C["sha256"] and A["cols"] == C["cols"])})
MACROS = ["value_asof", "strict_value_asof", "research_eligible_value_asof", "filing_entities_asof", "entity_class_asof", "security_link_asof",
          "qc_strict_value_asof", "qc_strict_listed_value_asof", "entity_listing_asof", "listed_entities_asof",
          "strict_listed_value_asof", "research_eligible_listed_value_asof"]
for t in asofs:
    for q in MACROS:
        na, ha = macro_fp(after_a, q, t)
        nc, hc = macro_fp(after_c, q, t)
        nd, hd = macro_fp(after_d, q, t)
        rows.append({"compare": "after_c_vs_after_d(double_build)", "object": f"{q}({t})", "kind": "macro", "rows_x": nc, "rows_y": nd,
                     "sha_x": hc, "sha_y": hd, "identical": hc == hd})
        rows.append({"compare": "after_a_vs_after_c", "object": f"{q}({t})", "kind": "macro", "rows_x": na, "rows_y": nc,
                     "sha_x": ha, "sha_y": hc, "identical": ha == hc})
with open(os.path.join(out, "BUILD_DIFF_ENTITY.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)

# 사후 QC: 현재 종목코드(entity.stock_code)가 t 시점 KRX 상장 구간 안인가. PIT 정보가 아니다.
krx = []
with open(os.path.join(krx_dir, "krx_listing_intervals.csv"), encoding="utf-8-sig", newline="") as fh:
    for r in csv.DictReader(fh):
        krx.append((r["stock_code"], r["start"], r["end"] or None))


def krx_listed(code, t):
    return any(c == code and s and s <= t and (e is None or e > t) for c, s, e in krx)


ed, counts = [], {}
with duckdb.connect(after_c, read_only=True) as con:
    MAX_AGE = con.execute("SELECT entity_listing_max_age_days FROM store_meta").fetchone()[0]
    cur = dict(con.execute("SELECT coalesce(corp_code_561, corp_code), stock_code FROM entity WHERE corp_code_561 IS NOT NULL").fetchall())
    obs_total = con.execute("SELECT count(*), count(*) FILTER (WHERE reject_reason IS NULL), count(DISTINCT corp_code) FROM entity_listing_observation").fetchone()
for t in asofs:
    def per(store, new):
        with duckdb.connect(store, read_only=True) as con:
            ent = {r[0]: r[1:] for r in con.execute("SELECT corp_code, security_link_status FROM filing_entities_asof(?)", [t]).fetchall()} if new else \
                {r[0]: (None,) for r in con.execute("SELECT corp_code FROM filing_entities_asof(?)", [t]).fetchall()}
            cnt = lambda q: dict(con.execute(f"SELECT corp_key, count(*) FROM {q}(?) GROUP BY 1", [t]).fetchall())
            return ent, cnt("strict_value_asof"), cnt("strict_listed_value_asof"), cnt("research_eligible_listed_value_asof")
    eb, sb, lb, rb = per(before, False)
    ea, sa, la, ra = per(after_a, True)
    ec, sc, lc, rc = per(after_c, True)
    with duckdb.connect(after_c, read_only=True) as con:
        el = {r[0]: r[1:] for r in con.execute("SELECT corp_code, market_class, known_at, rcept_no FROM entity_listing_asof(?)", [t]).fetchall()}
        basis = dict(con.execute("SELECT corp_code, listing_basis FROM listed_entities_asof(?)", [t]).fetchall())
        # 나이 한도 안 관찰이 없는 법인: 그 전 관찰이 있었는지(오래됨) 아예 없었는지
        stale = {r[0] for r in con.execute("SELECT DISTINCT corp_code FROM entity_listing_observation WHERE reject_reason IS NULL AND known_at < ?", [t]).fetchall()}
    c = {"corps_filing_entities": len(ec), "status": dict(Counter(v[0] for v in ec.values())),
         "entity_listing_class_among_no_link": dict(Counter((el[k][0] if k in el else ("STALE_ONLY" if k in stale else "NO_OBSERVATION"))
                                                         for k, v in ec.items() if v[0] == "NO_LINK_EVIDENCE_AT_ASOF")),
         "listed_corps": {"before_backdated_current_code": len(lb), "after_a_security_only": len(la), "after_c": len(lc)},
         "listed_basis_after_c": dict(Counter(basis.values())),
         "fact_rows": {"strict_value_asof": {"after_a": sum(sa.values()), "after_c": sum(sc.values())},
                       "strict_listed_value_asof": {"before_backdated_current_code": sum(lb.values()), "after_a": sum(la.values()), "after_c": sum(lc.values())},
                       "research_eligible_listed_value_asof": {"before_backdated_current_code": sum(rb.values()), "after_a": sum(ra.values()), "after_c": sum(rc.values())}},
         "age_days_of_used_observation": {}}
    # 사후 QC 대조(현재 종목코드 기준 KRX): 법인 경로 상장 판단과 어긋나는 법인 수
    qc = Counter()
    ages = []
    for k in sorted(set(ec) | set(eb)):
        st = ec.get(k, (None,))[0]
        obs = el.get(k)
        listed_c = k in lc or k in basis
        kq = krx_listed(cur.get(k), t) if cur.get(k) else None
        if basis.get(k) == "ENTITY_XBRL_DEI" or (st == "NO_LINK_EVIDENCE_AT_ASOF"):
            qc[("entity_path_listed" if k in basis else "entity_path_not_listed") + "|" + ("krx_current_code_listed" if kq else "krx_current_code_not_listed" if kq is not None else "no_current_code")] += 1
        if obs:
            from datetime import date
            age = (date.fromisoformat(t) - date.fromisoformat(obs[1])).days
            if k in basis:
                ages.append(age)
        else:
            age = None
        ed.append({"asof": t, "corp_code": k, "security_link_status": st, "entity_market_class": obs[0] if obs else ("STALE_ONLY" if k in stale else ""),
                   "entity_known_at": obs[1] if obs else "", "entity_rcept_no": obs[2] if obs else "", "observation_age_days": age,
                   "listing_basis_after_c": basis.get(k, ""), "qc_krx_listed_by_current_code": kq,
                   "strict_listed_rows_before": lb.get(k, 0), "strict_listed_rows_after_a": la.get(k, 0), "strict_listed_rows_after_c": lc.get(k, 0),
                   "strict_rows_after_c": sc.get(k, 0)})
    c["qc_vs_krx_current_code"] = dict(qc)
    if ages:
        ages.sort()
        c["age_days_of_used_observation"] = {"n": len(ages), "median": ages[len(ages) // 2], "max": ages[-1], "over_200": sum(a > 200 for a in ages)}
    # 소급 결과(before)와 표본 차이: 법인 수
    c["corps_vs_backdated"] = {"both": len(set(lb) & set(lc)), "only_backdated": len(set(lb) - set(lc)), "only_after_c": len(set(lc) - set(lb))}
    counts[t] = c
with open(os.path.join(out, "ENTITY_LISTING_DIFF.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(ed[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(ed)
json.dump({"max_age_days": MAX_AGE, "observations": {"rows": obs_total[0], "accepted": obs_total[1], "corps": obs_total[2]}, "asof": counts},
          open(os.path.join(out, "entity_listing_counts.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print(json.dumps(counts, ensure_ascii=False, indent=1))
