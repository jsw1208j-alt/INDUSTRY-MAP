"""Gate 5-B 무결성·처리 상태 점검 (호출 없음).
- 원장: 중복 OK 키 0, 모든 OK 원문이 매니페스트에 있고 복원 확인됐는지.
- 모집단 대비 처리 상태 기록률(목록 작업), 실제 수집 성공률은 따로.
- --full-restore DIR: Release 묶음을 DIR 에 내려받아 두었으면 파일별 sha256 을 전부 다시 계산.
결과: G5B_INTEGRITY_REPORT.json, G5B_MISSING_SOURCE_LEDGER.csv. 표준출력에는 마크다운 요약.
"""
import argparse, csv, collections, hashlib, json, os, sys, tarfile


def rd(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger-dir", required=True); ap.add_argument("--full-restore", default="")
    a = ap.parse_args(argv)
    L = a.ledger_dir
    led = rd(os.path.join(L, "G5B_COLLECTION_LEDGER.csv"))
    sm = rd(os.path.join(L, "G5B_SOURCE_MANIFEST.csv"))
    am = rd(os.path.join(L, "G5B_ASSET_MANIFEST.csv"))
    uni = rd(os.path.join(L, "G5B_TARGET_UNIVERSE.csv"))
    ok_keys = [(r["task_type"], r["task_key"], r["page"]) for r in led if r["status"] in ("OK", "NO_DATA")]
    dup = [k for k, n in collections.Counter(ok_keys).items() if n > 1]
    smap = {r["raw_path"]: r for r in sm}
    ok_raw = [r for r in led if r["status"] == "OK" and r["raw_path"]]
    not_persisted = [r["raw_path"] for r in ok_raw if r["raw_path"] not in smap]
    hash_mismatch = [r["raw_path"] for r in ok_raw if r["raw_path"] in smap and smap[r["raw_path"]]["sha256"] != r["sha256"]]
    unverified = [p for p, r in smap.items() if r["restore_verified"] != "True"]
    # 목록 작업 처리 상태: 법인별 마지막 상태
    last = {}
    for r in led:
        if r["task_type"] == "list":
            k = r["task_key"]
            if r["status"] in ("OK", "NO_DATA") or k not in last or last[k] not in ("OK", "NO_DATA"):
                last[k] = r["status"]
    # 여러 쪽 중 하나라도 미완이면 미완
    pages = collections.defaultdict(dict)
    for r in led:
        if r["task_type"] == "list":
            p = pages[r["task_key"]]
            if r["status"] in ("OK", "NO_DATA") or p.get(r["page"]) not in ("OK", "NO_DATA"):
                p[r["page"]] = (r["status"], r["total_page"])
    firm_state = {}
    for k, p in pages.items():
        tp = max([int(t or 1) for s, t in p.values() if s == "OK"] or [1])
        sts = [p.get(str(i), ("NOT_REQUESTED", ""))[0] for i in range(1, tp + 1)]
        firm_state[k] = "COMPLETE" if all(s in ("OK", "NO_DATA") for s in sts) and "OK" in sts else \
            "NO_DATA" if sts == ["NO_DATA"] else "INCOMPLETE:" + "|".join(sorted(set(sts) - {"OK", "NO_DATA"}))
    U = len(uni)
    recorded = sum(1 for u in uni if u["corp_code"] in firm_state)
    succ = sum(1 for v in firm_state.values() if v == "COMPLETE")
    full = {}
    if a.full_restore:
        bad, checked = [], 0
        for asset in am:
            p = os.path.join(a.full_restore, asset["asset_name"])
            if not os.path.exists(p):
                bad.append(("missing_asset", asset["asset_name"])); continue
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            if h != asset["asset_sha256"]:
                bad.append(("asset_hash", asset["asset_name"])); continue
            with tarfile.open(p, "r:gz") as t:
                for m in t.getmembers():
                    if m.isfile():
                        b = t.extractfile(m).read(); checked += 1
                        if m.name in smap and hashlib.sha256(b).hexdigest() != smap[m.name]["sha256"]:
                            bad.append(("file_hash", m.name))
        full = {"assets": len(am), "files_checked": checked, "problems": bad[:50], "n_problems": len(bad)}
    # 원문(doc)·원본 XBRL(xbrl) 작업: 접수번호별 마지막 상태
    last = {}
    for r in led:
        if r["task_type"] in ("doc", "xbrl"):
            last[(r["task_type"], r["task_key"])] = r
    file_stats = {}
    for (t, k), r in last.items():
        d = file_stats.setdefault(t, {"requested": 0, "OK": 0, "NO_DATA": 0, "NOT_DONE": 0})
        d["requested"] += 1
        d[r["status"] if r["status"] in ("OK", "NO_DATA") else "NOT_DONE"] += 1
    rep = {
        "ledger_rows": len(led), "duplicate_done_keys": len(dup), "ok_raw_files": len(ok_raw),
        "ok_raw_not_persisted": len(not_persisted), "ledger_vs_manifest_hash_mismatch": len(hash_mismatch),
        "manifest_restore_unverified": len(unverified), "release_assets": len(am),
        "persisted_bytes_in_assets": sum(int(r["asset_bytes"] or 0) for r in am),
        "list_universe_corps": U, "list_status_recorded": recorded,
        "list_status_recorded_rate": round(recorded / U, 4) if U else 0,
        "list_complete": succ, "list_no_data": sum(1 for v in firm_state.values() if v == "NO_DATA"),
        "list_incomplete": sum(1 for v in firm_state.values() if v.startswith("INCOMPLETE")),
        "list_success_rate_vs_universe": round(succ / U, 4) if U else 0,
        "file_tasks": file_stats,
        "full_restore_check": full or "not run in this step (release-side check done per batch by persist.py)",
    }
    json.dump(rep, open(os.path.join(L, "G5B_INTEGRITY_REPORT.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    with open(os.path.join(L, "G5B_MISSING_SOURCE_LEDGER.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["corp_code", "task_type", "state", "universe_class", "rcept_no",
                                          "dart_status", "dart_message"])
        w.writeheader()
        cls = {u["corp_code"]: u["universe_class"] for u in uni}
        for k, v in sorted(firm_state.items()):
            if v != "COMPLETE":
                w.writerow({"corp_code": k, "task_type": "list", "state": v, "universe_class": cls.get(k, "")})
        for u in uni:
            if u["corp_code"] not in firm_state:
                w.writerow({"corp_code": u["corp_code"], "task_type": "list", "state": "NOT_YET_REQUESTED",
                            "universe_class": u["universe_class"]})
        for (t, k), r in sorted(last.items()):
            if r["status"] != "OK":
                w.writerow({"task_type": t, "rcept_no": k, "state": r["status"], "dart_status": r["dart_status"],
                            "dart_message": r["dart_message"]})
    print("### G5B 무결성 점검\n\n```json\n" + json.dumps(rep, indent=1, ensure_ascii=False) + "\n```")
    return 0 if not (dup or hash_mismatch or unverified) else 1


if __name__ == "__main__":
    sys.exit(main())
