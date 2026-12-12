# HANDARI Gate 5-A 최종 종결 보고서 (`HEF-D01-G5A-CLOSEOUT-007`)

- **문서번호**: `HEF-D01-G5A-CLOSEOUT-007`
- **제출 상태**: **`FIXED_PENDING_FINAL_AUDIT`** (자체 종결 승인·`main` 병합·Gate 5-B 착수 금지)
- **기준 커밋 (보존)**: `cf405034e90f0cb69aafc0c78db185935463bfa6` (`research/g5a-closeout-006-20261212`)
- **신규 작업 브랜치**: `research/g5a-closeout-007-final-20261212`
- **저장소 버전**: `hfvs-proto-0.6.0`

---

## 1. 4대 잔존 결함 수정 전·후 검증 요약

| 결함 | 수정 전 재현 (`before_fix_counterexamples.json`) | 수정 내용 | 수정 후 검증 결과 |
| --- | --- | --- | --- |
| **P0-01. 지주사 원천 증거 검증** | 형식만 정상인 가짜 해시(`"a"*64`) + 가짜 문구(원천 파일 없음)가 **`VERIFIED_EVIDENCE_RECEIPT`**로 승격됨 (`bug_proven=true`). | `build_store.py`의 SQL 정규식 형식 검사를 전면 폐기하고 `verify_holding_primary_evidence()`로 교체. ① 실제 원천 파일 존재 ② 파일 바이트 SHA-256 직접 재계산 일치 ③ 원문 텍스트 내 근거 문구 실재(verbatim) ④ 지주사 긍정 의미 토큰 및 부정 문맥(`지주회사가 아니다` 등) 거부 ⑤ `filing` 테이블의 `rcept_no`·`corp_code`·`period_end`·`filed_date`·`publication_verified` 일치를 모두 통과해야만 `VERIFIED_EVIDENCE_RECEIPT` 승격. 미확보 원천은 `UNVERSIONED_BULK` / `MISSING_SOURCE_FILE` 등으로 격리(승격 0건). | `test_P0_01_fake_hash_fake_quote_and_negation_rejected`: 6개 위조/부정 반례 전원 거부. 실데이터 102개 지주사 전원 `UNVERSIONED_BULK` (미검증 승격 **0건**). |
| **P0-02. PIT와 연구 적격 표본 분리** | `research_eligible_value_asof` 매크로 미존재(`bug_proven=true`). 일반 PIT와 M1 연구 적격 판정이 미분리. | 원본 데이터는 1행도 삭제하지 않고, 일반 PIT(`value_asof`, `strict_value_asof`, `strict_listed_value_asof`)와 **M1 연구 적격 PIT(`research_eligible_value_asof`, `research_eligible_listed_value_asof`)**를 명시 분리. `entity_class_asof(t)`에 `revenue_comparability_status`(`HOLDING_EXCLUDED` / `CONFIRMED_OPERATING` / `UNCONFIRMED`) 추가. 매출(`ifrs-full_Revenue`)은 당시 검증된 1차 공시로 `CONFIRMED_OPERATING`이 확인된 경우에만 연구 적격 승인하며, 현재 지주사 목록이나 사후 QC(`qc_strict_value_asof`)를 절대 혼용하지 않음. | `test_P0_02_pit_vs_research_eligible_revenue_separation` 통과. `2026-12-07` 기준 일반 PIT `2,127,664행` 보존, 미확정 매출 `19,295행` 자동 승인 차단(비매출 `2,108,369행` 유지, 551개사·12개 연도·223개 산업별 상세는 `QUARANTINE_IMPACT.csv`). 4개 기준일 E2E 접두 불변성 **차이 0행**. |
| **P1-01. 저장소 재현성 검증** | 기존 구분자 연결 SHA-256 비교는 타입·NULL·스키마·중복행·뷰/매크로 정의를 직접 검증하지 못함. | 구분자 연결 SHA-256 비교를 폐기하고 전용 검증기 `verify_store_reproducibility.py` 신설. ① 16개 `BASE TABLE` 스키마·자료형·NULL 허용 여부 일치 ② 행 수·열별 NULL 수·중복 행 수 일치 ③ 대용량 `fact_version`을 `연도×법인 해시 4버킷`으로 분할한 정확한 타입 기반 양방향 `EXCEPT ALL` ④ 뷰(L2 경로 정규화 명시 기록)·매크로 정의 일치 ⑤ `memory_limit=2GB` 및 분할별 체크포인트 저장/재개 지원. | `store_reproducibility_exact.json`: 16개 기본 테이블 스키마·NULL·중복행·값 차이 **0건**, 매크로 100% 일치, 뷰(L2 경로 정규화) 100% 일치(`EXIT=0`). `test_P1_01_*`: 값/NULL/중복/매크로 4종 양성 대조군 100% 탐지. |
| **P1-02. 회계기간 검증** | 최신 `company_info.json`의 `est_dt`를 미래 변경 시 `2019-06-01` 과거 PIT에서 **`diff_rows = 3`** 누출 발생(`bug_proven=true`). | `source_period()`에서 최신 `company_info.est_dt` 참조를 완전 제거. 모든 `fact_version` 행에 `period_length_basis` 열을 신설해 직접 원천 기간 증명(`DIRECT_SOURCE_PERIOD`)과 직전 사업보고서 12개월 간격 추정(`PRIOR_ANNUAL_12M_INTERVAL`, 실데이터 551,194행)을 명시 분리. 미확정 최초 사업연도(`UNCONFIRMED_INITIAL`: 13,148행), 단축 결산(`SHORT_INTERVAL`: 1,793행), 비12월 중간보고서(`NON_DEC_INTERIM`: 96행), 장기 공백(`ABNORMAL_GAP`)은 `U` 등급으로 격리. | `test_P1_02_company_info_est_dt_mutation_and_period_length_basis` 및 8개 원천 변이 시험(`est_dt` 변이 포함)에서 과거 PIT **`diff_rows = 0`** 확인. |

