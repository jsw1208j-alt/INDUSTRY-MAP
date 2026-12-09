#!/usr/bin/env bash
# 재생성(regen_g5a.sh) 뒤에 도는 후처리: 제외 원장·지주사 대조표·누수 검사·Gate 5-B 대상·M1 표본 행렬. DART 호출 없음.
# 깨끗한 커밋에서만 실행하고, 어느 커밋에서 돌았는지·산출물 해시를 post_manifest.json 에 남긴다. (REAUDIT-FIX-001 의무 7)
# CLOSEOUT-002: 누수 검사에 원천 절단 재생성(prefix_invariance, --sources) 추가, OLD_STORE 를 주면 수정 전후 변화량(delta_report) 산출.
# 사용: bash post_regen_tools.sh RUN_DIR M1_OUT M1_CODE CORPCODE_PARQUET PILOT_MANIFEST WORK_DIR G3_DIR G4_DIR FIN_VERSIONS_JSON [OLD_STORE]
#   M1_OUT 은 재생성(regen_g5a.sh)에 쓴 M1_DIR 과 같은 디렉터리여야 한다(원천 절단 재생성의 원천).
set -euo pipefail
RUN="$1"; M1OUT="$2"; M1CODE="$3"; CORP="$4"; PILOT="$5"; WORK="$6"; G3="$7"; G4="$8"; FV="$9"; OLD="${10:-}"
CODE="$(cd "$(dirname "$0")" && pwd)"
if [ -n "$(git -C "$CODE" status --porcelain -- . 2>/dev/null)" ]; then echo "미커밋 변경이 있어 중단"; git -C "$CODE" status --short -- . | head; exit 4; fi
P="$RUN/post"; rm -rf "$P"; mkdir -p "$P/exclusion" "$P/gate5b" "$P/m1_matrix"
FZ=(m1_out="$M1OUT" m1_code="$M1CODE" corpcode="$CORP" pilot="$PILOT" run_store="$RUN/store.duckdb" run_guards="$RUN/guards" run_krx="$RUN/krx" run_metrics="$RUN/metrics"
    run_l2="$RUN/l2_a" run_holding="$RUN/holding_firms.csv" g3="$G3" g4="$G4" fv="$FV")
[ -n "$OLD" ] && FZ+=(old_store="$OLD")
python3 -W ignore "$CODE/freeze.py" create "$P/freeze_post_inputs.json" "$CODE" "${FZ[@]}"
python3 -W ignore "$CODE/exclusion_ledger.py" "$RUN/store.duckdb" "$RUN/guards" "$RUN/holding_firms.csv" "$RUN/krx" 2026-12-08 "$P/exclusion" > "$P/exclusion.log"
python3 -W ignore "$CODE/holding_reconcile.py" "$RUN/store.duckdb" "$RUN/l2_a" "$P/holding_revenue_reconciliation.csv" > "$P/holding_reconcile.log"
set +e
python3 -W ignore "$CODE/final_sample_leak_check.py" "$RUN/store.duckdb" "$P/final_sample_leak_check.json" \
  --sources "$CODE" "$WORK/prefix_invariance" "$RUN/l2_a" "$M1OUT" "$G3" "$G4" "$FV" "$RUN/holding_firms.csv" "$RUN/guards" "$RUN/krx" > "$P/leak.log" 2>&1
LEAK_RC=$?
set -e
if [ -n "$OLD" ]; then
  mkdir -p "$P/delta"
  python3 -W ignore "$CODE/delta_report.py" "$OLD" "$RUN/store.duckdb" "$P/delta" > "$P/delta.log"
fi
python3 -W ignore "$CODE/gate5b_targets.py" "$RUN/metrics/identity_grades.csv" "$M1OUT/company_info.json" "$RUN/krx/krx_missing_delisted.csv" "$CORP" "$PILOT" "$P/gate5b" > "$P/gate5b.log"
PYTHONHASHSEED=0 python3 -W ignore "$CODE/m1_matrix.py" "$M1OUT" "$M1CODE" "$RUN/guards" "$RUN/holding_firms.csv" "$P/exclusion/exclusion_ledger.csv" "$RUN/store.duckdb" "$WORK" "$P/m1_matrix" > "$P/m1_matrix.log"
python3 -W ignore "$CODE/freeze.py" verify "$P/freeze_post_inputs.json" "$CODE" "${FZ[@]}" > "$P/freeze_post_verify.log" || { echo "후처리 동결 대조 실패"; cat "$P/freeze_post_verify.log"; exit 5; }
python3 - "$P" "$CODE" "$LEAK_RC" <<'PY'
import hashlib, json, os, subprocess, sys
p, code, rc = sys.argv[1], sys.argv[2], int(sys.argv[3])
def sha(f):
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""): h.update(c)
    return h.hexdigest()
files = {os.path.relpath(os.path.join(d, f), p): sha(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs if f != "post_manifest.json"}
head = subprocess.run(["git", "-C", code, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
dirty = subprocess.run(["git", "-C", code, "status", "--porcelain", "--", "."], capture_output=True, text=True).stdout.splitlines()
json.dump({"code_head": head, "git_clean": not dirty, "leak_check_exit_code": rc, "output_sha256": dict(sorted(files.items()))}, open(os.path.join(p, "post_manifest.json"), "w"), indent=1)
PY
echo "POST DONE leak_rc=$LEAK_RC"
exit $LEAK_RC
