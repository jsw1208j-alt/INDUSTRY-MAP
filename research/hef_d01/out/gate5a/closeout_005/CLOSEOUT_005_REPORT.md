# HANDARI Gate 5-A 수정 완료 보고서 (`HEF-D01-G5A-CLOSEOUT-005`)

- **지시서**: `HEF-D01-G5A-CLOSEOUT-005` (독립감사 `HEF-D01-G5A-INDEPENDENT-AUDIT-004` 후속 수정)
- **제출 상태**: **`FIXED_PENDING_INDEPENDENT_AUDIT`** (7개 독립감사 지적사항 `IA-004-01`~`IA-004-07` 전수 수정 및 재검증 완료; 기존 외부 자료·키 교체 차단 3건은 CEO 조치 대기, Gate 5-B 미착수, 자체 최종 승인 없음)
- **기준 커밋(무수정 보존)**: `cc35b51de61b03845d9b8abb9cd66d3f017ad005` (`research/g5a-closeout-004-20261211`), `b21fdf3fb5139708ccb2bda0c1e41c1c2bbccaf7` (`research/g5a-receipt-date-audit-20261211`)
- **후속 작업 브랜치**: `research/g5a-closeout-005-20261212`
- **신규 DART / 유료 API 호출**: **0회** | **main 병합**: **없음**

## 1. 독립감사 지적 7건 수정 및 실데이터 검증 결과

| 결함 번호 | 중요도 | 수정 내용 | 실데이터 영향 측정 | 신규 반례 회귀시험 |
|---|---|---|---|---|
| `IA-004-01` | P0 | `build_store.py`에서 `holding_known_from`은 ① 검증된 `evidence_rcept_no` (`VERIFIED_EVIDENCE_RECEIPT`) 또는 ② 해당 기간 정정 없는 단일 원공시(`count=1 AND NOT has_amend_tag`, `FIRST_FILING_OF_EVIDENCE_PERIOD`)일 때만 부여. 정정 공시가 존재하는 기간은 `NULL` (`AMENDED_EVIDENCE_PERIOD_UNCONFIRMED`)로 격리(사후 QC 전용). | M1 지주사 16개사 중 정정 이력 있는 **6개사**(`002790`, `003550`, `017810`, `034730`, `096770`, `241560`) 임의 최초 공시일 부여 중단; 단일 무정정 **10개사**만 확정 | `test_IA_004_01_amended_holding_evidence_period_not_assigned_first_filing` |
| `IA-004-02` | P0 | `build_store.py` `source_period()`에서 직전 사업보고서가 없는 최초 사업보고서(`11011`)는 `period_start == YYYY-01-01` 또는 동년 1분기(`YYYY.03`) 검증 공시가 없으면 통과 금지. `est_dt > YYYY0101`은 `SHORT_INITIAL_FISCAL_PERIOD`, 그 외 미확정은 `UNCONFIRMED_INITIAL_FISCAL_LENGTH`로 격리. | `SHORT_INITIAL_FISCAL_PERIOD` **3,530행**(설립연도 단축 결산 42개사, `lottereit 2019`·`lgensol 2020` 등) + `UNCONFIRMED_INITIAL_FISCAL_LENGTH` **9,430행** = 총 **12,960행** 추가 격리 | `test_IA_004_02_initial_annual_without_prior_quarantined` |
| `IA-004-03` | P1 | `VALUE_ASOF_SQL`의 `lf` CTE를 `QUALIFY row_number() OVER (PARTITION BY corp_code, period_end ORDER BY filed_date DESC, rcept_no DESC) = 1`로 변경해 `latest_filed`·`latest_rcept`를 동일 행에서 선택하고 `(lf.latest_filed, lf.latest_rcept) > (r.available_at, r.top_rcept)` 튜플 비교로 교체. | 공표일과 접수번호 순서가 역전된 최신 공표본의 오차단 제거 | `test_IA_004_03_publication_date_vs_rcept_no_reversal_not_falsely_blocked` |
| `IA-004-04` | P1 | `final_sample_leak_check.py` `selection_diff()`를 `collections.Counter` 행 다중집합 대칭차로 교체하고, 대용량 표본 비교(`selection_diff_vs_truncated`)에 DuckDB `EXCEPT ALL` 다중집합 대칭차 적용. | `[("기업A",)]` vs `[("기업A",), ("기업A",)]` 차이 `1` 정확 탐지 | `test_IA_004_04_selection_diff_detects_duplicate_rows` |
| `IA-004-05` | P1 | `final_sample_leak_check.py`에 `passed(res)` 추가하여 `total_leaks == 0 and not controls_undetected and not controls_skipped`를 모두 충족할 때만 종료 코드 `0` 반환. | `controls_skipped` 1건 이상 시 `False` / 종료 코드 `3` 보장 | `test_IA_004_05_skipped_controls_fail_passed_check` |
| `IA-004-06` | P0 | 아래 2절의 원천별 검증 범위를 명문화하고, 비절단 원천 7종(`company_info`, `G3`, `G4`, `KRX`, `L2`, `guards`, `holding`) + 미래 공시 전체에 미래정보 변이를 주입하는 독립 변이 시험 추가. | 7종 원천 동시 미래 변이 주입 시 과거 PIT 4개 매크로 차이 **0행** | `test_IA_004_06_future_mutations_across_all_sources_preserve_past_pit` |
| `IA-004-07` | P1 | 수정 코드 기준 `closeout_005/store_a.duckdb`에 대해 `2026-12-07` PIT/QC 전수 누수 검사 완료 및 원시 JSON·로그·양성 대조군 보존. | `leak_check_2026-12-07.json`: **`total_leaks=0`**, `controls_undetected=[]`, `controls_skipped=[]`, **17/17 양성 대조군 탐지** | `leak_check_2026-12-07.json` (`exit=0`) |

