# HEF-D01-G5A-CLOSEOUT-004 전체 작업 재현 방법 (REPRODUCE)

DART API 호출 0회, 유료 API 호출 0회, API 키 불필요.

## 1. 코드 및 환경 준비
```bash
git clone https://github.com/jsw1208j-alt/INDUSTRY-MAP.git && cd INDUSTRY-MAP
git checkout research/g5a-closeout-004-20261211
pip install --user polars==2.2.0 pyarrow==26.0.1 duckdb==2.0.1 pandas beautifulsoup4==4.15.0
```
- 참고: 본 검증 환경은 Python 3.12.16 (기존 동결 `requirements_pinned.txt`는 Python 3.13.18). 핵심 라이브러리 버전(`polars 2.2.0`, `pyarrow 26.0.1`, `duckdb 2.0.1`, `beautifulsoup4 4.15.0`)은 100% 일치.

## 2. 회귀시험 (201/201 PASS)
```bash
cd research/hef_d01
POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 python3 -W ignore -m unittest discover -s . -p 'test_*.py' -v
```

## 3. 동결 입력 복원 (Git 브랜치 + GitHub Release)
```bash
mkdir -p /home/antigravity/hef_d01_inputs/{fv,m1,raw,l1}
git show origin/hef-t01/reopen-pit:data/pit/fin_versions.json > /home/antigravity/hef_d01_inputs/fv/fin_versions.json
git archive origin/research/m1-data research/m1/out | tar -x --strip-components=3 -C /home/antigravity/hef_d01_inputs/m1
gh release download dart-bulk-raw-v1.0 -R jsw1208j-alt/INDUSTRY-MAP -D /home/antigravity/hef_d01_inputs/raw -p '20??_?Q_*_*.zip' --skip-existing
rm -f /home/antigravity/hef_d01_inputs/raw/*.1.zip
FILES=$(cd /home/antigravity/hef_d01_inputs/raw && ls 20??_?Q_{BS,PL,CF,CE}_*.zip)
POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/run_parse.py /home/antigravity/hef_d01_inputs/raw /home/antigravity/hef_d01_inputs/l1 $FILES
```
- 복원된 322개 L1 Parquet은 `out/gate5a/closeout/run/freeze_inputs.json` 기준 **322/322 바이트 SHA-256 일치**.
- `g3` (`research/hef_d01/out/gate3`), `g4` (`research/hef_d01/out/gate4`), 파생 KRX (`research/hef_d01/out/gate5a/krx`)는 저장소 내 동결본 사용.

## 4. 전체 파이프라인 2회 독립 재생성 (`run_a`, `run_b`)
```bash
for TAG in run_a run_b; do
  R="/home/antigravity/hef_d01_runs/$TAG"; mkdir -p "$R"
  POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/build_l2.py /home/antigravity/hef_d01_inputs/l1 "$R/l2"
  POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/logical_hash.py /home/antigravity/hef_d01_inputs/l1 "$R/l2" > "$R/hash.json"
  POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/holding_split.py /home/antigravity/hef_d01_inputs/l1 "$R/holding_firms.csv"
  POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/quarantine_guards.py /home/antigravity/hef_d01_inputs/l1 "$R/l2" "$R/guards"
  POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/build_store.py "$R/store.duckdb" "$R/l2" /home/antigravity/hef_d01_inputs/m1 research/hef_d01/out/gate3 research/hef_d01/out/gate4 /home/antigravity/hef_d01_inputs/fv/fin_versions.json "$R/holding_firms.csv" "$R/guards" research/hef_d01/out/gate5a/krx
done
```
- 기대 결과: `run_a/hash.json == run_b/hash.json == out/gate5a/closeout/run/hash_a.json` (5/5 일치), DuckDB 16개 테이블 비교 차이 **0행**.

## 5. E2E 원천 절단 Prefix Invariance 및 누수 검사
```bash
for T in 2017-06-30 2020-12-31 2023-12-31 2026-12-07; do
  POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/prefix_invariance.py \
    --code research/hef_d01 --full /home/antigravity/hef_d01_runs/run_a/store.duckdb \
    --work "/home/antigravity/hef_d01_runs/prefix_$T" \
    --out "research/hef_d01/out/gate5a/closeout_004/e2e_prefix_$T.json" \
    --l2 /home/antigravity/hef_d01_runs/run_a/l2 --m1 /home/antigravity/hef_d01_inputs/m1 \
    --g3 research/hef_d01/out/gate3 --g4 research/hef_d01/out/gate4 \
    --fv /home/antigravity/hef_d01_inputs/fv/fin_versions.json \
    --hold /home/antigravity/hef_d01_runs/run_a/holding_firms.csv \
    --guards /home/antigravity/hef_d01_runs/run_a/guards \
    --krx research/hef_d01/out/gate5a/krx "$T"
done
```
- 기대 결과: 4개 기준일 모두 `diff_rows=0`, `positive_control_diff=1`.
