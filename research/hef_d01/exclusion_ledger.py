"""엄격 PIT 표본 제외 원장 (HEF-D01-G5A-FINAL-001 의무 2·3·4).

입력  STORE.duckdb  GUARDS_DIR  HOLDING_CSV  KRX_DIR  ASOF(YYYY-MM-DD)  OUT_DIR
출력  exclusion_summary.csv   사유별 건수 (층·단위·설명)
      exclusion_ledger.csv    사유·회사·기간별 상세 (금액 없음)
      open_items_ledger.csv   미해결 항목·제외 대상 (후속 승인 필요 여부 포함)
원칙: 값을 복원하거나 고치지 않는다. 근거가 모자란 값은 제외하고 이유를 남긴다.
"""
import csv
import os
import sys
from collections import Counter

import duckdb

import identity_rules


def rd(path):
    return list(csv.DictReader(open(path, encoding="utf-8")))


def main():
    store, guards, holding, krx, asof, out = sys.argv[1:7]
    os.makedirs(out, exist_ok=True)
    c = duckdb.connect(store, read_only=True)
    c.execute("pragma memory_limit='3GB'")
    q = lambda s, *a: c.execute(s, list(a)).fetchall()
    ledger, summary = [], []

    def add(reason, layer, stock, period, rtype, scope, n, detail=""):
        ledger.append(dict(reason_code=reason, layer=layer, stock_code=stock, period_end=period, report_type=rtype, scope=scope, n_values=n, detail=detail))

    def total(reason, layer, unit, n, desc):
        summary.append(dict(reason_code=reason, layer=layer, unit=unit, count=n, description=desc))

    # --- 저장소: 엄격 PIT 비적격(판 근거·통화·지주사 매출 등) 사유별
    inel = q("""SELECT coalesce(grade_reason, use_restriction, 'UNSPECIFIED'), count(*), count(DISTINCT stock_code||period_end)
                FROM fact_version WHERE NOT pit_eligible GROUP BY 1 ORDER BY 2 DESC""")
    desc = {"NO_ORIGINAL_IN_HISTORY": "정정판만 있고 원본 접수가 공시 이력에 없음 — 판 근거 불확실(U)",
            "SAME_DAY_AMENDMENT": "원본과 같은 날 정정 — 일 단위 as-of 에서 원본 값 사용 구간 없음(U)",
            "NO_FILING_FOR_PERIOD": "그 기간 정기보고서 이력 없음(U)", "RCEPT_NOT_IN_PERIOD_HISTORY": "접수번호가 기간 이력에 없음(U)",
            "RCEPT_NOT_ORIGINAL": "값 출처가 원본 접수번호가 아님(U)", "UNKNOWN_AMEND_TAG": "알 수 없는 정정 태그(U)",
            "NON_DEC_FY": "12월 결산 외 — 시험 범위 밖(비적격)",
            "CURRENCY_NOT_IN_SOURCE": "XBRL 원본 값에는 통화·단위 정보가 없어 원천에서 확인되지 않음 — 상속·추정 없이 엄격 표본에서 제외(G5A-REAUDIT-FIX-001 의무 2)"}
    for r, n, k in inel:
        total("NOT_PIT_ELIGIBLE:" + r, "store", "values", n, desc.get(r, r))
    for r, stock, pe, n in q("""SELECT coalesce(grade_reason, use_restriction, 'UNSPECIFIED'), stock_code, period_end, count(*)
                                FROM fact_version WHERE NOT pit_eligible GROUP BY ALL ORDER BY 1,2,3"""):
        add("NOT_PIT_ELIGIBLE:" + r, "store", stock, pe, "", "", n)
    # --- 시점별 PIT 격리 이력 (그 시점에 알 수 있던 정보만으로 계산) — 원장(사후 QC)과 별도 층
    for rule, nrow, nopen, nkeys in q("""SELECT rule, count(*), count(*) FILTER (WHERE flagged_until IS NULL), count(DISTINCT corp_key||period_end)
                                        FROM pit_flag_history GROUP BY 1 ORDER BY 1"""):
        total("PIT_FLAG:" + rule, "store.pit_flag_history", "intervals", nrow,
              f"시점별 격리 구간 {nrow}개(미해제 {nopen}, 기업·기간 {nkeys}) — strict_value_asof 가 사용. 사후 원장과 달리 t 이후 공시를 보지 않음")
    for rule, stock, pe, f, u in q("""SELECT h.rule, e.stock_code, h.period_end, h.flagged_from, coalesce(h.flagged_until,'') FROM pit_flag_history h
                                      JOIN entity e ON e.corp_code=h.corp_key ORDER BY 1,2,3,4"""):
        add("PIT_FLAG:" + rule, "store.pit_flag_history", stock, pe, "", "", 0, f"from={f} until={u}")
    # --- 정정 미복원 차단 (시점 ASOF)
    blk = q(f"""SELECT en.stock_code, v.period_end, v.scope, count(*) FROM value_asof('{asof}') v LEFT JOIN entity en ON en.corp_code=v.corp_key
                WHERE v.status='BLOCKED_AMENDMENT_NOT_RESTORED' GROUP BY ALL ORDER BY 1,2""")
    total("BLOCKED_AMENDMENT_NOT_RESTORED", "store@" + asof, "values", sum(b[3] for b in blk),
          "원본 이후 정정 공시가 값을 바꿨을 수 있는데 그 시점 값이 복원되지 않음 — 복원은 후속 승인(XBRL 원본 복원)")
    for stock, pe, sc, n in blk:
        add("BLOCKED_AMENDMENT_NOT_RESTORED", "store@" + asof, stock, pe, "", sc, n)
    # --- 지주사 매출
    hold = rd(holding)
    post = "FROM fact_version f JOIN entity e ON e.corp_code=f.corp_key WHERE f.item_std='ifrs-full_Revenue' AND e.holding_from_period IS NOT NULL AND f.period_end >= e.holding_from_period"
    hrows = q(f"SELECT count(*) {post}")[0][0]
    hknown = q(f"SELECT count(*) {post} AND f.available_at < '{asof}' AND e.holding_known_from < '{asof}'")[0][0]
    total("HOLDING_REVENUE_MISSING", "store", "firms", len(hold),
          f"지주사 {len(hold)}개사 — 근거 기간 이후 매출 {hrows}행은 매출 정의 불확실(사후 QC 조회에서 제외). 시점 조회에서는 근거 공시일 이후에만 제외"
          f"({asof} 기준 {hknown}행). 근거 기간 이전 매출은 일반 기업 매출로 남긴다. L2 합성 매출은 격리. 순수 매출 확인은 후속 승인 (CLOSEOUT-002 의무 1)")
    vx = q("SELECT count(*) FROM q_version_expost")[0][0]
    total("VERSION_AMBIGUOUS_EXPOST", "store.q_version_expost", "firm-periods", vx,
          "[사후 QC] 전체 공시 이력으로 보면 미확인 정정 태그·복수 원공시로 판본이 모호한 기간 — 시점 조회는 그 공시가 나온 뒤부터만 막는다(CLOSEOUT-002 의무 2)")
    for h in hold:
        add("HOLDING_REVENUE_MISSING", "firm", h["stock_code"], h.get("holding_from_period", ""), "", "", int(h.get("e2_rows") or 0), h.get("corp_name", ""))
    # --- 가드: 회계·범위·단위
    acct = rd(os.path.join(guards, "accounting_quarantine.csv"))
    total("ACCOUNTING_MISMATCH", "guards", "report-scope keys", len(acct), "[사후 QC] 자산≠부채+자본 중대 불일치(원화 >100만원·0.1%, 비원화 정확 일치 아님)")
    for a in acct:
        add("ACCOUNTING_MISMATCH:" + a["kind"], "guards", a["stock_code"], a["period_end"], a["report_type"], a["scope"], 0, a["currency"])
    mag = rd(os.path.join(guards, "magnitude_report_quarantine.csv"))
    total("MAGNITUDE_REPORT", "guards", "reports", len(mag), "[사후 QC] 2,000조원 이상 값이 있는 보고서 — 보고서 단위 격리(원천 ×1e6 오류, 미보정)")
    for m in mag:
        add("MAGNITUDE_REPORT", "guards", m["stock_code"], m["period_end"], m["report_type"], "", 0, m.get("corp_name", ""))
    uq, ur = rd(os.path.join(guards, "unit_scan_quarantine.csv")), rd(os.path.join(guards, "unit_scan_review.csv"))
    total("UNIT_SCAN_QUARANTINE", "guards", "reports", len(uq), "[사후 QC] 인접 기간 비교 단위 오류 의심(범위·통화별; 10^3·10^6 대역 또는 자산 100배↑ 급변·복귀) — 보고서 단위 격리")
    total("UNIT_SCAN_REVIEW", "guards", "reports", len(ur), "급변이나 단위 오류로 확정 못 함 — 격리하지 않고 검토(원천 대조는 후속 승인)")
    for u in uq:
        add("UNIT_SCAN_QUARANTINE", "guards", u["stock_code"], u["period_end"], u["report_type"], "", 0, u["kinds"])
    for u in ur:
        add("UNIT_SCAN_REVIEW", "guards", u["stock_code"], u["period_end"], u["report_type"], "", 0, u["kinds"])
    sm = c.execute("SELECT count(*) FROM q_scope_mixed").fetchone()[0]
    total("SCOPE_MIXED_PERIOD", "store", "firm-periods", sm, "[사후 QC] 연결·별도 전환 후 1년 — TTM·전년동기 비교에 범위가 섞임")
    # --- KRX 법인 동일성
    rev = rd(os.path.join(krx, "krx_identity_review.csv"))
    sup, openid = identity_rules.split(rev)
    total("IDENTITY_KRX_SUPPORTED", "krx", "firms", len(sup), "기존 PROVISIONAL + KRX 상장 연속/폐지 정합 — 근거 보강(등급은 제안일 뿐, 승격 아님)")
    total("IDENTITY_OPEN", "krx", "firms", len(openid), "[사후 QC] 법인 동일성 미확정(기존 UNRESOLVED·CONFLICT 또는 KRX 이상 신호) — 별도 관리, 엄격 표본 비포함")
    for r in rev:
        add("IDENTITY_KRX_SUPPORTED" if r in sup else "IDENTITY_OPEN", "krx", r["stock_code"], "", "", "", 0,
            f"{r['grade']}→{r['krx_proposed_grade']}|{r['krx_evidence_class']}")
    miss = rd(os.path.join(krx, "krx_missing_delisted.csv"))
    nonspac = [m for m in miss if m["is_spac"] == "False"]
    total("KRX_DELISTED_NOT_IN_L1", "krx", "firms", len(miss), f"KRX 폐지 목록에 있으나 L1 관측 없음 {len(miss)}개사(비스팩 {len(nonspac)}) — 수집은 Gate 5-B(후속 승인)")
    # --- 미해결·제외 대상 원장
    open_items = [
        ("OI-01", "A09", "정정판만 있고 원본이 없는 값(원본 접수 누락)", "NO_ORIGINAL_IN_HISTORY·SAME_DAY", "EXCLUDED", "DART 공시 목록·원본 XBRL 복원(API) — 후속 승인", True),
        ("OI-02", "A09", "정정 미복원 차단 값", "BLOCKED_AMENDMENT_NOT_RESTORED", "EXCLUDED", "정정 전 원본 XBRL 복원 — 후속 승인", True),
        ("OI-03", "A03", "지주사 순수 매출 미확인", "HOLDING_REVENUE_MISSING", "MISSING", "지주사 별도 매출 정의 확인 — 후속 승인", True),
        ("OI-04", "A08", "KRX 법인 동일성 미확정", "IDENTITY_OPEN", "SEPARATE_MANAGEMENT", "상호변경·합병 공시(DART) 확인 — 후속 승인", True),
        ("OI-05", "A08", "L1 관측 없는 KRX 폐지 기업", "KRX_DELISTED_NOT_IN_L1", "NOT_COLLECTED", "Gate 5-B 수집(비스팩 123개사 추가)", True),
        ("OI-06", "A07", "단위 급변 검토 대상(격리하지 않음)", "UNIT_SCAN_REVIEW", "REVIEW", "원천 보고서 대조 — 후속 승인", True),
        ("OI-07", "A11", "API 키 교체·폐기 증명", "KEY_ROTATION", "DEFERRED_BY_CEO", "CEO 후속 결정", True),
        ("OI-08", "A08", "KRX 이용약관 확인(자료 이용 범위)", "KRX_TERMS", "UNCHECKED", "법무 확인 — KRX 자료는 검증용으로만 사용, 제품 반입 금지", True),
        ("OI-09", "G5A-FINAL", "3개 이상 연속 보고서의 동일 단위 오류", "UNIT_SCAN_LIMIT", "RESIDUAL_RISK", "원천 대조 — 후속 승인(이웃 중앙값이 오염돼 검출 불가)", True),
    ]
    with open(os.path.join(out, "open_items_ledger.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "audit_ref", "item", "reason_code", "treatment", "needed", "needs_followup_approval"])
        w.writerows(open_items)
    for name, rows in (("exclusion_summary.csv", summary), ("exclusion_ledger.csv", ledger)):
        with open(os.path.join(out, name), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    print({"summary_rows": len(summary), "ledger_rows": len(ledger), "by_reason": dict(Counter(r["reason_code"].split(":")[0] for r in ledger))})


if __name__ == "__main__":
    main()
