"""원본 XBRL NO_DATA(DART 014 '파일이 존재하지 않습니다' 등) 접수번호 분류 (호출 0회).

감사 지적 XBRL-IA-04: 수집기는 NO_DATA 를 끝난 작업으로 보고 다시 부르지 않는다. 그 자체는 맞지만(같은 답이 돌아옴),
'정말 그 기간 XBRL 이 없는지', '같은 기간의 다른 판본(최초·정정·첨부)에 XBRL 이 있는지'를 따로 적어 둔다.

판본 묶음: 같은 법인(corp_code)·같은 보고서코드(reprt_code)·같은 대상 기간(period, 접수 판본 색인 기준).
- alt_state
  ALT_VERSION_OK      같은 기간 다른 판본에서 XBRL 을 받았다(그 기간 재무 원본은 확보, 이 판본만 XBRL 없음)
  ALT_VERSION_PENDING 같은 기간 다른 판본이 아직 요청 전(판단 보류)
  ALT_ALL_NO_DATA     같은 기간 다른 판본도 모두 NO_DATA
  NO_OTHER_VERSION    같은 기간 판본이 이것 하나뿐
- period_state: PERIOD_COVERED(그 기간 XBRL 하나 이상 확보) / PERIOD_PENDING / PERIOD_NO_XBRL(요청한 판본 전부 NO_DATA)
- recheck_state: xbrl_recheck 작업(수집이 끝난 뒤 한 번 더 부른 결과)이 있으면 그 마지막 상태, 없으면 NOT_RECHECKED
여기서 원인을 추정하지 않는다(DART 응답 코드·메시지와 판본 사실만 적는다).
"""
import collections, csv, gzip, json, os

FIELDS = ["rcept_no", "corp_code", "reprt_code", "period", "report_nm", "tags", "is_original", "corp_cls_at_query",
          "dart_status", "dart_message", "alt_state", "alt_ok_rcept_nos", "period_state", "recheck_state"]


def _rows(p):
    if not os.path.exists(p):
        return []
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def classify(ledger_rows, index_path, out_csv=None):
    idx = [r for r in _rows(index_path) if r.get("reprt_code") in ("11011", "11012")]
    if not idx:
        return {"skipped": "접수 판본 색인 없음"}
    last, recheck = {}, {}
    for r in ledger_rows:
        if r["task_type"] == "xbrl":
            last[r["task_key"]] = r
        elif r["task_type"] == "xbrl_recheck":
            recheck[r["task_key"]] = r["status"]
    by = {r["rcept_no"]: r for r in idx}
    grp = collections.defaultdict(list)
    for r in idx:
        grp[(r["corp_code"], r["reprt_code"], r["period"])].append(r["rcept_no"])
    out = []
    for k, lr in sorted(last.items()):
        if lr["status"] != "NO_DATA":
            continue
        r = by.get(k, {})
        g = grp.get((r.get("corp_code"), r.get("reprt_code"), r.get("period")), [k])
        others = [x for x in g if x != k]
        st = {x: (last[x]["status"] if x in last else "PENDING") for x in others}
        oks = sorted(x for x, s in st.items() if s == "OK")
        alt = "ALT_VERSION_OK" if oks else "ALT_VERSION_PENDING" if any(s not in ("OK", "NO_DATA") for s in st.values()) \
            else "ALT_ALL_NO_DATA" if others else "NO_OTHER_VERSION"
        per = "PERIOD_COVERED" if oks else "PERIOD_PENDING" if alt == "ALT_VERSION_PENDING" else "PERIOD_NO_XBRL"
        out.append({"rcept_no": k, "corp_code": r.get("corp_code", ""), "reprt_code": r.get("reprt_code", ""),
                    "period": r.get("period", ""), "report_nm": r.get("report_nm", ""), "tags": r.get("tags", ""),
                    "is_original": r.get("is_original", ""), "corp_cls_at_query": r.get("corp_cls_at_query", ""),
                    "dart_status": lr.get("dart_status", ""), "dart_message": lr.get("dart_message", ""), "alt_state": alt,
                    "alt_ok_rcept_nos": "|".join(oks), "period_state": per,
                    "recheck_state": recheck.get(k, "NOT_RECHECKED")})
    if out_csv:
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader(); w.writerows(out)
    periods = {}
    for o in out:
        periods[(o["corp_code"], o["reprt_code"], o["period"])] = o["period_state"]
    C = collections.Counter
    return {"no_data_receipts": len(out),
            "by_dart_status": dict(C(o["dart_status"] for o in out)),
            "by_alt_state": dict(C(o["alt_state"] for o in out)),
            "by_tag": dict(C(o["tags"] or "최초" for o in out)),
            "by_recheck_state": dict(C(o["recheck_state"] for o in out)),
            "periods_touched": len(periods),
            "periods_by_state": dict(C(periods.values())),
            "note": "PERIOD_NO_XBRL 은 요청한 모든 판본에서 DART 가 XBRL 파일 없음으로 답한 기간. 원인은 추정하지 않음."}


if __name__ == "__main__":
    import sys
    L = sys.argv[1]
    rows = _rows(os.path.join(L, "G5B_COLLECTION_LEDGER.csv"))
    print(json.dumps(classify(rows, os.path.join(L, "G5B_RECEIPT_INDEX.csv.gz"),
                              os.path.join(L, "G5B_XBRL_NODATA_CLASSIFICATION.csv")), ensure_ascii=False, indent=1))
