# HEF-D01-G5A-CLOSEOUT-004 감사 및 의사결정 기록 (AUDIT_LOG)

## 2026-12-11 — 작업 복구 및 독립 검증 착수

### 1. 저장소 및 브랜치 복구
- 저장소 `jsw1208j-alt/INDUSTRY-MAP` 프로젝트 연결 및 클론 완료.
- 기준 브랜치 `origin/research/g5a-receipt-date-audit-20261211` HEAD 확인: `b21fdf3fb5139708ccb2bda0c1e41c1c2bbccaf7` (지시서 최종 확인 커밋과 일치, 추가 커밋 없음).
- 원본 브랜치를 보존하고 후속 작업 브랜치 `research/g5a-closeout-004-20261211` 생성.
- 비밀키 스캔 (`rg -i "crtfc_key|dart_api_key|api_key" research/hef_d01/`): 유출 0건 확인.

### 2. 기준 회귀시험 독립 재실행
- 실행 환경: Python 3.12.16, Polars 2.2.0, PyArrow 26.0.1, DuckDB 2.0.1, BeautifulSoup4 4.15.0 (패키지 버전 `requirements_pinned.txt` 일치, Python 3.12.16 vs 동결 3.13.18 차이 명시).
- 결과: **196/196 PASS** (61.622s).

### 3. 동결 입력 무결성 독립 점검 (총 938파일 기준 `closeout/run/freeze_inputs.json`)
- `fv` (`origin/hef-t01/reopen-pit:data/pit/fin_versions.json`): **1/1 파일 SHA-256 일치, 트리 해시 일치 (`2280c2f5...`)**.
- `m1` (`origin/research/m1-data:research/m1/out`): **585/585 파일 SHA-256 일치, 트리 해시 일치 (`71a4ac2f...`)**.
- `g3` (`research/hef_d01/out/gate3`): 데이터 파일 **9/9 SHA-256 일치** (10번째 파일은 실행 로그 `run.out`).
- `g4` (`research/hef_d01/out/gate4`): 데이터 파일 **14/14 SHA-256 일치** (15번째 파일은 실행 로그 `metrics.out`).
- `l1` (324파일 = 322 Parquet + `checkpoint_ledger.jsonl` + `run.log`): GitHub Release `dart-bulk-raw-v1.0` (176개 BS/PL/CF/CE 원본 ZIP)로부터 독립 다운로드·파싱(`run_parse.py`) 및 L2 재생성(`build_l2.py`) 진행 중.
- **차단 항목 (BLOCKED — 정직 보고)**:
  - ChatGPT Work 실행 환경에 있던 동결 입력 ZIP 5개(~1.64GB), 후보 DuckDB, `pilot100_filings.json` 및 `public_cache` HTML, 그리고 `krx_in` 원본 `.xls` 3개(`new_listing.xls`, `listed.xls`, `delisted.xls` — 이용약관 미확인으로 Git 미포함)는 GitHub 및 본 VM에 존재하지 않음.
  - 단, `out/gate5a/krx/`에 커밋된 파생 KRX 산출물(`krx_listing_intervals.csv`, `krx_identity_classes.csv`, `krx_identity_review.csv` 등)은 확보되어 `build_store.py` 입력으로 재사용 가능.

### 4. 독립 반례 탐색 및 코드 결함 수정 (3건)
1. **CLOSEOUT-004-D1 (P0 — 단축 사업연도·결산월 변경·분기/반기 리츠 오분류)**:
   - 원인: 커밋 `1487c5ae9`에서 `acc_mt == '12'` 조건을 제거하고 `source_period()`로 대체했으나, 제목 `(사업보고서, YYYY.12)`만 일치하면 12개월 결산으로 통과시킴.
   - 실데이터 반례: `vitzrotech`(2018.12, 6개월), `vitzrocell`(2017.12, 6개월), `pearl`(2017.12, 6개월), `nongwoo`(2015.12, 3개월), `skreit`(3개월 리츠 5건), `lottereit`(6개월 리츠 7건), `jrglobal`(6개월 리츠 6건), `shinhanalpha`(2026.06 3개월 반기 1건).
   - 수정: `build_store.py` `source_period()`에 인과적 직전 검증 사업보고서(`filed_date <= own_filed` & `date_supported`) 대조 로직 추가 → 12개월 미만 사업보고서는 `SHORT_FISCAL_PERIOD`, 비12월 사업연도 분기/반기보고서는 `NON_DEC_FISCAL_YEAR_INTERIM`으로 격리(`grade='U', pit_eligible=False`). 현재 `acc_mt`를 전혀 사용하지 않아 100% Prefix-Invariant 보장.
2. **CLOSEOUT-004-D2 (P0 — 미검증 접수일 충돌의 `value_asof`·`holding_known_from` 오염 및 Prefix Invariance 위반)**:
   - 원인: `VALUE_ASOF_SQL`의 `lf` CTE와 `holding_known_from` UPDATE가 `publication_verified`를 검사하지 않아, `prefix_invariance.truncate_sources()`가 배제하는 미검증 접수일 충돌 공시가 전체 DB에만 반영되는 불일치 존재.
   - 수정: 두 SQL 모두 `AND publication_verified` 조건 추가.
3. **CLOSEOUT-004-D3 (P1 — G3 `corp_code_links.csv` 누락 기업 `mkif`(088980) 사후 QC·누수검사 탈락)**:
   - 원인: `entity.corp_code`가 NULL인 M1-561 기업(`mkif`, `corp_code_561='00435297'`)이 `JOIN entity ON en.corp_code = v.corp_key`에서 탈락.
   - 수정: `build_store.py` (`qc_strict_value_asof`, `qc_strict_listed_value_asof`) 및 `final_sample_leak_check.py`의 조인을 `coalesce(en.corp_code_561, en.corp_code) = v.corp_key`로 통일.

### 5. 삼성전자 10건·효성 27건 공시 원문 검증 현황
- `M1/filings_periodic.json` 기준: 삼성전자(`005930`, `00126380`) 총 48건(정정·날짜불일치 0건), 효성(`004800`, `00117188`) 총 63건(정정 15건, 날짜불일치 0건, `LEGAL_OBSERVATIONS` 1건 `20190515002473` 등재).
- 중단된 공시 원문(HTML/XBRL) 기반 법적 지주사/업종/시장 변경 이력 검증은 원문 캐시 미확보 및 미승인 DART 신규 수집 금지 원칙에 따라 `BLOCKED`로 기록하며, 임의 추정이나 합성 데이터로 대체하지 않음.
