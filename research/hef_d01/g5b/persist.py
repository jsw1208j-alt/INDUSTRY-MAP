"""Gate 5-B 영구 저장: 새 원문을 묶어 GitHub Release 에 올리고, 다시 내려받아 해시를 대조한 뒤에만 '영구 저장 확인'으로 적는다.

- 묶음: tar.gz 1개(배치 단위). 묶음 해시와 안의 파일별 해시를 모두 기록한다.
- 복원 시험: 올린 묶음을 새 폴더에 다시 내려받아 묶음 해시 → 파일별 해시를 원장과 대조.
- 결과: G5B_SOURCE_MANIFEST.csv(원문 파일별), G5B_ASSET_MANIFEST.csv(묶음별), G5B_CHECKPOINT.json, G5B_API_USAGE_REPORT.json
- 대조가 하나라도 틀리면 매니페스트에 쓰지 않고 실패 원장에 남긴 뒤 종료 코드 1.
사용: python -I persist.py --raw RAW --ledger-dir LDIR --tag g5b-raw-v1 --label list_b0001 [--dry-run]
"""
import argparse, csv, datetime as dt, hashlib, json, os, subprocess, sys, tarfile, tempfile

SM = ["raw_path", "sha256", "bytes", "task_type", "task_key", "page", "asset_name", "asset_sha256", "release_tag",
      "persisted_at_utc", "restore_verified", "run_id"]
AM = ["asset_name", "asset_sha256", "asset_bytes", "n_files", "release_tag", "uploaded_at_utc", "restore_verified", "run_id"]


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rd(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def app(p, fields, rows):
    new = not os.path.exists(p)
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def ensure_release(tag, branch):
    try:
        gh("release", "view", tag, "--json", "tagName")
    except subprocess.CalledProcessError:
        gh("release", "create", tag, "--target", branch, "--prerelease", "--title",
           "HEF-D01 Gate 5-B 원천 보존 (" + tag + ")",
           "--notes", "Gate 5-B OpenDART 응답 원문 묶음. 파일별 sha256 은 브랜치의 G5B_SOURCE_MANIFEST.csv. 연구 연결·제품 반영 금지.")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True); ap.add_argument("--ledger-dir", required=True)
    ap.add_argument("--tag", default="g5b-raw-v1"); ap.add_argument("--label", required=True)
    ap.add_argument("--branch", default=os.environ.get("GITHUB_REF_NAME", ""))
    ap.add_argument("--dry-run", action="store_true", help="업로드 없이 로컬 복원 시험만(시험용)")
    a = ap.parse_args(argv)
    L = a.ledger_dir
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    led = rd(os.path.join(L, "G5B_COLLECTION_LEDGER.csv"))
    sm_path = os.path.join(L, "G5B_SOURCE_MANIFEST.csv")
    have = {r["raw_path"] for r in rd(sm_path)}
    todo = [r for r in led if r["status"] == "OK" and r["raw_path"] and r["raw_path"] not in have]
    # 같은 경로를 두 번 적지 않는다
    seen, uniq = set(), []
    for r in todo:
        if r["raw_path"] not in seen:
            seen.add(r["raw_path"]); uniq.append(r)
    fails = []
    for r in uniq:
        p = os.path.join(a.raw, r["raw_path"])
        if not os.path.exists(p) or sha_file(p) != r["sha256"]:
            fails.append(r["raw_path"])
    if fails:
        print("원문 손상·누락:", fails[:5], file=sys.stderr)
        return 1
    if uniq:
        name = "g5b_%s_%s.tar.gz" % (a.label, run_id)
        tmp = tempfile.mkdtemp()
        tp = os.path.join(tmp, name)
        with tarfile.open(tp, "w:gz") as t:
            for r in uniq:
                t.add(os.path.join(a.raw, r["raw_path"]), arcname=r["raw_path"])
        asha, abytes = sha_file(tp), os.path.getsize(tp)
        back = tempfile.mkdtemp()
        if a.dry_run:
            import shutil
            shutil.copy(tp, os.path.join(back, name))
        else:
            ensure_release(a.tag, a.branch)
            gh("release", "upload", a.tag, tp)
            gh("release", "download", a.tag, "--pattern", name, "--dir", back)
        bp = os.path.join(back, name)
        ok = sha_file(bp) == asha
        if ok:
            ex = tempfile.mkdtemp()
            with tarfile.open(bp, "r:gz") as t:
                t.extractall(ex, filter="data")
            for r in uniq:
                if sha_file(os.path.join(ex, r["raw_path"])) != r["sha256"]:
                    ok = False
                    print("복원 해시 불일치:", r["raw_path"], file=sys.stderr)
        if not ok:
            return 1
        ts = now()
        app(os.path.join(L, "G5B_ASSET_MANIFEST.csv"), AM, [{
            "asset_name": name, "asset_sha256": asha, "asset_bytes": abytes, "n_files": len(uniq),
            "release_tag": "DRY_RUN" if a.dry_run else a.tag, "uploaded_at_utc": ts,
            "restore_verified": "True", "run_id": run_id}])
        app(sm_path, SM, [{
            "raw_path": r["raw_path"], "sha256": r["sha256"], "bytes": r["bytes"], "task_type": r["task_type"],
            "task_key": r["task_key"], "page": r["page"], "asset_name": name, "asset_sha256": asha,
            "release_tag": "DRY_RUN" if a.dry_run else a.tag, "persisted_at_utc": ts, "restore_verified": "True",
            "run_id": run_id} for r in uniq])
    write_status(L, a.tag)
    print(json.dumps({"persisted_files": len(uniq)}, ensure_ascii=False))
    return 0


