# HANDARI Financial Version Store — 시제품 스키마 (hfvs-proto-0.1.0 → 0.5.0)

기준: M1_VERSION_STORE_SPEC (판 등급·as-of). 생성: `python build_store.py STORE L2 M1 G3 G4 fin_versions.json`
원천은 읽기만 한다. 시제품 DB는 매번 새 경로에 재생성(기존 파일 덮어쓰기 금지).

## 계층과 테이블
| 계층 | 객체 | 내용 | 원천 |
|---|---|---|---|
| 식별 | `entity` | stock_code·corp_code·DART 현재명·일괄 최신명·식별 등급(VERIFIED_CURRENT_LINK/PROVISIONAL/CONFLICT/UNRESOLVED)·기존 561 slug·결산월 | corpCode_20261205.zip, identity_grades.csv, company_info.json |
| 공시 | `filing` | 정기보고서 접수번호·접수일·제목·정정 여부 (기존 561) | filings_periodic.json |
| 원천 수치 판 | `fact_version` | source ∈ {api_latest, xbrl_original}. 키: stock_code·period_end·scope·item_std·value_kind. 값 원 단위 정수. rcept_no·original_rcept_no·published_at·available_at·grade·pit_eligible·use_restriction·source_ref·transform_version | fshist, xbrl_restored.json |
| 카드 판 | `card_version` | HEF-T01 손익 판본(억원·반올림, first_seen). 원 단위 사실값과 섞지 않음 | fin_versions.json (hef-t01/reopen-pit) |
| 일괄 최신 | `bulk_latest` (뷰) | L2 Parquet 직접 참조. grade='BULK', pit_eligible=false, rcept_no='UNCONFIRMED', source_ref = l1_refs(원천sha16\|멤버\|줄\|열) | Release dart-bulk-raw-v1.0 → L1 → L2 |
| 품질 | `q_core_conflicts`, `q_scope_switches`, `q_identity_unresolved`, `q_old_new_diff` (뷰) | 충돌·범위 전환·식별 불가·대조 불일치 | L2·G4 산출물 |
| 조회 | `latest_view` | api_latest ∪ bulk_latest. 출처 간 값이 다르면 status='CONFLICT', value=NULL, 후보값 목록 (자동 선택 없음) | |
| 조회 | `value_asof(t)` (테이블 매크로) | strict: pit_eligible 이고 available_at < t 인 판 중 가장 늦은 판. 같은 날 여러 판의 값이 다르면 CONFLICT | |

## 판 등급 (fact_version.grade) — 시점 판정 (hfvs-proto-0.5.0, CLOSEOUT-002 의무 2)
`grade` 는 그 값을 낸 공시의 접수일까지(같은 날 포함) 나온 공시만 보고 정한다. 이후 정정·미확인 태그·복수 원공시는 등급을 소급해 바꾸지 않고,
그 공시 이후 구간은 `value_asof` 가 `filing`(filed_date < t)로 막는다. 전체 이력 판정은 `grade_expost`·`grade_reason_expost` 에 감사용으로만 두고,
미확인 태그·복수 원공시로 모호한 기간은 `q_version_expost`(사후 QC, `qc_strict_value_asof` 만 사용)에 둔다.
- A1: 원본 XBRL 복원값 (원본 접수번호, available_at = 원본 접수일)
- A2: fshist 값의 접수번호 = 그 기간 원본, 그 접수일까지 정정 없음
- A2R: 원본 접수번호이나 같은 접수일까지 정정 공시 있음 (같은 날 정정은 U 이므로 시점 판정에서는 사실상 나오지 않는다. 사후 등급 grade_expost 에서 A2R)
- B: 정정본 값 (available_at = 정정 접수일)
- U: 접수번호를 공시 이력에서 확인 못함 또는 비12월 결산 → pit_eligible=false
- BULK: 일괄다운로드 최신값 → pit_eligible=false

## 지주사 매출 (CLOSEOUT-002 의무 1)
저장 단계에서 지주사 목록으로 매출을 비적격 처리하지 않는다. `entity.holding_from_period` = 지주사 근거가 처음 나온 기간(holding_split.py),
`entity.holding_known_from` = 그 기간 정기보고서의 최초 접수일(`filing`), `holding_known_basis` = FIRST_FILING_OF_EVIDENCE_PERIOD | NO_FILING_FOR_EVIDENCE_PERIOD,
`holding_known_from_rule` = 이전 120일 규칙 날짜(감사 비교용).
- `strict_value_asof(t)`: 매출 중 period_end ≥ holding_from_period 이고 holding_known_from < t 인 것만 뺀다.
- `qc_strict_value_asof(t)`: 공시 시점과 무관하게 period_end ≥ holding_from_period 인 매출을 뺀다(사후 판정).

## 추적 경로 (예)
`bulk_latest.source_ref` → `adf0531f310700f8|2018_사업보고서_03_포괄손익계산서_연결_20260430.txt|10957|13`
→ L1 `values` (src_sha256 앞 16자·member·line_no·col_index) → L1 `rows.raw_line` → Release 자산(sha256 매니페스트)

## 검증된 질의 (Gate 4)
KG스틸 2018 연결 영업이익: value_asof('2019-03-01') 없음 → ('2019-04-05') −65,614,075,009 (A1) → ('2026-12-01') −16,372,389,798 (B, 2020-04-16). latest_view: OK (api_latest·bulk_latest 일치).
