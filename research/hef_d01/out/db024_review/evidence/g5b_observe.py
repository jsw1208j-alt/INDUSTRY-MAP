"""Gate 5-B 독립 관찰 점검 (01 Claude Duo B항). 수집기·원장에 쓰지 않는다. 호출 0회(DART).

입력: 수집 브랜치 스냅샷의 gate5b_collection 폴더(읽기 전용 사본), 요청 목록 CSV.
출력: OUT_JSON (COLLECTION_STATUS.json), OUT_NODATA_CSV (접수번호·기간 분리 집계 상세).
수집기 verify.py/classify_nodata.py 를 import 하지 않고 같은 사실을 따로 다시 센다(독립 재계산).
"""
import collections
import csv
import gzip
import hashlib
import json
import os
import sys


def rows(p):
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main(ldir, req_csv, repo_root, out_json, out_nodata):
    # 0) 스냅샷 자체 지문: SHA256SUMS.txt 대조
    sums_ok, sums_bad = 0, []
    with open(os.path.join(ldir, "SHA256SUMS.txt"), encoding="utf-8") as f:
        for line in f:
            h, p = line.strip().split(None, 1)
            fp = os.path.join(repo_root, p)
            if os.path.exists(fp) and sha(fp) == h:
                sums_ok += 1
            else:
                sums_bad.append(p)
    led = rows(os.path.join(ldir, "G5B_COLLECTION_LEDGER.csv"))
    sm = rows(os.path.join(ldir, "G5B_SOURCE_MANIFEST.csv"))
    am = rows(os.path.join(ldir, "G5B_ASSET_MANIFEST.csv"))
    req = rows(req_csv)
    idx = rows(os.path.join(ldir, "G5B_RECEIPT_INDEX.csv.gz"))

    # 1) 분모: 요청 접수번호
    req_keys = [r["rcept_no"] for r in req]
    req_set = set(req_keys)
    dup_req = [k for k, n in collections.Counter(req_keys).items() if n > 1]

    # 2) 원장: 작업 키별 마지막 상태(파일 순서 = 기록 순서), 완료 중복
    done_cnt = collections.Counter()
    last = {}
    status_hist = collections.Counter()
    for r in led:
        status_hist[(r["task_type"], r["status"])] += 1
        k = (r["task_type"], r["task_key"], r["page"])
        if r["status"] in ("OK", "NO_DATA"):
            done_cnt[k] += 1
        if r["task_type"] == "xbrl":
            prev = last.get(r["task_key"])
            # 완료 상태는 이후 일시 오류로 덮지 않는다(수집기 재개 규칙과 동일한 의미)
            if prev is None or prev["status"] not in ("OK", "NO_DATA") or r["status"] in ("OK", "NO_DATA"):
                last[r["task_key"]] = r
    dup_done = sorted(k for k, n in done_cnt.items() if n > 1)
    x_state = {k: v["status"] for k, v in last.items()}
    x_ok = sorted(k for k, s in x_state.items() if s == "OK")
    x_nd = sorted(k for k, s in x_state.items() if s == "NO_DATA")
    x_other = sorted(k for k, s in x_state.items() if s not in ("OK", "NO_DATA"))
    outside_req = sorted(k for k in x_state if k not in req_set)
    not_requested_yet = sorted(req_set - set(x_state))
    processed = len(x_ok) + len(x_nd)

    # 3) 저장 지문: OK 원문은 매니페스트에 있어야 하고 해시가 같아야 한다
    smap = {r["raw_path"]: r for r in sm}
    ok_raw = [r for r in led if r["status"] == "OK" and r["raw_path"]]
    not_persisted = [r["raw_path"] for r in ok_raw if r["raw_path"] not in smap]
    mism = [r["raw_path"] for r in ok_raw if r["raw_path"] in smap and smap[r["raw_path"]]["sha256"] != r["sha256"]]
    unverified = [p for p, r in smap.items() if r["restore_verified"] != "True"]
    asset_names = {r["asset_name"] for r in am}
    sm_asset_missing = sorted({r["asset_name"] for r in sm} - asset_names)
    files_per_asset = collections.Counter(r["asset_name"] for r in sm)
    asset_nfiles_mismatch = [r["asset_name"] for r in am if int(r["n_files"]) != files_per_asset.get(r["asset_name"], 0)]
    # 재요청 금지 대상: 처리 상태+저장 지문 모두 확인된 xbrl 키
    x_ok_verified = [k for k in x_ok if last[k]["raw_path"] in smap and smap[last[k]["raw_path"]]["sha256"] == last[k]["sha256"]
                     and smap[last[k]["raw_path"]]["restore_verified"] == "True"]

    # 4) NO_DATA: 접수번호와 영향 기간 분리. 기간 = (corp_code, reprt_code, period) 판본 묶음(접수 색인 기준)
    by = {r["rcept_no"]: r for r in idx}
    grp = collections.defaultdict(list)
    for r in idx:
        if r.get("reprt_code") in ("11011", "11012"):
            grp[(r["corp_code"], r["reprt_code"], r["period"])].append(r["rcept_no"])
    nd_rows, per_state = [], {}
    nd_status = collections.Counter()
    for k in x_nd:
        lr = last[k]
        nd_status[lr["dart_status"]] += 1
        r = by.get(k)
        if r is None:
            per = ("?", "?", "NO_INDEX:" + k)
            others = []
        else:
            per = (r["corp_code"], r["reprt_code"], r["period"])
            others = [x for x in grp.get(per, []) if x != k]
        ok_alt = [x for x in others if x_state.get(x) == "OK"]
        pend = [x for x in others if x_state.get(x) not in ("OK", "NO_DATA")]
        # 당시 가용성: NO_DATA 판본 접수일 이전(같은 날 포함, 접수번호가 더 작으면) 에 이미 XBRL 이 확보된 다른 판본이 있었는가
        own_dt = (r or {}).get("rcept_dt", "")
        ok_before = [x for x in ok_alt if (by[x]["rcept_dt"], x) < (own_dt, k)]
        ok_after = [x for x in ok_alt if (by[x]["rcept_dt"], x) > (own_dt, k)]
        if ok_alt:
            ps = "PERIOD_COVERED"
        elif pend:
            ps = "PERIOD_PENDING"
        else:
            ps = "PERIOD_NO_XBRL"
        # 기간 상태는 기간마다 한 번. 같은 기간의 NO_DATA 접수번호가 여러 개여도 상태는 같다.
        per_state[per] = ps
        nd_rows.append({"rcept_no": k, "corp_code": per[0], "reprt_code": per[1], "period": per[2],
                        "rcept_dt": own_dt, "tags": (r or {}).get("tags", ""), "dart_status": lr["dart_status"],
                        "n_other_versions": len(others), "alt_ok": "|".join(ok_alt), "alt_pending": "|".join(pend),
                        "alt_ok_available_before_this_receipt": "|".join(ok_before),
                        "alt_ok_only_after_this_receipt": "|".join(ok_after), "period_state": ps,
                        "interpretation": "DART 014 파일 없음 응답(재확인 전). 영구 결손·0원 아님"})
    per_counts = collections.Counter(per_state.values())
    timing = collections.Counter()
    for r in nd_rows:
        if r["period_state"] == "PERIOD_COVERED":
            timing["ALT_OK_AVAILABLE_BEFORE" if r["alt_ok_available_before_this_receipt"] else "ALT_OK_ONLY_LATER"] += 1

    # 수집기 분류와 대조
    their = {r["rcept_no"]: r for r in rows(os.path.join(ldir, "G5B_XBRL_NODATA_CLASSIFICATION.csv"))}
    cls_diff = [r["rcept_no"] for r in nd_rows if their.get(r["rcept_no"], {}).get("period_state") != r["period_state"]]
    their_only = sorted(set(their) - set(x_nd))

    with open(out_nodata, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(nd_rows[0].keys()) if nd_rows else ["rcept_no"])
        w.writeheader()
        w.writerows(nd_rows)

    rep = {
        "evidence_type": "EXISTING_LEDGER_SNAPSHOT_RECOUNTED_INDEPENDENTLY",
        "snapshot_sha256sums": {"ok": sums_ok, "bad": sums_bad},
        "denominator": {"requested_receipts": len(req_set), "requested_rows": len(req_keys),
                        "duplicate_request_rows": len(dup_req)},
        "xbrl_state": {"processed": processed, "OK": len(x_ok), "NO_DATA": len(x_nd),
                       "last_state_not_done": len(x_other), "not_yet_requested": len(not_requested_yet),
                       "unprocessed_total": len(req_set) - processed,
                       "ledger_keys_outside_request": len(outside_req),
                       "ok_with_verified_store_fingerprint": len(x_ok_verified)},
        "ledger": {"rows": len(led), "status_by_type": {f"{a}:{b}": n for (a, b), n in sorted(status_hist.items())},
                   "duplicate_done_keys": len(dup_done), "duplicate_done_examples": dup_done[:10]},
        "persistence": {"ok_raw_files": len(ok_raw), "ok_raw_not_persisted": len(not_persisted),
                        "ledger_vs_manifest_hash_mismatch": len(mism), "manifest_restore_unverified": len(unverified),
                        "manifest_files": len(sm), "assets_in_manifest": len(am),
                        "source_manifest_assets_missing_from_asset_manifest": sm_asset_missing,
                        "asset_n_files_mismatch": asset_nfiles_mismatch,
                        "asset_bytes_total": sum(int(r["asset_bytes"]) for r in am)},
        "no_data": {"receipts": len(x_nd), "by_dart_status": dict(nd_status),
                    "periods_touched": len(per_state), "periods_by_state": dict(per_counts),
                    "covered_receipts_alt_timing": dict(timing),
                    "collector_classification_period_state_diff": len(cls_diff),
                    "collector_classification_diff_examples": cls_diff[:10],
                    "collector_rows_not_nodata_in_recount": len(their_only)},
    }
    json.dump(rep, open(out_json, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(json.dumps(rep, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:6])
