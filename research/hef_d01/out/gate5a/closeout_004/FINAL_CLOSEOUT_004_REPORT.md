# HANDARI Gate 5-A 최종 구축 보고서 (`HEF-D01-G5A-CLOSEOUT-004`)

- **문서번호**: `HEF-D01-G5A-CLOSEOUT-004`
- **최종 판정**: **`HOLD`** (코드·파이프라인·재생성·Prefix Invariance 기준 전수 충족; 외부 자료 미확보 및 미해결 거버넌스 차단 항목 3건으로 인해 `PASS_PENDING_INDEPENDENT_AUDIT` 보류)
- **작업 브랜치**: `research/g5a-closeout-004-20261211` (원본 브랜치 `research/g5a-receipt-date-audit-20261211` 커밋 `b21fdf3fb5139708ccb2bda0c1e41c1c2bbccaf7` 무수정 보존)
- **신규 DART / 유료 API 호출**: **0회** | **Gate 5-B 착수**: **없음** | **main 병합**: **없음**

## 1. 최종 종결 기준 대조표 (기준 완화 없음)

| 검증 항목 | 통과 기준 | 실측 결과 | 판정 |
|---|---|---|---|
| 미래정보 누출 | 0건 | E2E 원천 절단 Prefix Invariance 4개 기준일(`2017-06-30`, `2020-12-31`, `2023-12-31`, `2026-12-07`) **모두 `diff_rows=0`**, 양성 대조 4/4 탐지; PIT/QC 누수 검사(`2017-06-30`, `2020-12-31`) **`total_leaks=0`**, 양성 대조 17/17 탐지 | **PASS** |
| 미해결 P0 결함 | 0건 | 코드 P0 결함 2건(`CLOSEOUT-004-D1`, `D2`) 수정 완료. 단, 외부/거버넌스 차단 2건(`CLOSEOUT-004-B1` 미확보 원본 ZIP/KRX `.xls`, `G5A2-A11` CEO API 키 교체 증명) 미종결 | **HOLD** |
| 종결을 저해하는 P1 결함 | 0건 | 코드 P1 결함 1건(`CLOSEOUT-004-D3`) 수정 완료. 단, 삼성 10건·효성 27건 공시 원문 HTML 기반 법적 지주사 전수 검증(`CLOSEOUT-004-B2`) 미확보로 차단 | **HOLD** |
| 동결 입력 무결성 | 100% | 확보 가능 931/931 데이터 파일 100% SHA-256 일치(`fv` 1/1, `m1` 585/585, `g3` 9/9, `g4` 14/14, Release `dart-bulk-raw-v1.0` 기반 `l1` Parquet **322/322 바이트 일치**). 미확보: `krx_in` 원본 `.xls` 3건, ChatGPT Work 5개 ZIP(1.64GB)·후보 DB, 실행 로그 2건(`run.out`, `metrics.out`) | **PARTIAL (BLOCKED)** |
| 무단 데이터 추정 | 0건 | XBRL 통화 상속 0건(`CURRENCY_NOT_IN_SOURCE` 1,886행 격리), 단위오류 자동 스케일링 0건, 임의 합성 데이터 0건 | **PASS** |
| 원본 데이터 훼손 | 0건 | 원본 브랜치·기존 `out/gate5a/closeout`·`field_audit` 무수정 보존 | **PASS** |
| 전체 회귀시험 | 100% 통과 | 기준 196/196 통과 확인 + 신규 반례 5건 추가 → **201/201 PASS** (`regression_201.txt`) | **PASS** |
| 동일 입력 재생성 | 논리적 결과 및 정규화 해시 일치 | 독립 2회 실행(`run_a` vs `run_b`): **DuckDB 16개 테이블 전체 차이 0행**, L1/L2 5개 데이터셋 논리 해시 일치 (`logical_hash_compare.json`) | **PASS** |
| 공시 판본 추적 가능성 | 사용 데이터 100% | 90/90 공시일 불일치 `PUBLICATION_EVIDENCE` 검증, 전 `fact_version` 행 `rcept_no`·`source_ref` 보유 | **PASS** |
| 시점 검증 불가 데이터 | 명시적 격리 | `SHORT_FISCAL_PERIOD`(1,793행), `NON_DEC_FISCAL_YEAR_INTERIM`(96행), `UNCONFIRMED_FILING_PERIOD`(7,565행), `NO_ORIGINAL_IN_HISTORY`(13,049행), `SAME_DAY_AMENDMENT`(28행), `CURRENCY_NOT_IN_SOURCE`(1,886행), 미확인 법적 지주사(`UNCONFIRMED`) 명시적 격리 | **PASS** |
| 감사 증거 | 재현 가능한 형태로 보존 | `research/hef_d01/out/gate5a/closeout_004/` 및 원격 브랜치 커밋·매니페스트 보존 | **PASS** |

