# HANDARI Gate 5-A CLOSEOUT-006 완료 보고서

- **문서번호**: `HEF-D01-G5A-CLOSEOUT-006`
- **제출 상태**: **`FIXED_PENDING_INDEPENDENT_AUDIT`** (자체 종결 금지, Gate 5-B 미착수)
- **기준 커밋 (보존)**: `33270392b47f1e39a720264fab2f84376bd6992a` (`research/g5a-closeout-005-20261212`)
- **후속 작업 브랜치**: `research/g5a-closeout-006-20261212`
- **최종 판정 원칙**: 외부 차단 항목(`B1`, `B2`, `A11`) 별도 관리 및 독립감사실 최종 검증 전까지 자체 승인 금지

---

## 1. 핵심 수정 요약 및 수정 전·후 반례 기록

| 항목 | 수정 전 반례 재현 (`before_fix_counterexamples.json`) | 수정 내용 | 수정 후 검증 결과 |
| --- | --- | --- | --- |
| **1. 지주사 판정 접두 불변성** | `CE1`: 근거 접수번호 없는 지주사(`000004`)에 미래 정정공시(`2020-03-01`) 추가 시 `2019-06-01` 과거 조회에서 **`diff_rows = 3`** 발생 (`entity_class_asof`: `HOLDING`→`GENERAL` 변동, `strict_value_asof`: 2018 매출 재노출). | `build_store.py`: 전역 `count(*)=1` 기반 `FIRST_FILING_OF_EVIDENCE_PERIOD` 규칙 완전 제거. `evidence_rcept_no`·법인 동일성(`corp_code`)·대상 회계기간(`period_end`)·비공백 `evidence_quote`·64자리 16진 `evidence_sha256`이 검증 공시(`publication_verified`)와 모두 일치할 때만 `VERIFIED_EVIDENCE_RECEIPT`로 확정. 미지정 일괄 근거는 미래 정정 여부와 무관하게 항상 `holding_known_from = NULL` (`UNVERSIONED_BULK_UNCONFIRMED`). `entity_class_asof`는 미확정 상태를 `'GENERAL'`과 혼동하지 않고 `'UNCONFIRMED'`로 구분하며, `screening_receipt`·`screening_source_sha256` 노출. | `test_CLOSEOUT_006_unpinned_holding_plus_future_amendment_is_prefix_invariant`: **`diff_rows = 0`**, `screening_class = 'UNCONFIRMED'` 유지. `test_CLOSEOUT_006_verified_holding_requires_all_evidence_fields`: 5개 필수 필드 검증 통과. |
| **2. 최초 결산기간 검증** | `CE2`: 동년 1분기 공시(`2020.03`)만 있고 `period_start`·직전 사업보고서가 없는 최초 사업보고서(`2020.12`)를 **`[('A2', None, True)]`**로 통과(단축 결산 유출). | `build_store.py`: `has_same_year_q1` 단축 판정 완전 제거. 원천 `period_start == YYYY-01-01` 또는 직전 검증 사업보고서(정확히 12개월 간격)가 확인되지 않거나 설립일(`est_dt > YYYY0101`)·분할/합병으로 단축된 기간, 또는 12개월 초과 공백(`ABNORMAL_FISCAL_PERIOD_GAP`)은 모두 `U` 등급으로 격리. | `test_CLOSEOUT_006_same_year_q1_and_abnormal_fiscal_periods_quarantined`: 동년 Q1 단독 최초결산(`UNCONFIRMED_INITIAL_FISCAL_LENGTH`), 결산월 변경 단축(`SHORT_FISCAL_PERIOD`), 12개월 초과 공백(`ABNORMAL_FISCAL_PERIOD_GAP`), 합병/분할 설립 단축(`SHORT_FISCAL_PERIOD`/`SHORT_INITIAL_FISCAL_PERIOD`) 전수 격리 확인. |
| **3. 미래정보 변이 시험 확대** | `CLOSEOUT-005`는 7개 원천 일괄 변이 1회만 수행, 원천별 독립 변이·양성 대조군 분리 부족. | `test_prefix_invariance.py`: 8개 원천(`company_info`, `filings`, `g3`, `g4`, `krx`, `l2`, `guards`, `holding`) 각각에 대한 **독립 변이 시험 8건**, 8종 **복합 변이 시험 1건**, 과거 시점 변이를 탐지하는 **원천별 양성 대조군 3건**(`filings_past`, `krx_past`, `holding_past`) 추가. | 8개 독립 변이 모두 `diff_rows = 0`, 복합 변이 `diff_rows = 0`, 3개 양성 대조군 모두 `diff_rows > 0` 탐지 통과. |

