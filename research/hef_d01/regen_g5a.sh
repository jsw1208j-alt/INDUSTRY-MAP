#!/usr/bin/env bash
# HEF-D01 G5-A 단일 실행 재생성 (DART 호출 없음). 모든 산출물이 같은 RUN_ID·같은 L2 에서 나온다.
# 사용: bash regen_g5a.sh RUN_DIR L1_DIR M1_DIR G3_DIR G4_DIR FIN_VERSIONS_JSON
# 순서: L2 두 번 생성 → 논리 해시 비교 → 지주사 목록 → 격리 원장 → 지표 → 저장소 → 실행 매니페스트
set -euo pipefail
RUN="$1"; L1="$2"; M1="$3"; G3="$4"; G4="$5"; FV="$6"
CODE="$(cd "$(dirname "$0")" && pwd)"
export HEF_RUN_ID="$(basename "$RUN")"
mkdir -p "$RUN"
t0=$(date +%s)
if [ ! -f "$RUN/hash_compare.json" ]; then  # 재개: L2 두 벌이 이미 같다고 확인됐으면 건너뛴다 (L2 입력 코드 build_l2.py 가 바뀌지 않았을 때만 쓴다)
  python3 -W ignore "$CODE/build_l2.py" "$L1" "$RUN/l2_a" > "$RUN/l2_a.log"
  python3 -W ignore "$CODE/logical_hash.py" "$L1" "$RUN/l2_a" > "$RUN/hash_a.json"
  t1=$(date +%s)
  python3 -W ignore "$CODE/build_l2.py" "$L1" "$RUN/l2_b" > "$RUN/l2_b.log"
  python3 -W ignore "$CODE/logical_hash.py" "$L1" "$RUN/l2_b" > "$RUN/hash_b.json"
  python3 - "$RUN" <<'PY'
  import json, sys
  a = json.load(open(sys.argv[1] + "/hash_a.json")); b = json.load(open(sys.argv[1] + "/hash_b.json"))
  same = a == b
  json.dump({"identical": same, "datasets": sorted(a)}, open(sys.argv[1] + "/hash_compare.json", "w"), indent=1)
  sys.exit(0 if same else 3)
  PY
fi
python3 -W ignore "$CODE/holding_split.py" "$L1" "$RUN/holding_firms.csv" > "$RUN/holding.log"
python3 -W ignore "$CODE/quarantine_guards.py" "$L1" "$RUN/l2_a" "$RUN/guards" > "$RUN/guards.log"
mkdir -p "$RUN/metrics"
python3 -W ignore "$CODE/gate5a_metrics.py" "$L1" "$RUN/l2_a" "$M1" "$G3" "$RUN/metrics" > "$RUN/metrics.log"
python3 -W ignore "$CODE/build_store.py" "$RUN/store.duckdb" "$RUN/l2_a" "$M1" "$G3" "$G4" "$FV" "$RUN/holding_firms.csv" > "$RUN/store.log"
t2=$(date +%s)
python3 - "$RUN" "$CODE" "$t0" "$t2" <<'PY'
import hashlib, json, os, subprocess, sys
run, code, t0, t2 = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""): h.update(c)
    return h.hexdigest()
files = {}
for d, _, fs in os.walk(run):
    for f in fs:
        p = os.path.join(d, f)
        rel = os.path.relpath(p, run)
        if rel.startswith(("l2_a/", "l2_b/")) or rel == "run_manifest.json": continue   # 대용량 L2 는 논리 해시로 대체
        files[rel] = sha(p)
head = subprocess.run(["git", "-C", code, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
json.dump({"run_id": os.path.basename(run), "code_head": head, "elapsed_s": t2 - t0, "logical_hash": json.load(open(run + "/hash_a.json")),
           "output_sha256": dict(sorted(files.items()))}, open(run + "/run_manifest.json", "w"), indent=1)
PY
echo DONE
