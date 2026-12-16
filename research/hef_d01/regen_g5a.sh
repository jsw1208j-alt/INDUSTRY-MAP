#!/usr/bin/env bash
# HEF-D01 G5-A 단일 실행 재생성 (DART 호출 없음). 모든 산출물이 같은 RUN_ID·같은 L2 에서 나온다.
# 사용: bash regen_g5a.sh RUN_DIR L1_DIR M1_DIR G3_DIR G4_DIR FIN_VERSIONS_JSON [KRX_IN_DIR]
# KRX_IN_DIR(선택): KIND 에서 받은 new_listing.xls·listed.xls·delisted.xls. 있으면 같은 실행에서 KRX 상장 구간을 만들어 저장소에 넣는다.
# LINK_LEDGER(환경 변수, 선택, DB-024): 법인-증권 연결 근거 원장 CSV(security_links.py 형식). 있으면 동결 대상에 넣고 저장소에 넘긴다.
# ENTITY_LEDGER(환경 변수, 선택, DB-024 후속): 법인 상장 시장 시점 근거 원장 CSV(entity_listing_evidence.py 형식). 있으면 동결 대상에 넣고 저장소에 넘긴다.
# 재개: 입력·코드 지문(fingerprint.py)이 같을 때만. 순서: L2 두 번 생성 → 논리 해시 비교 → 지주사 목록 → 격리 원장 → 지표 → 저장소 → 실행 매니페스트
set -euo pipefail
RUN="$1"; L1="$2"; M1="$3"; G3="$4"; G4="$5"; FV="$6"; KRXIN="${7:-}"
CODE="$(cd "$(dirname "$0")" && pwd)"
export HEF_RUN_ID="$(basename "$RUN")"
mkdir -p "$RUN"
t0=$(date +%s)
# 동결 (REAUDIT-FIX-001 의무 7): 이 실행이 쓰는 코드 전부와 입력 파일 전부의 파일별 SHA-256 을 시작 전에 고정하고, 끝난 뒤 다시 대조한다.
# REQUIRE_CLEAN=1 이면 미커밋 변경이 있는 작업 트리에서는 실행하지 않는다(최종 커밋과 산출물의 일치를 보장하려는 용도).
FREEZE_ARGS=(l1="$L1" m1="$M1" g3="$G3" g4="$G4" fv="$FV")
[ -n "$KRXIN" ] && FREEZE_ARGS+=(krx_in="$KRXIN")
LEDGERARG=()
if [ -n "${LINK_LEDGER:-}" ]; then
  FREEZE_ARGS+=(link_ledger="$LINK_LEDGER")
fi
if [ -n "${ENTITY_LEDGER:-}" ]; then
  FREEZE_ARGS+=(entity_ledger="$ENTITY_LEDGER")
fi
if [ "${REQUIRE_CLEAN:-0}" = "1" ] && [ -n "$(git -C "$CODE" status --porcelain -- . 2>/dev/null)" ]; then
  echo "REQUIRE_CLEAN: 미커밋 변경이 있어 중단"; git -C "$CODE" status --short -- . | head -20; exit 4
fi
python3 -W ignore "$CODE/freeze.py" create "$RUN/freeze_inputs.json" "$CODE" "${FREEZE_ARGS[@]}"
# 재개 조건 (FINAL-001 의무 5 + REAUDIT-FIX-001 의무 3): 아래를 모두 만족할 때만 L2 를 건너뛴다.
#   입력·코드 지문 일치 / hash_compare.identical==true 이고 hash_a==hash_b / 필수 산출물 존재 / 산출물 SHA-256 이 기록값과 일치
# 하나라도 어긋나면 이전 L2·해시를 지우고 처음부터 다시 만든다. (이전에는 hash_compare.json 이 '있기만' 하면 재개해, 비교 실패 실행도 재개될 수 있었다.)
if [ -d "$RUN/l2_a" ] || [ -f "$RUN/hash_compare.json" ]; then
  if python3 -W ignore "$CODE/fingerprint.py" resume "$L1" "$RUN" > "$RUN/fingerprint_check.log" 2>&1; then
    echo "L2 재개: 지문·비교 성공·필수 산출물·산출물 해시 모두 일치"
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
  python3 -W ignore "$CODE/fingerprint.py" record "$RUN"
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
if [ -n "${ENTITY_LEDGER:-}" ]; then LEDGERARG=("${KRXARG:--}" "${LINK_LEDGER:--}" "$ENTITY_LEDGER")
elif [ -n "${LINK_LEDGER:-}" ]; then LEDGERARG=("${KRXARG:--}" "$LINK_LEDGER"); elif [ -n "$KRXARG" ]; then LEDGERARG=("$KRXARG"); fi
python3 -W ignore "$CODE/build_store.py" "$RUN/store.duckdb" "$RUN/l2_a" "$M1" "$G3" "$G4" "$FV" "$RUN/holding_firms.csv" "$RUN/guards" "${LEDGERARG[@]}" > "$RUN/store.log"
t2=$(date +%s)
# 실행 중 코드·입력이 바뀌지 않았는지 대조 (바뀌었으면 산출물을 믿을 수 없다)
python3 -W ignore "$CODE/freeze.py" verify "$RUN/freeze_inputs.json" "$CODE" "${FREEZE_ARGS[@]}" > "$RUN/freeze_verify.log" || { echo "동결 대조 실패"; cat "$RUN/freeze_verify.log"; exit 5; }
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
dirty = subprocess.run(["git", "-C", code, "status", "--porcelain", "--", "."], capture_output=True, text=True).stdout.rstrip("\n").splitlines()
fz = json.load(open(run + "/freeze_inputs.json"))
json.dump({"run_id": os.path.basename(run), "code_head": head, "git_clean": not dirty, "dirty_files": dirty, "elapsed_s": t2 - t0,
           "frozen_code_tree_sha256": fz["code"]["tree_sha256"], "frozen_inputs_tree_sha256": {k: v["tree_sha256"] for k, v in fz["inputs"].items()},
           "logical_hash": json.load(open(run + "/hash_a.json")), "output_sha256": dict(sorted(files.items()))}, open(run + "/run_manifest.json", "w"), indent=1)
PY
python3 -W ignore "$CODE/freeze.py" outputs "$RUN" > "$RUN/output_verify.log" || { echo "산출물 해시 대조 실패"; cat "$RUN/output_verify.log"; exit 6; }
echo DONE
