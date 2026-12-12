# HANDARI Gate 5-A 동결 원본 ZIP 5개 검증 및 B1 해소 보고서

- **기준 동결 코드 커밋**: `c18775878eb05c797f991bebb8ff0c9ed197315a` (**코드 수정 0줄 — 완전 동결**)
- **작업 브랜치**: `research/g5a-closeout-007-final-20261212`
- **원본 출처**: Google Drive 폴더 `1XahHOuEOxOs0FcvoSsS9K2PwNAo1LxRy` (동결 원본 ZIP 5개, 총 1,588,812,105 bytes ≈ 1.48 GiB / 1.59 GB)
- **B1 판정**: **`CLOSEOUT-004-B1` 해소 (`RESOLVED_PENDING_FINAL_AUDIT`)**
- **잔존 외부 차단**: `CLOSEOUT-004-B2` (DART 1차 공시 원문 HTML 98건 — 본 ZIP 5개에 미포함), `CLOSEOUT-004-A11` (과거 DART API 키 폐기·교체 증명)

---

## 1. 동결 원본 ZIP 5개 SHA-256 실측 결과

| 파일명 | 크기 (bytes) | 실측 SHA-256 |
| --- | ---: | --- |
| `HANDARI_G5A_Frozen_Inputs_01_of_05.zip` | 383,083,784 | `ce725aa16b9c089947046e51ee4455c20e72eb168b0add68410ebc0ca57de08c` |
| `HANDARI_G5A_Frozen_Inputs_02_of_05.zip` | 396,774,872 | `5677193c7b3be89c55fb2fee1ea9b1c60ef174f5147612b340b29fccf415e61e` |
| `HANDARI_G5A_Frozen_Inputs_03_of_05.zip` | 389,142,656 | `c44e1241b585f5c47c019b9d36904d61b6ab22cc9674d032f7a0b975f56154b7` |
| `HANDARI_G5A_Frozen_Inputs_04_of_05.zip` | 383,687,569 | `6ef9e901b7f10b1aa031b3794305c87ee101eec1b2fc7ad85fee2b9d3cdd3b2b` |
| `HANDARI_G5A_Frozen_Inputs_05_of_05.zip` | 36,123,224 | `e4d81f026f8720c9b6bba67791ff7f592b08ed30ca47751aa2f30c2575ed6a5a` |

- 압축 해제 총 파일 수: **939개** = `freeze_inputs.json` (1) + 동결 입력 파일 **938개**.
- ZIP 내 `freeze_inputs.json`의 `inputs` 해시 맵은 저장소의 `out/gate5a/closeout/run/freeze_inputs.json`과 **100% 동일**(`freeze_inputs_json_inputs_map_identical_to_repo: true`).

---

## 2. 동결 입력 938개 파일 완전성·무결성 및 기존 복원본 대조

근거 파일: `frozen_938_verification.json`, `krx_repro_compare.json`

| 그룹 | 동결 기준 파일 수 | SHA-256 일치 | 기존 복원본 대비 바이트 동일 | 비고 |
| --- | ---: | ---: | ---: | --- |
| `fv` | 1 | **1 / 1** | 1 / 1 | 100% 바이트 동일 |
| `g3` | 10 | **10 / 10** | 9 / 9 | `run.out` 실행 로그 1개는 동결본에만 포함 |
| `g4` | 15 | **15 / 15** | 14 / 14 | `metrics.out` 실행 로그 1개는 동결본에만 포함 |
| `krx_in` | 3 | **3 / 3** | 신규 확보 | **`listed.xls`, `delisted.xls`, `new_listing.xls` 원본 3개 완전 확보** |
| `l1` | 324 | **324 / 324** | 322 / 322 Parquet | `checkpoint_ledger.jsonl`(빌드 타임스탬프) 및 `run.log`만 차이 |
| `m1` | 585 | **585 / 585** | 585 / 585 | 100% 바이트 동일 |
| **합계** | **938** | **938 / 938** | **누락 0 · 불일치 0 · 추가 0** | **100% 무결성 확인** |

- **KRX 원본 재현성 검증**: 동결 `krx_in` 3개 `.xls` 파일에서 `krx_evidence.py`를 신규 실행한 결과, 6개 산출물(`krx_listing_intervals.csv`, `krx_identity_classes.csv`, `krx_identity_review.csv`, `krx_missing_delisted.csv`, `krx_summary.json`, `krx_survivorship_by_quarter.csv`) 모두 기존 저장소(`out/gate5a/krx/`)와 **6/6 바이트 단위 100% 일치** 확인.
- **누락 원천 자료 확인**: DART 1차 공시 원문 HTML/XML 파일은 본 ZIP 5개에 **0건** 포함 → `B2`는 별도 외부 차단으로 유지.

---

## 3. 신규 환경 독립 재생성 및 체크포인트 미재사용 검증

동결 코드(`c18775878`) 수정 0줄, 기존 체크포인트 재사용 0건 조건으로 `/home/antigravity/hef_d01_frozen_extracted/inputs/`에서 곧바로 `fresh_a`·`fresh_b` 전체 파이프라인(`build_l2` → `holding_split` → `quarantine_guards` → `build_store`)을 2회 독립 재구축하고 검증했습니다.

| 검증 항목 | 결과 | 근거 파일 |
| --- | --- | --- |
| **정확한 저장소 동일성 (`fresh_a` vs `fresh_b`, 체크포인트 미재사용)** | **16 / 16 기본 테이블 차이 0건** (스키마·자료형·NULL·중복행·분할 `EXCEPT ALL`·매크로·L2 정규화 뷰 100% 일치, `EXIT=0`) | `fresh_store_repro_a_vs_b.json` |
| **동결 원본 구축 vs 기존 복원 구축 (`fresh_a` vs `closeout_007/store_a`)** | **16 / 16 기본 테이블 차이 0건** (기존 복원 구축본과 논리·타입·값 100% 동일, `EXIT=0`) | `fresh_store_repro_vs_prev.json` |
| **전체 회귀시험 (동결 코드 `c18775878`)** | **214 / 214 PASS** (124.7s, `EXIT=0`) | `regression_214_fresh.txt` |
| **미래정보 누출 검사 (`fresh_a/store_a.duckdb`, `2026-12-07`)** | **누출 0건**, 양성 대조군 **17 / 17 탐지** (`controls_undetected=[]`, `controls_skipped=[]`, PIT 2,127,664행 / QC 2,081,558행, `EXIT=0`) | `leak_check_2026-12-07_fresh.json` |

---

## 4. 외부 차단 항목 최종 현황

- **`CLOSEOUT-004-B1`**: **해소 (`RESOLVED_PENDING_FINAL_AUDIT`)** — 동결 원본 ZIP 5개, 938/938 SHA-256 일치, KRX 원본 3개 확보 및 6/6 파생 산출물 바이트 동일 재현, 신규 환경 이중 재구축 0차이 검증 완료.
- **`CLOSEOUT-004-B2`**: **`BLOCKED_EXTERNAL` 유지** — DART 1차 공시 원문 HTML 98건(`closeout_007/b2_required_dart_receipts.csv`)은 본 ZIP에 미포함(미승인 DART API 호출 0회).
- **`CLOSEOUT-004-A11`**: **`BLOCKED_EXTERNAL` 유지** — 과거 노출 DART API 키 폐기·교체 증명 (CEO/보안 담당자 확인 항목).
