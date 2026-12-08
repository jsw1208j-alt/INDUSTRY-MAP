#!/usr/bin/env bash
# HEF-D01 G5-A 단일 실행 재생성 (DART 호출 없음). 모든 산출물이 같은 RUN_ID·같은 L2 에서 나온다.
# 사용: bash regen_g5a.sh RUN_DIR L1_DIR M1_DIR G3_DIR G4_DIR FIN_VERSIONS_JSON [KRX_IN_DIR]
# KRX_IN_DIR(선택): KIND 에서 받은 new_listing.xls·listed.xls·delisted.xls. 있으면 같은 실행에서 KRX 상장 구간을 만들어 저장소에 넣는다.
# 재개: 입력·코드 지문(fingerprint.py)이 같을 때만. 순서: L2 두 번 생성 → 논리 해시 비교 → 지주사 목록 → 격리 원장 → 지표 → 저장소 → 실행 매니페스트
set -euo pipefail
RUN="$1"; L1="$2"; M1="$3"; G3="$4"; G4="$5"; FV="$6"; KRXIN="${7:-}"
CODE="$(cd "$(dirname "$0")" && pwd)"
export HEF_RUN_ID="$(basename "$RUN")"
mkdir -p "$RUN"
t0=$(date +%s)
# 재개 조건 (의무 5): 입력 데이터 해시와 코드 해시가 저장된 지문과 모두 같고 hash_compare.json 이 있을 때만 L2 를 건너뛴다.
# 하나라도 다르면 이전 L2·해시를 지우고 처음부터 다시 만든다.
if [ -f "$RUN/hash_compare.json" ]; then
  if python3 -W ignore "$CODE/fingerprint.py" check "$L1" "$RUN/fingerprint.json" > "$RUN/fingerprint_check.log" 2>&1; then
    echo "L2 재개: 입력·코드 지문 일치"
  else
    echo "L2 재생성: $(cat "$RUN/fingerprint_check.log")"
    rm -rf "$RUN/l2_a" "$RUN/l2_b" "$RUN/hash_a.json" "$RUN/hash_b.json" "$RUN/hash_compare.json"
  fi
fi
if [ ! -f "$RUN/hash_compare.json" ]; then
  python3 -W ignore "$CODE/fingerprint.py" compute "$L1" "$RUN/fingerprint.json"
  python3 -W ignore "$CODE/build_l2.py" "$L1" "$RUN/l2_a" > "$RUN/l2_a.log"
  python3 -W ignore "$CODE/logical_hash.py" "$L1" "$RUN/l2_a" > "$RUN/hash_a.json"
  python3 -W ignore "$CODE/build_l2.py" "$L1" "$RUN/l2_b" > "$RUN/l2_b.log"
  python3 -W ignore "$CODE/logical_hash.py" "$L1" "$RUN/l2_b" > "$RUN/hash_b.json"
  python3 -c 'import json,sys; r=sys.argv[1]; a=json.load(open(r+"/hash_a.json")); b=json.load(open(r+"/hash_b.json")); json.dump({"identical": a==b, "datasets": sorted(a)}, open(r+"/hash_compare.json","w"), indent=1); sys.exit(0 if a==b else 3)' "$RUN"
fi
python3 -W ignore "$CODE/holding_split.py" "$L1" "$RUN/holding_firms.csv" > "$RUN/holding.log"
python3 -W ignore "$CODE/quarantine_guards.py" "$L1" "$RUN/l2_a" "$RUN/guards" > "$RUN/guards.log"
mkdir -p "$RUN/metrics"
python3 -W ignore "$CODE/gate5a_metrics.py" "$L1" "$RUN/l2_a" "$M1" "$G3" "$RUN/metrics" > "$RUN/metrics.log"
KRXARG=""
if [ -n "$KRXIN" ]; then
  mkdir -p "$RUN/krx"
  python3 -W ignore "$CODE/krx_evidence.py" "$KRXIN" "$L1" "$RUN/metrics" "$RUN/krx" > "$RUN/krx.log"
  KRXARG="$RUN/krx"
fi
python3 -W ignore "$CODE/build_store.py" "$RUN/store.duckdb" "$RUN/l2_a" "$M1" "$G3" "$G4" "$FV" "$RUN/holding_firms.csv" "$RUN/guards" $KRXARG > "$RUN/store.log"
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