---

## 2. 격리 전후 데이터 규모 및 기업·기간별 영향 (`CLOSEOUT-005` → `CLOSEOUT-006`)

근거 파일: `quarantine_impact.json`, `quarantine_impact_by_firm.csv`

### 2.1 전체 `fact_version` 규모 변화

| 구분 | `CLOSEOUT-005` (수정 전) | `CLOSEOUT-006` (수정 후) | 변화량 |
| --- | ---: | ---: | ---: |
| 전체 `fact_version` 행 수 | 2,209,078 | 2,209,078 | 0 |
| `pit_eligible = TRUE` | 2,171,737 | 2,171,549 | **-188** |
| `pit_eligible = FALSE` | 37,341 | 37,529 | **+188** |
| 등급 `A1` / `A2` / `A2R` / `B` | 1,850 / 1,933,574 / 3,357 / 234,806 | 1,850 / 1,933,494 / 3,357 / 234,698 | A2 -80, B -108 |
| 등급 `U` (전체) | 35,491 | 35,679 | **+188** |
| └ `UNCONFIRMED_INITIAL_FISCAL_LENGTH` | 9,430 | 9,618 | **+188** |
| └ `SHORT_INITIAL_FISCAL_PERIOD` | 3,530 | 3,530 | 0 |
| └ `SHORT_FISCAL_PERIOD` | 1,793 | 1,793 | 0 |
| └ `NO_ORIGINAL_IN_HISTORY` | 13,049 | 13,049 | 0 |
| └ `UNCONFIRMED_FILING_PERIOD` | 7,565 | 7,565 | 0 |
| └ `NON_DEC_FISCAL_YEAR_INTERIM` | 96 | 96 | 0 |
| └ `SAME_DAY_AMENDMENT` | 28 | 28 | 0 |

### 2.2 `has_same_year_q1` 제거로 추가 격리된 실데이터 기업·기간 (2개사, 188행)

| 종목코드 | 법인코드 | 기업명 | 결산기 | 접수번호 | 수정 전 | 수정 후 | 영향 행 수 |
| --- | --- | --- | --- | --- | --- | --- | ---: |
| `166090` | `00660750` | 하나머티리얼즈 | `2017-12-31` | `20180402002401` | `A2` | `U` (`UNCONFIRMED_INITIAL_FISCAL_LENGTH`) | 80 |
| `178320` | `00838005` | 서진시스템 | `2017-12-31` | `20180810000556` | `B` | `U` (`UNCONFIRMED_INITIAL_FISCAL_LENGTH`) | 108 |

### 2.3 지주사 판정(`entity.holding_known_basis`) 변화 (102개사 전원 일관화)

