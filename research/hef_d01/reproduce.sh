#!/usr/bin/env bash
# HEF-D01 깨끗한 환경 재현: Release 원본만으로 L1·L2 재생성 후 논리 해시 출력
# 사용: bash reproduce.sh WORK_DIR   (코드 디렉터리에서 실행, gh 인증 필요)
set -euo pipefail
W="$1"; CODE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$W/raw" "$W/out"
start=$(date +%s)
gh api repos/jsw1208j-alt/industry-map/releases/tags/dart-bulk-raw-v1.0 -q '.assets[] | "\(.id) \(.name)"' > "$W/assets.txt"
while read -r id name; do
  gh api -H 'Accept: application/octet-stream' "repos/jsw1208j-alt/industry-map/releases/assets/$id" > "$W/raw/$name"
done < "$W/assets.txt"
dl=$(date +%s)
FILES=$(cd "$W/raw" && ls 20??_?Q_{BS,PL,CF,CE}_*.zip | grep -v '\.1\.zip$')
python3 -W ignore "$CODE/run_parse.py" "$W/raw" "$W/out" $FILES > "$W/parse.log"
p=$(date +%s)
python3 -W ignore "$CODE/build_l2.py" "$W/out" "$W/l2" > "$W/l2.log"
l=$(date +%s)
python3 -W ignore "$CODE/logical_hash.py" "$W/out" "$W/l2" > "$W/logical_hash.json"
echo "{\"download_s\": $((dl-start)), \"parse_s\": $((p-dl)), \"l2_s\": $((l-p)), \"total_s\": $(( $(date +%s)-start ))}" > "$W/timing.json"
