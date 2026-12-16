"""5-B 릴리스 자산(읽기 전용)에서 대상 법인 XBRL 의 문서 정보 태그(TAGS)만 뽑아 법인 상장 시장 원장을 만든다.
수집기·원장에 쓰지 않는다. DART 호출 없음. 개인 연락처 태그는 읽지 않는다(entity_listing_evidence.parse_dei 참고).
사용: python3 -I g5b_dei_extract.py SNAPSHOT_DIR HEF_D01_DIR UNIVERSE_COMPANY_INFO WORK_DIR OUT_LEDGER OUT_SUMMARY SNAPSHOT_SHA GIT_DIR
  SNAPSHOT_SHA: SNAPSHOT_DIR 을 꺼낸 5-B 커밋(40자리). GIT_DIR: 그 커밋을 가진 git 저장소.
  시작 전에 SNAPSHOT_DIR 의 5-B 색인·원장·목록 4개 파일이 그 커밋의 파일과 바이트 단위로 같은지 확인하고, 다르면 멈춘다.
  요약 JSON 의 snapshot 에는 확인된 SHA 를 적는다(고정값을 적지 않는다). G5B_VERIFY_ONLY=1 이면 확인만 하고 끝낸다.
"""
import csv, gzip, hashlib, io, json, os, re, subprocess, sys, tarfile, zipfile

SNAP, HEF, CI, WORK, OUT, SUMMARY, SNAP_SHA, GIT_DIR = sys.argv[1:9]
G_REL = "research/hef_d01/out/gate5b_collection"
SNAP_FILES = ("G5B_RECEIPT_INDEX.csv.gz", "G5B_COLLECTION_LEDGER.csv", "G5B_SOURCE_MANIFEST.csv", "G5B_ASSET_MANIFEST.csv")
if not re.fullmatch(r"[0-9a-f]{40}", SNAP_SHA):
    raise SystemExit("SNAPSHOT_SHA must be a full 40-hex commit id")
for f in SNAP_FILES:
    want = subprocess.check_output(["git", "-C", GIT_DIR, "cat-file", "blob", f"{SNAP_SHA}:{G_REL}/{f}"])
    with open(os.path.join(SNAP, G_REL, f), "rb") as fh:
        if fh.read() != want:
            raise SystemExit(f"snapshot file differs from {SNAP_SHA[:8]}: {f}")
print(json.dumps({"snapshot": SNAP_SHA, "verified_files": len(SNAP_FILES)}))
if os.environ.get("G5B_VERIFY_ONLY") == "1":
    raise SystemExit(0)
sys.path.insert(0, HEF)
import entity_listing_evidence as ele  # noqa: E402

G = os.path.join(SNAP, G_REL)
REPO = "jsw1208j-alt/industry-map"
TAG = "g5b-raw-v1"

ci = json.load(open(CI, encoding="utf-8"))
univ = {c["corp_code"] for c in (ci.values() if isinstance(ci, dict) else ci) if isinstance(c, dict) and c.get("corp_code")}
idx = {r["rcept_no"]: r for r in csv.DictReader(gzip.open(os.path.join(G, "G5B_RECEIPT_INDEX.csv.gz"), "rt", encoding="utf-8"))}
ok = {}
for r in csv.DictReader(open(os.path.join(G, "G5B_COLLECTION_LEDGER.csv"), encoding="utf-8")):
    if r["task_type"] == "xbrl" and r["status"] == "OK":
        ok[r["task_key"]] = r
src = {}
for r in csv.DictReader(open(os.path.join(G, "G5B_SOURCE_MANIFEST.csv"), encoding="utf-8")):
    if r["task_type"] == "xbrl":
        src[r["task_key"]] = r
assets = {r["asset_name"]: r for r in csv.DictReader(open(os.path.join(G, "G5B_ASSET_MANIFEST.csv"), encoding="utf-8"))}

targets = {k for k in ok if idx.get(k, {}).get("corp_code") in univ}
by_asset = {}
for k in targets:
    s = src.get(k)
    if s:
        by_asset.setdefault(s["asset_name"], set()).add(k)
missing_src = sorted(k for k in targets if k not in src)

ids = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/releases/tags/{TAG}", "--jq",
                                          "[.assets[]|{name:.name,id:.id}]"]))
aid = {a["name"]: a["id"] for a in ids}

rows, astat = [], {}
done = set()
os.makedirs(WORK, exist_ok=True)
for an in sorted(by_asset):
    want = by_asset[an]
    p = os.path.join(WORK, "asset.tar.gz")
    with open(p, "wb") as fh:
        subprocess.check_call(["gh", "api", "-H", "Accept: application/octet-stream", f"repos/{REPO}/releases/assets/{aid[an]}"], stdout=fh)
    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
    if h != assets[an]["asset_sha256"]:
        astat[an] = "ASSET_SHA_MISMATCH"
        os.remove(p)
        continue
    n = 0
    with tarfile.open(p, "r:gz") as tf:
        for m in tf:
            if not m.isfile():
                continue
            name = m.name.lstrip("./")
            if not name.startswith("xbrl/"):
                continue
            k = os.path.basename(name).split(".")[0]
            if k not in want:
                continue
            b = tf.extractfile(m).read()
            zs = hashlib.sha256(b).hexdigest()
            sha_ok = zs == src[k]["sha256"] == ok[k]["sha256"]
            dei = None
            try:
                z = zipfile.ZipFile(io.BytesIO(b))
                inst = [x for x in z.namelist() if x.lower().endswith(".xbrl")]
                if len(inst) == 1:
                    dei = ele.parse_dei(z.read(inst[0]).decode("utf-8", "replace"))
            except zipfile.BadZipFile:
                dei = None
            i = idx[k]
            pe = i.get("period", "")
            rows.append(ele.observation(i["corp_code"], k, i["rcept_dt"], pe, i.get("report_kind", ""),
                                        f"g5b-raw-v1/{an}#{name}", zs, dei, sha_ok))
            done.add(k)
            n += 1
    astat[an] = f"OK:{n}"
    os.remove(p)
    print(an, astat[an], flush=True)

for k in sorted(targets - done):
    i = idx[k]
    rows.append(ele.observation(i["corp_code"], k, i["rcept_dt"], i.get("period", ""), i.get("report_kind", ""),
                                "", "", None, True))
n = ele.write_ledger(rows, OUT)
from collections import Counter  # noqa: E402
summ = {"snapshot": SNAP_SHA, "snapshot_files_verified": len(SNAP_FILES), "universe_corps": len(univ),
        "target_receipts": len(targets), "rows": n, "extracted": len(done), "missing_source_manifest": len(missing_src),
        "assets": len(by_asset), "asset_status": dict(Counter(v.split(":")[0] for v in astat.values())),
        "market_class": dict(Counter(r["market_class"] for r in rows)),
        "reject_reason": dict(Counter(r["reject_reason"] for r in rows if r["reject_reason"])),
        "exchange_values": dict(Counter((r["exchange_ko"], r["exchange_en"]) .__str__() for r in rows)),
        "corps_with_rows": len({r["corp_code"] for r in rows})}
json.dump(summ, open(SUMMARY, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps(summ, ensure_ascii=False)[:1500])