## 2. 본 작업에서 독립 발견·수정한 결함 요약
1. **`CLOSEOUT-004-D1` (P0 — 단축 사업연도·결산월 변경·분기/반기 리츠 오분류)**: `source_period()`가 제목 `(사업보고서, YYYY.12)`만 보고 3개월/6개월 리츠(`skreit`, `lottereit`, `jrglobal`)와 결산월 변경 전환기(`vitzrotech`, `vitzrocell`, `pearl`, `nongwoo`)를 12개월 결산으로 통과시키던 결함을 인과적 직전 검증 사업보고서 대조로 수정 → 실데이터 **1,889행**(`SHORT_FISCAL_PERIOD` 1,793 + `NON_DEC_FISCAL_YEAR_INTERIM` 96) 격리.
2. **`CLOSEOUT-004-D2` (P0 — 미검증 접수일 충돌의 `value_asof`·`holding_known_from`·`versioning._grade` 오염 및 Prefix Invariance 위반)**: `publication_verified` 필터 누락을 `build_store.py` 및 `versioning.py`에서 일괄 수정.
3. **`CLOSEOUT-004-D3` (P1 — `mkif`(088980) G3 `corp_code_links.csv` 누락 기업 사후 QC 탈락)**: `entity` 조인을 `coalesce(en.corp_code_561, en.corp_code) = v.corp_key`로 수정.
4. **운영 안정화 (`prefix_invariance.py`)**: 213만 행(`2026-12-07`) 덤프 시 읽기 전용 DuckDB OOM 방지를 위해 `memory_limit='4GB'`, `preserve_insertion_order=false`, `temp_directory` 디스크 스필 설정 추가.

## 3. `HOLD` 유지 사유 및 해소 조건
1. **`CLOSEOUT-004-B1` (P0)**: ChatGPT Work 환경의 동결 입력 ZIP 5개(~1.64GB)·후보 DuckDB 및 `krx_in` 원본 `.xls` 3건(`new_listing.xls`, `listed.xls`, `delisted.xls`)이 GitHub/VM에 미보존. (대체 검증으로 `dart-bulk-raw-v1.0` 기반 322/322 L1 Parquet 바이트 복원 및 `out/gate5a/krx/` 파생본 검증 완료.)
2. **`CLOSEOUT-004-B2` (P1)**: 삼성전자 공시 10건·효성 공시 27건 및 전수 법적 지주사 공시 원문 HTML 캐시 미확보(신규 미승인 DART 수집 금지 원칙 준수).
3. **`G5A2-A11` (P0, CEO 조치)**: 과거 노출 DART API 키 교체·폐기 증명 미제출(`OI-07`).

위 3건의 외부 자료/증명 확보 또는 CEO의 명시적 범위 확정 후 재검증을 마치면 `PASS_PENDING_INDEPENDENT_AUDIT`로 승격할 수 있습니다. Gate 5-B는 착수하지 않았습니다.
