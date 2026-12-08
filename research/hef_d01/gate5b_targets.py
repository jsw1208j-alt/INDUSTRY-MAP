"""HEF-D01 G5A-FINAL 의무 8 — Gate 5-B 수집 대상 합본 (DART 호출 없음).
기존 고정 검증 대상(신규 VERIFIED_CURRENT_LINK) + KRX 대조에서 확인된 L1 밖 비-SPAC 상장폐지 123개사를 합치고 중복을 제거한다.
폐지 법인의 DART 고유번호는 로컬 고유번호 파일(corpcode)에서 종목코드 → 정확한 이름 순으로 찾고 신뢰 등급을 매긴다.
사용: gate5b_targets.py IDENTITY_GRADES M1_COMPANY_INFO KRX_MISSING_DELISTED CORPCODE_PARQUET PILOT100_MANIFEST OUT_DIR
"""
import csv, json, os, sys
import pandas as pd

CALLS_PER_FIRM_LIST = 1      # 5-1 정기공시 목록: 회사당 100건 이하면 1회 (GATE5_PLAN)
FIRMS_OVER_100 = 0.0          # 100건 초과 회사 비율은 미측정 → 보수적 가산률을 별도 표시


def norm(x):
    return x.replace("(주)", "").replace("주식회사", "").replace(" ", "").upper()


