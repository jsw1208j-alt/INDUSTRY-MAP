#!/usr/bin/env bash
# Gate 5-B 요청 실행 (GitHub Actions 에서만). 키는 DART_API_KEY 환경변수(저장소 비밀값)로만 받는다. set -x 금지.
set -euo pipefail
REQ="${1:-research/hef_d01/g5b/requests/current.json}"
G=research/hef_d01/g5b
L=research/hef_d01/out/gate5b_collection
RAW="${RUNNER_TEMP:-/tmp}/g5b_raw"
mkdir -p "$RAW"
j() { python3 -I -c "import json,sys;d=json.load(open('$REQ'));v=d.get('$1','$2');print(','.join(v) if isinstance(v,list) else (str(v).lower() if isinstance(v,bool) else v))"; }
MODE=$(j mode list); CLASSES=$(j classes ""); CORPS=$(j corp_codes ""); LIMIT=$(j limit 0)
MAXC=$(j max_calls 200); BATCH=$(j batch_tasks 100); RECEIPTS=$(j receipts ""); RESUME_TEST=$(j resume_test false)
LABEL=$(j label "$MODE")
# 여러 날 이어 도는 실행: 한 실행 안의 작업(job)마다 실행 번호를 따로 매겨 묶음 이름·원장이 겹치지 않게 한다
if [ -n "${G5B_JOB:-}" ]; then export GITHUB_RUN_ID="${GITHUB_RUN_ID}-j${G5B_JOB}"; LABEL="${LABEL}_j${G5B_JOB}"; fi
WAIT_NEXT_DAY=$(j wait_next_day false)
WORKERS=$(j workers 1); TBUDGET=$(j time_budget_min 0); PEVERY=$(j progress_every 50)
# 시간 한도: 작업 최대 330분 안에 마지막 묶음 저장·점검까지 끝내도록, 새 호출은 이 시각 전까지만 시작
DEADLINE=""; [ "$TBUDGET" != 0 ] && DEADLINE=$(date -u -d "+${TBUDGET} min" +%Y-%m-%dT%H:%M:%SZ)
git config user.name "g5b-bot"; git config user.email "g5b-bot@users.noreply.github.com"

save() {  # 영구 저장 확인 후에만 원장·체크포인트를 커밋
  local tag="$1"
  if python3 -I $G/persist.py --raw "$RAW" --ledger-dir "$L" --label "$tag" --branch "$GITHUB_REF_NAME"; then
    git add "$L"
    git commit -q -m "G5B $tag: 원천 수집 배치 저장 (run $GITHUB_RUN_ID) [skip ci]" || true
    for i in 1 2 3; do git pull -q --rebase origin "$GITHUB_REF_NAME" && git push -q origin HEAD:"$GITHUB_REF_NAME" && break; sleep 5; done
  else
    echo "영구 저장 검증 실패: 이번 배치 원장은 커밋하지 않음"; git checkout -- "$L" || true; exit 1
  fi
}

args=("$MODE" --raw "$RAW" --ledger-dir "$L")
if [ "$MODE" = list ]; then args+=(--universe "$L/G5B_TARGET_UNIVERSE.csv"); else args+=(--receipts "$RECEIPTS" --workers "$WORKERS" --progress-every "$PEVERY"); [ -n "$DEADLINE" ] && args+=(--deadline-utc "$DEADLINE"); fi
[ -n "$CLASSES" ] && args+=(--classes "$CLASSES")
[ -n "$CORPS" ] && args+=(--corp-codes "$CORPS")
[ "$LIMIT" != 0 ] && args+=(--limit "$LIMIT")

remaining=$MAXC; b=0
# 한국 시간 하루 호출 상한(daily_cap). 같은 키를 쓰는 다른 수집 작업 몫을 남기려고 G5B 호출만 센다.
DAILY=$(j daily_cap 0)
if [ "$DAILY" != 0 ]; then
  used_today=$(python3 -I $G/daily_usage.py "$L/G5B_RUNS.jsonl")
  room=$((DAILY-used_today)); [ "$room" -lt "$remaining" ] && remaining=$room
  echo "오늘(한국 시간) G5B 사용 ${used_today}회, 상한 ${DAILY}회, 이번 실행 최대 ${remaining}회"
  if [ "$remaining" -le 0 ]; then
    echo "오늘 상한을 다 써서 수집하지 않음"
    if [ "$WAIT_NEXT_DAY" = true ]; then  # 다음 작업이 새 날 몫으로 시작하도록 한국 시간 자정(+3분)까지 기다림(최대 300분)
      secs=$(python3 -I -c "import datetime as d;n=d.datetime.now(d.timezone.utc);t=n.replace(hour=15,minute=3,second=0,microsecond=0);t=t if t>n else t+d.timedelta(days=1);print(min(int((t-n).total_seconds()),18000))")
      echo "한국 시간 자정까지 ${secs}초 대기"; sleep "$secs"
    fi
    exit 0
  fi
fi
if [ "$RESUME_TEST" = true ]; then   # 중단 후 재개 시험: 일부러 7회에서 끊고 저장한 뒤 이어서 진행
  python3 -I $G/collect.py "${args[@]}" --max-calls 7
  used=$(python3 -I -c "import json;print(json.load(open('$L/last_run.json'))['calls'])")
  remaining=$((remaining-used)); b=$((b+1)); save "${LABEL}_b$(printf %04d $b)_interrupted"
fi
while [ "$remaining" -gt 0 ]; do
  b=$((b+1))
  python3 -I $G/collect.py "${args[@]}" --max-calls "$remaining" --batch-tasks "$BATCH"
  read used called stop < <(python3 -I -c "import json;d=json.load(open('$L/last_run.json'));print(d['calls'],d['tasks_called'],'x'+d['stop_reason'].split(':')[0])")
  remaining=$((remaining-used))
  save "${LABEL}_b$(printf %04d $b)"
  [ "$called" = 0 ] && break
  [ "$stop" != x ] && break
done
# 마지막 점검 결과도 커밋(실패해도 기록은 남긴다)
python3 -I $G/verify.py --ledger-dir "$L" >> "$GITHUB_STEP_SUMMARY" || echo "무결성 점검 불일치 있음(보고서 참조)"
git add "$L"; git commit -q -m "G5B ${LABEL}: 무결성 점검 결과 (run $GITHUB_RUN_ID) [skip ci]" || true
for i in 1 2 3; do git pull -q --rebase origin "$GITHUB_REF_NAME" && git push -q origin HEAD:"$GITHUB_REF_NAME" && break; sleep 5; done