## 2. E2E 원천별 절단·변이 불변성 검증 범위 (`IA-004-06`)

| 원천 | `prefix_invariance.py` 처리 | 미래 변이 독립성 검증 (`test_IA_004_06`) |
|---|---|---|
| `filings_periodic.json` | 기준일 `t` 미만 물리 절단 | 미래 정정·신규 법인 공시 주입 → 과거 PIT 차이 0행 |
| `fshist/*.json.gz` | 기준일 `t` 미만 물리 절단 | 미래 보고서 절단 검증 |
| `xbrl_restored.json` | 기준일 `t` 미만 물리 절단 | 미래 XBRL 절단 검증 |
| `holding_firms.csv` | 근거 기간 `< t` 절단 + `IA-004-01` 정정기간 격리 | 미래 지주사 전환 주입 → 과거 PIT 차이 0행 |
| `company_info.json` | 비절단 (현재 스냅샷) | `acc_mt`/`induty_code`/`corp_cls`/`corp_name` 변이·신규 법인 주입 → 과거 PIT 차이 0행 |
| `G3 corp_code_links.csv` | 비절단 (현재 스냅샷) | `corp_name`/`bulk_last_seen` 변이 → 과거 PIT 차이 0행 |
| `G4 identity_grades.csv` | 비절단 (현재 스냅샷) | 전 등급 `CONFLICT` 변이 → 과거 PIT 차이 0행 (`qc_strict` 전용) |
| `KRX krx_listing_intervals.csv` | 시점 구간 필터(`start <= t < end`) | 미래 상장·폐지 이력 주입 → 과거 `strict_listed_value_asof(t)` 차이 0행 |
| `L2 values/*.parquet` | 비절단 (`bulk_latest` 비PIT 전용) | L2 금액 999배 변이 → 과거 PIT 차이 0행 |
| `guards` (사후 QC 원장) | 비절단 (`qc_strict` 전용) | 사후 회계 격리 주입 → 과거 `strict_value_asof(t)` 차이 0행 |

## 3. 최종 재검증 요약 (수정 코드 기준)
- **전체 회귀시험**: **207/207 PASS** (`78.97s`, `regression_207.txt`, 기존 201 + 신규 6).
- **이중 `store.duckdb` 재구축 (`store_a` vs `store_b`)**: **16/16 DuckDB 테이블 차이 0행** (`duckdb_double_build_compare.json`).
- **E2E 원천 절단 Prefix Invariance (수정 코드 기준 재실행)**:
  - `2017-06-30`: **`diff_rows=0`, `control=1`** (`strict_listed_value_asof` 169,121행)
  - `2020-12-31`: **`diff_rows=0`, `control=1`** (`strict_listed_value_asof` 765,081행)
  - `2023-12-31`: **`diff_rows=0`, `control=1`** (`strict_listed_value_asof` 1,361,886행)
- **`2026-12-07` PIT/QC 전수 누수 검사 (`IA-004-07`)**: **`total_leaks=0`, `controls_undetected=[]`, `controls_skipped=[]`**, 양성 대조군 **17/17 탐지** (`leak_check_2026-12-07.json`).

## 4. 기존 외부 차단 항목 현황 (CEO 조치 대기 — 본 코드 수정 범위 외)
1. `CLOSEOUT-004-B1`: ChatGPT Work 5개 ZIP(~1.64GB)·후보 DB 및 `krx_in` 원본 `.xls` 3건 확보.
2. `CLOSEOUT-004-B2`: 삼성전자 10건·효성 27건 공시 원문 HTML 확보 또는 승인.
3. `G5A2-A11` (`OI-07`): 기존 노출 DART API 키 폐기·교체 증명.
