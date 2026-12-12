# HEF-D01 Gate 5-A CLOSEOUT-006 재현 지침 (`REPRODUCE.md`)

- **브랜치**: `research/g5a-closeout-006-20261212`
- **기준 커밋**: `33270392b47f1e39a720264fab2f84376bd6992a` (`research/g5a-closeout-005-20261212`)
- **Python 환경**: Python 3.12, `polars==2.2.0`, `pyarrow==26.0.1`, `duckdb==2.0.1`, `beautifulsoup4==4.15.0`

## 1. 전체 회귀시험 (210건)

```bash
POLARS_MAX_THREADS=2 OPENBLAS_NUM_THREADS=1 \
  python3 -W ignore -m unittest discover -s research/hef_d01 -p 'test_*.py' -v \
  > research/hef_d01/out/gate5a/closeout_006/regression_210.txt 2>&1
```

## 2. 이중 DuckDB 저장소 구축 (`store_a`, `store_b`)

```bash
mkdir -p /home/antigravity/hef_d01_runs/closeout_006
for run in a b; do
  POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/build_store.py \
    /home/antigravity/hef_d01_runs/closeout_006/store_${run}.duckdb \
    /home/antigravity/hef_d01_runs/run_${run}/l2 \
    /home/antigravity/hef_d01_inputs/m1 \
    research/hef_d01/out/gate3 \
    research/hef_d01/out/gate4 \
    /home/antigravity/hef_d01_inputs/fv/fin_versions.json \
    /home/antigravity/hef_d01_runs/run_${run}/holding_firms.csv \
    /home/antigravity/hef_d01_runs/run_${run}/guards \
    research/hef_d01/out/gate5a/krx \
    > research/hef_d01/out/gate5a/closeout_006/store_${run}.log
done
```

## 3. 2026-12-07 PIT/QC 누수 검사 (양성 대조군 17/17 포함)

```bash
POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/final_sample_leak_check.py \
  /home/antigravity/hef_d01_runs/closeout_006/store_a.duckdb \
  research/hef_d01/out/gate5a/closeout_006/leak_check_2026-12-07.json \
  2026-12-07
```

## 4. E2E 접두 불변성 검증 (신규 반례 경계일 `2016-06-01` + 기존 3개 기준일)

```bash
mkdir -p /tmp/e2e_c006
for dt in 2016-06-01 2017-06-30 2020-12-31 2023-12-31; do
  POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python3 -W ignore research/hef_d01/prefix_invariance.py \
    --code research/hef_d01 \
    --full /home/antigravity/hef_d01_runs/closeout_006/store_a.duckdb \
    --work /tmp/e2e_c006 \
    --out research/hef_d01/out/gate5a/closeout_006/e2e_prefix_${dt}.json \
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

## 5. 매니페스트 무결성 검증

```bash
sha256sum -c research/hef_d01/out/gate5a/closeout_006/MANIFEST.sha256
```
