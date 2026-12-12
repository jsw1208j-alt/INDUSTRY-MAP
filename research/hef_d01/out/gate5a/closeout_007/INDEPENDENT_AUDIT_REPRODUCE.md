# 독립감사실 재현 지침 (`INDEPENDENT_AUDIT_REPRODUCE.md`)

- **대상 지시서**: `HEF-D01-G5A-CLOSEOUT-007`
- **브랜치**: `research/g5a-closeout-007-final-20261212`
- **기준 커밋**: `cf405034e90f0cb69aafc0c78db185935463bfa6`
- **실행 환경**: Python 3.12, `polars==2.2.0`, `pyarrow==26.0.1`, `duckdb==2.0.1`, `beautifulsoup4==4.15.0`

## 1. 매니페스트 무결성 검증

```bash
sha256sum -c research/hef_d01/out/gate5a/closeout_007/MANIFEST.sha256
```

## 2. 전체 회귀시험 및 반례 시험 (214건)

```bash
POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 \
  python3 -W ignore -m unittest discover -s research/hef_d01 -p 'test_*.py' -v \
  > research/hef_d01/out/gate5a/closeout_007/regression_214.txt 2>&1
```

## 3. 이중 DuckDB 저장소 구축 (`store_a`, `store_b`)

```bash
mkdir -p /home/antigravity/hef_d01_runs/closeout_007
for run in a b; do
  POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/build_store.py \
    /home/antigravity/hef_d01_runs/closeout_007/store_${run}.duckdb \
    /home/antigravity/hef_d01_runs/run_${run}/l2 \
    /home/antigravity/hef_d01_inputs/m1 \
    research/hef_d01/out/gate3 \
    research/hef_d01/out/gate4 \
    /home/antigravity/hef_d01_inputs/fv/fin_versions.json \
    /home/antigravity/hef_d01_runs/run_${run}/holding_firms.csv \
    /home/antigravity/hef_d01_runs/run_${run}/guards \
    research/hef_d01/out/gate5a/krx \
    > research/hef_d01/out/gate5a/closeout_007/store_${run}.log
done
```

## 4. P1-01 정확한 저장소 재현성 검증 (체크포인트 재개 가능)

```bash
python3 -W ignore research/hef_d01/verify_store_reproducibility.py \
  /home/antigravity/hef_d01_runs/closeout_007/store_a.duckdb \
  /home/antigravity/hef_d01_runs/closeout_007/store_b.duckdb \
  --out research/hef_d01/out/gate5a/closeout_007/store_reproducibility_exact.json \
  --state-dir /tmp/repro_state_007 \
  --l2-a /home/antigravity/hef_d01_runs/run_a/l2 \
  --l2-b /home/antigravity/hef_d01_runs/run_b/l2 \
  --memory-limit 2GB \
  --threads 2
```

## 5. 2026-12-07 PIT/QC 미래정보 누출 검사 (양성 대조군 17/17 포함)

```bash
POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/final_sample_leak_check.py \
  /home/antigravity/hef_d01_runs/closeout_007/store_a.duckdb \
  research/hef_d01/out/gate5a/closeout_007/leak_check_2026-12-07.json \
  2026-12-07
```

## 6. 4개 기준일 E2E 접두 불변성 검증 (`research_eligible_*` 포함)

```bash
mkdir -p /tmp/e2e_c007
for dt in 2016-06-01 2017-06-30 2020-12-31 2023-12-31; do
  POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/prefix_invariance.py \
    --code research/hef_d01 \
    --full /home/antigravity/hef_d01_runs/closeout_007/store_a.duckdb \
    --work /tmp/e2e_c007 \
    --out research/hef_d01/out/gate5a/closeout_007/e2e_prefix_${dt}.json \
    --l2 /home/antigravity/hef_d01_runs/run_a/l2 \
    --m1 /home/antigravity/hef_d01_inputs/m1 \
    --g3 research/hef_d01/out/gate3 \
    --g4 research/hef_d01/out/gate4 \
    --fv /home/antigravity/hef_d01_inputs/fv/fin_versions.json \
    --hold /home/antigravity/hef_d01_runs/run_a/holding_firms.csv \
    --guards /home/antigravity/hef_d01_runs/run_a/guards \
    --krx research/hef_d01/out/gate5a/krx \
    $dt
done
```
