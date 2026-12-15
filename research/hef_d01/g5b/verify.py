"""Gate 5-B 무결성·처리 상태 점검 (호출 없음).
- 원장: 중복 OK 키 0, 모든 OK 원문이 매니페스트에 있고 복원 확인됐는지.
- 모집단 대비 처리 상태 기록률(목록 작업), 실제 수집 성공률은 따로.
- --full-restore DIR: Release 묶음을 DIR 에 내려받아 두었으면 파일별 sha256 을 전부 다시 계산.
- --fetch-release TAG: 묶음을 하나씩 내려받아(gh) 점검하고 바로 지운다(디스크보다 큰 전체도 점검 가능).
  --assets-from/--assets-to 로 매니페스트 순서 일부만 점검할 수 있다(나눠 돌리기).
- 원본 XBRL NO_DATA 분류(classify_nodata.py)를 G5B_XBRL_NODATA_CLASSIFICATION.csv 로 함께 갱신.
결과: G5B_INTEGRITY_REPORT.json, G5B_MISSING_SOURCE_LEDGER.csv. 표준출력에는 마크다운 요약.
종료 코드: 중복 완료 키, 저장 안 된 OK 원문, 해시 불일치, 복원 미확인, 전체 복원 점검 문제 중 하나라도 있으면 1.
"""
import argparse, csv, collections, hashlib, json, os, shutil, subprocess, sys, tarfile, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classify_nodata


def rd(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger-dir", required=True); ap.add_argument("--full-restore", default="")
    ap.add_argument("--fetch-release", default="", help="Release 태그. 묶음을 하나씩 내려받아 점검 후 지움")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    ap.add_argument("--assets-from", type=int, default=0); ap.add_argument("--assets-to", type=int, default=0)
    ap.add_argument("--report-name", default="G5B_INTEGRITY_REPORT.json")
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
    full = full_restore(a, am, smap) if (a.full_restore or a.fetch_release) else {}
    # 원문(doc)·원본 XBRL(xbrl) 작업: 접수번호별 마지막 상태
    last = {}
    for r in led:
        if r["task_type"] in ("doc", "xbrl", "xbrl_recheck"):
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
        "xbrl_no_data_classification": classify_nodata.classify(
            led, os.path.join(L, "G5B_RECEIPT_INDEX.csv.gz"), os.path.join(L, "G5B_XBRL_NODATA_CLASSIFICATION.csv")),
    }
    fails = {"duplicate_done_keys": len(dup), "ok_raw_not_persisted": len(not_persisted),
             "ledger_vs_manifest_hash_mismatch": len(hash_mismatch), "manifest_restore_unverified": len(unverified),
             "full_restore_problems": full.get("n_problems", 0) if full else 0}
    rep["verdict"] = "PASS" if not any(fails.values()) else "FAIL"
    rep["verdict_failures"] = {k: v for k, v in fails.items() if v}
    json.dump(rep, open(os.path.join(L, a.report_name), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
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
    return 0 if rep["verdict"] == "PASS" else 1


def _sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _release_asset_ids(repo, tag):
    """REST 로 Release 묶음 이름→id (gh api, 100개씩 쪽 넘김)."""
    rel = json.loads(subprocess.run(["gh", "api", "repos/%s/releases/tags/%s" % (repo, tag)],
                                    check=True, capture_output=True, text=True).stdout)
    ids, page = {}, 1
    while True:
        out = json.loads(subprocess.run(["gh", "api", "repos/%s/releases/%s/assets?per_page=100&page=%d" % (repo, rel["id"], page)],
                                        check=True, capture_output=True, text=True).stdout)
        for x in out:
            ids[x["name"]] = x["id"]
        if len(out) < 100:
            return ids
        page += 1


def _download(repo, asset_id, path, tries=3):
    for _ in range(tries):
        with open(path, "wb") as f:
            r = subprocess.run(["gh", "api", "-H", "Accept: application/octet-stream",
                                "repos/%s/releases/assets/%d" % (repo, asset_id)], stdout=f, stderr=subprocess.PIPE)
        if r.returncode == 0 and os.path.getsize(path) > 0:
            return True
    return False


def full_restore(a, am, smap):
    """묶음마다 묶음 해시, 안의 파일 해시, 매니페스트에 있는데 묶음에 없는 파일, 매니페스트에 없는 묶음 파일을 본다."""
    sel = am[a.assets_from:(a.assets_to or len(am))]
    want = collections.defaultdict(set)
    for p, r in smap.items():
        want[r["asset_name"]].add(p)
    bad, checked, done_assets = [], 0, 0
    tmp = tempfile.mkdtemp(prefix="g5b_restore_") if a.fetch_release else ""
    ids = _release_asset_ids(a.repo, a.fetch_release) if a.fetch_release else {}
    try:
        for asset in sel:
            name = asset["asset_name"]
            if a.fetch_release:
                p = os.path.join(tmp, name)
                if name not in ids:
                    bad.append(("missing_asset", name)); continue
                if not _download(a.repo, ids[name], p):
                    bad.append(("download_failed", name)); continue
            else:
                p = os.path.join(a.full_restore, name)
                if not os.path.exists(p):
                    bad.append(("missing_asset", name)); continue
            try:
                if _sha_file(p) != asset["asset_sha256"]:
                    bad.append(("asset_hash", name)); continue
                seen = set()
                with tarfile.open(p, "r:gz") as t:
                    for m in t.getmembers():
                        if not m.isfile():
                            continue
                        b = t.extractfile(m).read(); checked += 1; seen.add(m.name)
                        if m.name not in smap or smap[m.name]["asset_name"] != name:
                            bad.append(("member_not_in_manifest", "%s:%s" % (name, m.name)))
                        elif hashlib.sha256(b).hexdigest() != smap[m.name]["sha256"]:
                            bad.append(("file_hash", m.name))
                for miss in sorted(want[name] - seen):
                    bad.append(("manifest_file_missing_in_asset", "%s:%s" % (name, miss)))
                done_assets += 1
            finally:
                if a.fetch_release and os.path.exists(p):
                    os.remove(p)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return {"assets_in_manifest": len(am), "assets_selected": len(sel), "assets_from": a.assets_from,
            "assets_checked_ok_or_partial": done_assets, "files_checked": checked,
            "manifest_files_in_selected_assets": sum(len(want[x["asset_name"]]) for x in sel),
            "problems": bad[:50], "n_problems": len(bad)}


if __name__ == "__main__":
    sys.exit(main())