- `CLOSEOUT-005`: `FIRST_FILING_OF_EVIDENCE_PERIOD` 10개사, `AMENDED_EVIDENCE_PERIOD_UNCONFIRMED` 6개사, `NO_FILING_FOR_EVIDENCE_PERIOD` 86개사 (`holding_known_from IS NOT NULL`: 10개사)
- `CLOSEOUT-006`: **`UNVERSIONED_BULK_UNCONFIRMED` 102개사** (`holding_known_from IS NOT NULL`: 0개사).
- 기존 `FIRST_FILING_OF_EVIDENCE_PERIOD`로 부여됐던 10개사(`000150` 두산, `000240` 한국앤컴퍼니, `001040` CJ, `004800` 효성, `006260` LS, `009970` 영원무역홀딩스, `078930` GS, `229640` LS에코에너지, `241590` 화승엔터프라이즈, `950140` 잉글우드랩)는 1차 공시 원문 판본·문구·해시가 확보(`B2`)되기 전까지 PIT에서 `UNCONFIRMED`로 유지되며, 사후 QC(`qc_strict_value_asof`)에서는 여전히 지주사 매출이 전량 제외됩니다.

---

## 3. 최종 종결 검증 결과

| 검증 항목 | 결과 | 근거 파일 |
| --- | --- | --- |
| **전체 회귀시험** | **210 / 210 PASS** (기존 207건 + 신규 3건, 113.4s) | `regression_210.txt` |
| **이중 저장소 구축 비교** | **16 / 16 기본 테이블 차이 0행** (`store_a` vs `store_b`, 행별 SHA-256 다중집합 비교) | `duckdb_double_build_compare.json` |
| **2026-12-07 PIT/QC 누수 검사** | **누출 0건**, 양성 대조군 **17 / 17 탐지** (`controls_undetected=[]`, `controls_skipped=[]`, `EXIT=0`, PIT 2,127,664행 / QC 2,081,558행) | `leak_check_2026-12-07.json` |
| **E2E 접두 불변성 (`2016-06-01`, 신규 반례 경계일)** | **차이 0행**, 양성 대조군 **1 / 1 탐지** (`strict_listed_value_asof`: 54,151행) | `e2e_prefix_2016-06-01.json` |
| **E2E 접두 불변성 (`2017-06-30`)** | **차이 0행**, 양성 대조군 **1 / 1 탐지** (`strict_listed_value_asof`: 169,156행) | `e2e_prefix_2017-06-30.json` |
| **E2E 접두 불변성 (`2020-12-31`)** | **차이 0행**, 양성 대조군 **1 / 1 탐지** (`strict_listed_value_asof`: 765,038행) | `e2e_prefix_2020-12-31.json` |
| **E2E 접두 불변성 (`2023-12-31`)** | **차이 0행**, 양성 대조군 **1 / 1 탐지** (`strict_listed_value_asof`: 1,361,978행) | `e2e_prefix_2023-12-31.json` |
| **확인된 반례 재발** | **0건** (`CE1`, `CE2`, `IA-004-01..07` 전수 회귀시험 통과) | `before_fix_counterexamples.json`, `regression_210.txt` |

---

## 4. 외부 차단 항목 별도 관리 (`B1`, `B2`, `A11`)

아래 3건은 코드·엔진 결함이 아니라 원천 외부 자료 및 보안 거버넌스 차단 항목으로, `OPEN_ISSUES.csv`에서 별도 `BLOCKED_EXTERNAL` 상태로 유지합니다.

1. **`CLOSEOUT-004-B1`**: 동결 원본 ZIP 5개(약 1.64GB) 및 KRX 원본 파일의 공식 접근 경로 확보 필요 (현재 L1 Parquet 322/322 바이트 동일 복원 및 `out/gate5a/krx/` 파생 산출물은 100% 확보·검증 완료).
2. **`CLOSEOUT-004-B2`**: 삼성전자 10건·효성 27건 및 M1 지주사 16개사의 1차 DART 공시 원문 HTML 확보 필요 (미승인 DART API 호출 금지 제약에 따라 현재 미확보; 확보 시 `evidence_rcept_no`·`evidence_corp_code`·`evidence_quote`·`evidence_sha256` 검증 경로로 즉시 승격 가능).
3. **`CLOSEOUT-004-A11`**: 과거 노출 DART API 키 폐기·교체 증명 필요 (CEO/보안 담당자 확인 항목).
