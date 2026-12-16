"""5-B 릴리스 자산 빈 폴더 복원 점검 (독립 구현, 수집기 코드 미사용, stdlib only).
usage: python3 -I g5b_restore_check.py SNAPSHOT_DIR OUT_CSV OUT_JSON WORK_DIR
- 자산 목록과 파일 목록은 SNAPSHOT_DIR 의 G5B_ASSET_MANIFEST.csv / G5B_SOURCE_MANIFEST.csv 기준(커밋 489c897).
- 자산마다: 빈 폴더 생성 → gh api 로 내려받기 → sha256·크기 대조 → tarfile(filter='data') 안전 해제
  → 파일별 sha256·바이트를 원천 목록과 대조, 누락·초과 파일 집계 → 폴더 삭제.
"""
import csv, hashlib, json, os, shutil, subprocess, sys, tarfile, time, datetime

snap, out_csv, out_json, work = sys.argv[1:5]
REPO = "jsw1208j-alt/industry-map"

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

assets = list(csv.DictReader(open(os.path.join(snap, "G5B_ASSET_MANIFEST.csv"), encoding="utf-8")))
files = {}
for r in csv.DictReader(open(os.path.join(snap, "G5B_SOURCE_MANIFEST.csv"), encoding="utf-8")):
    files.setdefault(r["asset_name"], {})[r["raw_path"]] = (r["sha256"], int(r["bytes"]))

rel = json.loads(subprocess.run(["gh", "api", f"repos/{REPO}/releases/tags/g5b-raw-v1"], check=True,
                                capture_output=True, text=True).stdout)
remote = {a["name"]: a for a in rel["assets"]}

done = set()
if os.path.exists(out_csv):
    done = {r["asset_name"] for r in csv.DictReader(open(out_csv, encoding="utf-8"))}
fields = ["asset_name", "manifest_sha256", "remote_present", "remote_digest_match", "downloaded_sha256_match",
          "bytes_match", "safe_extract", "manifest_files", "extracted_files", "file_hash_ok", "file_hash_bad",
          "missing_files", "extra_files", "status", "checked_at", "note"]
new = not os.path.exists(out_csv)
fo = open(out_csv, "a", newline="", encoding="utf-8")
w = csv.DictWriter(fo, fieldnames=fields)
if new:
    w.writeheader()
for a in assets:
    name = a["asset_name"]
    if name in done:
        continue
    row = dict(asset_name=name, manifest_sha256=a["asset_sha256"], note="")
    ra = remote.get(name)
    row["remote_present"] = ra is not None
    d = os.path.join(work, "restore_tmp")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "x"))
    try:
        if ra is None:
            raise RuntimeError("REMOTE_ASSET_MISSING")
        row["remote_digest_match"] = (ra.get("digest") or "") == "sha256:" + a["asset_sha256"]
        tgz = os.path.join(d, "asset.tar.gz")
        for attempt in range(3):
            with open(tgz, "wb") as f:
                p = subprocess.run(["gh", "api", "-H", "Accept: application/octet-stream",
                                    f"repos/{REPO}/releases/assets/{ra['id']}"], stdout=f, stderr=subprocess.PIPE)
            if p.returncode == 0 and os.path.getsize(tgz) == ra["size"]:
                break
            time.sleep(5)
        row["downloaded_sha256_match"] = sha(tgz) == a["asset_sha256"]
        row["bytes_match"] = os.path.getsize(tgz) == int(a["asset_bytes"])
        with tarfile.open(tgz, "r:gz") as t:
            t.extractall(os.path.join(d, "x"), filter="data")
        row["safe_extract"] = True
        got = {}
        base = os.path.join(d, "x")
        for root, _, fs in os.walk(base):
            for fn in fs:
                p = os.path.join(root, fn)
                got[os.path.relpath(p, base).replace(os.sep, "/")] = p
        exp = files.get(name, {})
        # 자산 안 경로가 raw_path 앞에 접두 폴더를 둘 수 있으므로 접미 일치로 맞춘다
        def norm(k):
            for e in exp:
                if k == e or k.endswith("/" + e):
                    return e
            return None
        ok = bad = 0
        matched = set()
        extra = []
        for k, p in got.items():
            e = norm(k)
            if e is None:
                extra.append(k)
                continue
            matched.add(e)
            if sha(p) == exp[e][0] and os.path.getsize(p) == exp[e][1]:
                ok += 1
            else:
                bad += 1
        row.update(manifest_files=len(exp), extracted_files=len(got), file_hash_ok=ok, file_hash_bad=bad,
                   missing_files=len(set(exp) - matched), extra_files=len(extra))
        if extra:
            row["note"] = "extra:" + ";".join(extra[:3])
        good = all([row["remote_digest_match"], row["downloaded_sha256_match"], row["bytes_match"], bad == 0,
                    row["missing_files"] == 0, int(a["n_files"]) == len(exp)])
        row["status"] = "PASS" if good and not extra else ("PASS_WITH_EXTRA" if good else "FAIL")
    except Exception as ex:  # noqa
        row["status"] = "FAIL"
        row["note"] = (row["note"] + " " + type(ex).__name__ + ":" + str(ex)[:120]).strip()
    row["checked_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    w.writerow(row)
    fo.flush()
    shutil.rmtree(d, ignore_errors=True)
fo.close()

rows = list(csv.DictReader(open(out_csv, encoding="utf-8")))
summ = {
    "snapshot_commit": "489c897", "release_tag": "g5b-raw-v1",
    "assets_in_manifest": len(assets), "assets_in_release_at_check": len(remote),
    "assets_in_release_not_in_manifest": sorted(set(remote) - {a["asset_name"] for a in assets}),
    "assets_checked": len(rows),
    "by_status": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
    "files_in_manifest": sum(int(r["manifest_files"] or 0) for r in rows),
    "files_hash_ok": sum(int(r["file_hash_ok"] or 0) for r in rows),
    "files_hash_bad": sum(int(r["file_hash_bad"] or 0) for r in rows),
    "files_missing": sum(int(r["missing_files"] or 0) for r in rows),
    "files_extra": sum(int(r["extra_files"] or 0) for r in rows),
    "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
}
json.dump(summ, open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps(summ, ensure_ascii=False))