def main():
    ident, info, miss, cc, pilot, out = sys.argv[1:7]
    os.makedirs(out, exist_ok=True)
    g = pd.read_csv(ident, dtype=str).fillna("")
    old = {v["stock_code"] for v in json.load(open(info, encoding="utf-8")).values()}
    new = g[~g.stock_code.isin(old)]
    base = new[new.grade == "VERIFIED_CURRENT_LINK"][["stock_code", "corp_code"]].copy()
    base["source"] = "G4_VERIFIED_NEW"
    base["mapping_confidence"] = "DIRECT_CURRENT_LINK"
    pil = set(pd.read_csv(pilot, dtype=str).stock_code)
    base["pilot_done"] = base.stock_code.isin(pil)

    m = pd.read_csv(miss, dtype=str).fillna("")
    m = m[m.is_spac == "False"].copy()
    c = pd.read_parquet(cc).fillna("")
    by_code = c[c.stock_code.str.strip() != ""].groupby("stock_code").corp_code.apply(list).to_dict()
    by_name = c.groupby("corp_name").corp_code.apply(list).to_dict()
    by_cn = dict(zip(c.corp_code, c.corp_name))
    rows = []
    for r in m.itertuples():
        code, name = r.stock_code, r.name
        cands, conf = [], "NONE"
        if code in by_code:
            cands = by_code[code]
            dn = [c_ for c_ in cands if norm(by_cn.get(c_, "")) == norm(name)]
            conf = "STOCK_CODE_NAME_EXACT" if dn else "STOCK_CODE_NAME_VARIANT" if any(
                norm(name) in norm(by_cn.get(c_, "")) or norm(by_cn.get(c_, "")) in norm(name) for c_ in cands) else "STOCK_CODE_NAME_DIFFERS"
        elif name in by_name:
            cands = by_name[name]
            conf = "NAME_EXACT_UNIQUE" if len(cands) == 1 else "NAME_EXACT_AMBIGUOUS"
        rows.append({"stock_code": code, "name": name, "corp_code": cands[0] if len(cands) == 1 else "",
                     "n_candidates": len(cands), "candidates": "|".join(cands[:5]) if len(cands) > 1 else "",
                     "mapping_confidence": conf, "end": r.end, "end_kind": r.end_kind})
    d = pd.DataFrame(rows)
    d["source"] = "KRX_MISSING_DELISTED_NONSPAC"
    # 중복 제거: 종목코드 기준 우선, 같은 고유번호가 서로 다른 종목코드로 중복되면 기록
    dup_code = set(d.stock_code) & set(base.stock_code)
    dup_corp = set(x for x in d.corp_code if x) & set(base.corp_code)
    d_new = d[~d.stock_code.isin(dup_code) & ~d.corp_code.isin(dup_corp - {""})]
    d.to_csv(os.path.join(out, "gate5b_delisted_added.csv"), index=False, encoding="utf-8")
    # G5A-REAUDIT-FIX-001: 종목코드는 같은데 법인명이 다르거나(DIFFERS 15) 표기만 비슷한(VARIANT 5) 폐지 기업 20개사는 같은 법인이라는 근거가 없다.
    # 수집 대상에 넣지 않고 동일성 확인 절차(공시·상호변경 근거 확인) 대기 목록으로 둔다.
    NEEDS_CONFIRM = ["STOCK_CODE_NAME_DIFFERS", "STOCK_CODE_NAME_VARIANT"]
    confirm = d_new[d_new.mapping_confidence.isin(NEEDS_CONFIRM)].copy()
    ready = d_new[d_new.mapping_confidence.isin(["STOCK_CODE_NAME_EXACT", "NAME_EXACT_UNIQUE"]) & (d_new.corp_code != "")]
    manual = d_new[~d_new.index.isin(ready.index) & ~d_new.index.isin(confirm.index)]
    confirm["identity_confirmation_required"] = True
    confirm["required_evidence"] = "상호변경·합병 공시 또는 고유번호 이력으로 KRX 종목명과 DART 법인이 같은 법인임을 확인 (확인 전 수집·표본 편입 금지)"
    confirm["status"] = "PENDING_IDENTITY_CONFIRMATION"
    confirm.to_csv(os.path.join(out, "gate5b_identity_confirmation_required.csv"), index=False, encoding="utf-8")
    tgt = pd.concat([base.assign(end="", end_kind="", name="")[["stock_code", "corp_code", "name", "source", "mapping_confidence", "pilot_done"]],
                     ready.assign(pilot_done=False)[["stock_code", "corp_code", "name", "source", "mapping_confidence", "pilot_done"]]])
    assert tgt.stock_code.is_unique, "대상 종목코드 중복"
    assert not set(tgt.stock_code) & set(confirm.stock_code), "동일성 확인 대기 기업이 수집 대상에 들어갔다"
    # 신규 수집 데이터는 재감사 승인 전까지 엄격 PIT 연구 표본에 편입하지 않는다. 수집 자체도 CEO 의 API 호출 승인 뒤에만 한다.
    tgt["strict_pit_admission"] = "NOT_UNTIL_REAUDIT"
    tgt["collection_gate"] = "CEO_API_CALL_APPROVAL_REQUIRED"
    tgt.to_csv(os.path.join(out, "gate5b_targets.csv"), index=False, encoding="utf-8")
    manual.to_csv(os.path.join(out, "gate5b_delisted_unmapped.csv"), index=False, encoding="utf-8")
    n_base, n_pilot = len(base), int(base.pilot_done.sum())
    calls_list = len(tgt[~tgt.pilot_done]) * CALLS_PER_FIRM_LIST
    s = {"base_verified_new": n_base, "pilot_reused_firms": n_pilot,
         "delisted_nonspac_input": len(m), "delisted_duplicate_by_stock_code": len(dup_code),
         "delisted_duplicate_by_corp_code": len(dup_corp), "delisted_mapped_ready": len(ready),
         "delisted_mapping_confidence": d.mapping_confidence.value_counts().to_dict(),
         "delisted_unmapped_manual": len(manual), "identity_confirmation_required": len(confirm), "targets_total": len(tgt),
         "strict_pit_admission": "NOT_UNTIL_REAUDIT", "collection_gate": "CEO_API_CALL_APPROVAL_REQUIRED",
         "calls_5_1_list_est": calls_list,
         "calls_5_1_list_est_note": "회사당 1회 가정(100건 초과 회사는 추가 페이지). 폐지법인 미매핑 %d개사는 제외" % len(manual),
         "calls_if_manual_all_resolved": calls_list + (len(manual) + len(confirm)) * CALLS_PER_FIRM_LIST,
         "dart_calls_made": 0}
    json.dump(s, open(os.path.join(out, "gate5b_summary.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(s, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