def write_status(L, tag):
    led = rd(os.path.join(L, "G5B_COLLECTION_LEDGER.csv"))
    sm = rd(os.path.join(L, "G5B_SOURCE_MANIFEST.csv"))
    runs_p = os.path.join(L, "G5B_RUNS.jsonl")
    last = {}
    if os.path.exists(os.path.join(L, "last_run.json")):
        last = json.load(open(os.path.join(L, "last_run.json"), encoding="utf-8"))
        prev = [json.loads(x) for x in open(runs_p, encoding="utf-8")] if os.path.exists(runs_p) else []
        if not any(p.get("finished_at_utc") == last.get("finished_at_utc") and p.get("run_id") == last.get("run_id") for p in prev):
            with open(runs_p, "a", encoding="utf-8") as f:
                f.write(json.dumps(last, ensure_ascii=False) + "\n")
    runs = [json.loads(x) for x in open(runs_p, encoding="utf-8")] if os.path.exists(runs_p) else []
    by_status, by_type = {}, {}
    for r in led:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    done = {(r["task_type"], r["task_key"]) for r in led if r["status"] in ("OK", "NO_DATA")}
    for t, k in done:
        by_type[t] = by_type.get(t, 0) + 1
    calls_by_day = {}
    for r in runs:
        d = (r.get("finished_at_utc") or "")[:10]
        calls_by_day[d] = calls_by_day.get(d, 0) + int(r.get("calls") or 0)
    persisted = {r["raw_path"] for r in sm}
    ok_raw = {r["raw_path"] for r in led if r["status"] == "OK" and r["raw_path"]}
    cp = {
        "directive": "HEF-D01-G5B-EXECUTION-001 v1.1",
        "gate5a_status": "HOLD (분리 유지, 이 브랜치는 5-A 를 바꾸지 않음)",
        "branch": "research/hef-d01-g5b-collection",
        "updated_at_utc": now(),
        "release_tag": tag,
        "ledger_rows": len(led), "ledger_status_counts": by_status,
        "tasks_done_by_type": by_type,
        "raw_files_ok": len(ok_raw), "raw_files_persisted_verified": len(ok_raw & persisted),
        "raw_files_not_yet_persisted": sorted(ok_raw - persisted)[:20],
        "last_run": last,
        "resume": "같은 요청 파일로 워크플로를 다시 돌리면 원장(G5B_COLLECTION_LEDGER.csv)의 OK/NO_DATA 작업을 건너뛰고 이어서 수집",
    }
    json.dump(cp, open(os.path.join(L, "G5B_CHECKPOINT.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    json.dump({"note": "호출 수는 실행별 실제 HTTP 요청(재시도 포함). 키당 일일 한도는 OpenDART 기준 확인 필요(통상 20,000).",
               "calls_total": sum(int(r.get("calls") or 0) for r in runs), "calls_by_utc_day": calls_by_day, "runs": runs},
              open(os.path.join(L, "G5B_API_USAGE_REPORT.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    sys.exit(main())
