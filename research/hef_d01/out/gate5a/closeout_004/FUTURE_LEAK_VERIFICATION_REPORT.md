# 미래정보 누출 검증 보고서 (`HEF-D01-G5A-CLOSEOUT-004`)

## 1. E2E 원천 절단 Prefix Invariance 검증 (`prefix_invariance.py`)
전체 원천으로 구축한 최종 저장소(`run_a/store.duckdb`)와, 각 기준일 `t` 이후의 모든 공시·재무·지주사 원천을 물리적으로 제거하고 `build_store.py`부터 처음부터 다시 구축한 절단 저장소의 시점 `t` 조회 결과(`value_asof`, `strict_value_asof`, `strict_listed_value_asof`, `entity_class_asof` 전 열)를 행 다중집합 단위로 비교했습니다.

| 기준일 `t` | `entity_class_asof` 행 수 | `value_asof` 행 수 | `strict_value_asof` 행 수 | `strict_listed_value_asof` 행 수 | 차이 행 수 (`diff_rows`) | 양성 대조 (`positive_control`) | 증거 파일 |
|---|---:|---:|---:|---:|---:|---:|---|
| `2017-06-30` | 418 | 176,304 | 170,899 | 170,899 | **0** | **1 (탐지)** | `e2e_prefix_2017-06-30.json` |
| `2020-12-31` | 492 | 793,710 | 771,732 | 771,248 | **0** | **1 (탐지)** | `e2e_prefix_2020-12-31.json` |
| `2023-12-31` | 545 | 1,406,865 | 1,373,509 | 1,371,479 | **0** | **1 (탐지)** | `e2e_prefix_2023-12-31.json` |
| `2026-12-07` | 560 | 2,180,543 | 2,139,278 | 2,139,278 | **0** | **1 (탐지)** | `e2e_prefix_2026-12-07.json` |

- **합계**: 4개 기준일 × 4개 PIT 조회 매크로 전체 **`total_diff_rows = 0`**, **`controls_undetected = []`**.

## 2. PIT·QC 전수 누수 항목 및 양성 대조 (`final_sample_leak_check.py`)
- 실행 파일: `leak_check_part1.json` (`2017-06-30`, `2020-12-31`)
- 전역 검사 `leak_currency_basis_global`: **0건**
- PIT 누수 9항목 + QC 누수 7항목 + `leak_sample_selection_diff`: **전 항목 0건** (`total_leaks = 0`)
- 양성 대조 (`positive_controls`, 17항목): **17/17 탐지 성공** (`controls_undetected = []`, `controls_skipped = []`)

## 3. 공시 시점 정합성 및 신규 반례 검증 (Section 4.B)
1. **공시일 불일치 90건**: `M1/filings_periodic.json` 전체 26,658건 중 `rcept_no[:8] != filed_date` 90건 전원이 `filing_evidence.PUBLICATION_EVIDENCE` (90건, 원문 SHA-256 포함)에 등재되어 있으며 `pub_dt < rcept_no[:8]` 역전 사례 0건 확인.
2. **동일일 다중 공시**: M1 561개사 기준 406그룹(`기재정정` 포함 360그룹, `첨부정정/첨부추가` 전용 46그룹). `기재정정` 동일일 원본 306건은 `U / SAME_DAY_AMENDMENT` 격리, 첨부 전용 41건은 `A2R` 보존 확인.
3. **미검증 접수일 충돌 반례 (`CLOSEOUT-004-D2`)**: `test_e2e_unverified_receipt_conflict_prefix_invariant` 반례 시험이 `versioning._grade()` 및 `build_store.py`의 `publication_verified` 누락으로 인한 Prefix Invariance 붕괴를 실증 검출 → 수정 후 0행 차이 확인.
4. **결산월 변경·단축 사업연도 반례 (`CLOSEOUT-004-D1`)**: 현재 `company_info.acc_mt`를 전혀 참조하지 않고 직전 검증 사업보고서(`filed_date <= own_filed`)만으로 단축 사업연도(`SHORT_FISCAL_PERIOD`, 1,793행)와 비12월 반기(`NON_DEC_FISCAL_YEAR_INTERIM`, 96행)를 인과적으로 격리하여 100% Prefix Invariance 유지.
