# 원본 데이터 무결성 검증 보고서 (`HEF-D01-G5A-CLOSEOUT-004`)

## 1. 동결 입력 938파일 독립 검증 결과 (`out/gate5a/closeout/run/freeze_inputs.json` 대조)

| 입력 그룹 | 동결 기준 파일 수 | 확보·복원 출처 | SHA-256 일치 | 상태 | 비고 |
|---|---:|---|---|---|---|
| `fv` | 1 | `origin/hef-t01/reopen-pit:data/pit/fin_versions.json` | **1/1 (트리 해시 일치)** | **VERIFIED** | `2280c2f5...` |
| `m1` | 585 | `origin/research/m1-data:research/m1/out` | **585/585 (트리 해시 일치)** | **VERIFIED** | `71a4ac2f...` |
| `g3` | 10 (데이터 9 + 로그 1) | `research/hef_d01/out/gate3/` | **9/9 데이터 일치** | **VERIFIED** | 미포함 1건은 실행 로그 `run.out` |
| `g4` | 15 (데이터 14 + 로그 1) | `research/hef_d01/out/gate4/` | **14/14 데이터 일치** | **VERIFIED** | 미포함 1건은 실행 로그 `metrics.out` |
| `l1` | 324 (Parquet 322 + 로그 2) | GitHub Release `dart-bulk-raw-v1.0` (176 ZIP → `run_parse.py`) | **322/322 Parquet 바이트 100% 일치** | **VERIFIED** | `values` 132 + `rows` 176 + `quarantine` 14 |
| `krx_in` | 3 | 미보존 (이용약관 미확인으로 Git 미포함) | **0/3 (원본 미확보)** | **BLOCKED** | 파생 산출물 `out/gate5a/krx/` 6건은 저장소에 존재 |

## 2. ChatGPT Work 환경 산출물 접근 가능성 점검
- **동결 입력 ZIP 5개 (~1.64GB), 후보 DuckDB, `pilot100_filings.json` 및 `public_cache` HTML**: ChatGPT Work 임시 샌드박스 외부(GitHub 저장소·Release·Actions 아티팩트·본 VM)에 보존되어 있지 않음 → **`CLOSEOUT-004-B1 (BLOCKED)`**로 명시 기록.
- **대체 독립 복원 증거**: GitHub Release `dart-bulk-raw-v1.0` (176개 BS/PL/CF/CE 원본 ZIP)로부터 `run_parse.py`를 처음부터 실행하여 L1 Parquet **322/322개 바이트 단위 SHA-256 일치**를 독립 재현함.

## 3. 2회 독립 재생성 무결성 (`run_a` vs `run_b`)
- **L1/L2 논리 해시 (`logical_hash_compare.json`)**: `core_long`, `l1_quarantine`, `l1_rows`, `l1_values`, `l2_values` 5/5 데이터셋 일치 (기존 동결 기준 `closeout/run/hash_a.json`과도 5/5 일치).
- **DuckDB 16개 테이블 비교 (`duckdb_double_build_compare.json`)**: `fact_version`(2,209,086행), `card_version`(110,584행), `filing`(26,658행), `entity`(3,120행) 등 **16개 테이블 전체 차이 0행** (`total_diff_rows = 0`).
- **최종 재현 가능 DuckDB 경로 (VM 보존)**: `/home/antigravity/hef_d01_runs/run_a/store.duckdb` (대용량 바이너리이므로 Git 미커밋, `REPRODUCE.md` 명령으로 동일 재현 가능).