---

## 2. 동결된 종결 기준 10개 항목 충족 현황

상세 근거는 `FINAL_ACCEPTANCE_MATRIX.csv`에 수록되어 있습니다.

1. **회귀시험**: **214 / 214 PASS** (기존 210건 + `CLOSEOUT-007` 신규 4건, 120.2s, `regression_214.txt`)
2. **수정 전 반례 재현 및 수정 후 교정**: `P0-01`·`P0-02`·`P1-02` 수정 전 결함 재현(`before_fix_counterexamples.json`) 및 수정 후 0건 재발 입증
3. **16개 기본 테이블 정확한 재생성 비교**: **차이 0건** (`store_reproducibility_exact.json`, 스키마·자료형·NULL·중복행·타입 기반 `EXCEPT ALL`·뷰/매크로 검증)
4. **4개 기준일 E2E 접두 불변성** (`2016-06-01`, `2017-06-30`, `2020-12-31`, `2023-12-31`, 6개 PIT 조회 전부 포함): **전 기준일 차이 0행, 양성 대조군 각 1/1 탐지**
5. **미래정보 누출 검사 (`2026-12-07`)**: **누출 0건** (`leak_check_2026-12-07.json`, PIT 2,127,664행 / QC 2,081,558행)
6. **양성 대조군 탐지율**: **100%** (누수 검사 17/17, E2E 4/4, 변이 시험 3/3, P1-01 저장소 검증기 4/4 — 미탐지·생략 0건)
7. **미검증 원천 증거의 `VERIFIED` 승격**: **0건** (실데이터 102개 지주사 전원 `UNVERSIONED_BULK`)
8. **사후 정보에 의한 PIT 연구 적격 판정**: **0건** (`research_eligible_value_asof`는 `entity_class_asof(t)`만 사용하며 4개 기준일 E2E 차이 0행)
9. **원천·코드·산출물 매니페스트 및 재현 지침**: `CHECKPOINT.json`, `MANIFEST.sha256` (`sha256sum -c` 100% OK), `INDEPENDENT_AUDIT_REPRODUCE.md` 완비
10. **외부 차단 항목 관리**: `OPEN_EXTERNAL_BLOCKERS.csv` 및 `b2_required_dart_receipts.csv`에 `B1`·`B2`·`A11` 해결 여부·영향 범위·정확한 DART 접수번호 **98건**(예상 API 호출 **98회**) 확정

---

## 3. 외부 차단 항목 (`B1`, `B2`, `A11`) 요약

미승인 DART API 호출은 **0회** 수행했습니다.

- **`CLOSEOUT-004-B1`**: L1 Parquet 322/322 바이트 동일 복원(Release `dart-bulk-raw-v1.0`) 및 `out/gate5a/krx/` 파생 테이블은 100% 확보·검증 완료. 원본 KRX 아카이브 파일 경로는 외부 제공 대기.
- **`CLOSEOUT-004-B2`**: 삼성전자 사업보고서 12건, 효성 정기보고서 62건, M1 지주사 16개사 근거기간 공시 24건 등 **중복 제거 총 98건**의 정확한 접수번호 목록을 `b2_required_dart_receipts.csv`에 확정. CEO 승인 시 `document.xml` API **98회** 호출로 즉시 원문 확보 및 `P0-01` 자동 검증 승격 가능.
- **`CLOSEOUT-004-A11`**: 과거 노출 DART API 키 폐기·교체 증명 (CEO/보안 담당자 확인 항목, 저장소 내 인증키 0건).
