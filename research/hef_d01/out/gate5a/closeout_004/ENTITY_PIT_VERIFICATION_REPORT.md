# 기업정보 시점 정합성 검증 보고서 (`HEF-D01-G5A-CLOSEOUT-004`)

## 1. 산업 분류 소급 적용 여부 검증
- `company_info.json`의 `induty_code`는 2026-12-01 시점 스냅샷이며, `build_store.py`는 이를 `entity` 테이블이나 과거 시점 분류에 사용하지 않음.
- L1 원천(`values/*.parquet`)의 `ind_code`를 직접 전수 조회한 결과, 분기별 원천 이력이 보존됨을 확인:
  - `(주)효성` (`004800`): `2015-12-31~2018-12-31` `205`(화학섬유) → `2019-03-31~2026-09-30` `649`(지주사)
  - `(주)두산` (`000150`): `2015-12-31~2021-12-31` `715` → `2022-03-31~2025-12-31` `649` → `2026-03-31~2026-09-30` `262`
  - `(주)LG` (`003550`): `2015-12-31~2017-03-31` `715` → `2017-06-30~2026-09-30` `649`
  - `삼성전자(주)` (`005930`): `2015-12-31~2026-09-30` 전 44분기 `264`

## 2. 종목코드·법인코드·상장 상태 및 시장 변경 이력
- `filing_entities_asof(t)` 매크로가 시점 `t` 이전에 검증된 정기보고서(`value_bearing AND publication_verified AND filed_date < t`)를 제출한 1:1 `(stock_code, corp_code)` 쌍만 노출하여 현재 스냅샷의 과거 소급을 차단.
- M1 561개사 대조 결과 `mkif`(`088980`, `corp_code_561='00435297'`) 1개사가 G3 `corp_code_links.csv`에 누락되어 `entity.corp_code IS NULL` 상태였으며, 이로 인해 `qc_strict_value_asof` 및 누수 검사 조인에서 탈락하던 결함(`CLOSEOUT-004-D3`)을 `coalesce(en.corp_code_561, en.corp_code)`로 일반화 수정.
- KRX 상장 구간(`krx_listing`, 3,422구간): M1 561개사 전원 `ACTIVE_SINGLE`, `listed_asof(t)`가 이전상장(시장 이동)을 중단으로 오인하지 않고 폐지일 당일부터 제외함을 회귀시험으로 재확인.

## 3. 지주사 최초 인식 시점 및 법적 지주사 vs 매출 기반 분류 분리
- `entity_class_asof(t)`는 법적 지주사 상태(`entity_class`, `legal_observation` 기반, 미확인 시 `UNCONFIRMED`)와 회계·매출 스크리닝(`screening_class`, `holding_known_from < t` 기반 `HOLDING`/`GENERAL`)을 엄격히 분리.
- `holding_known_from` 산출 시 미검증 접수일 충돌 공시(`publication_verified=false`)를 배제하도록 수정(`CLOSEOUT-004-D2`).

## 4. 삼성전자 10건 및 효성 27건 중단 검증 작업 현황 (BLOCKED)
- M1 `filings_periodic.json` 기준 삼성전자(`005930`, `00126380`) 정기보고서 48건(정정·날짜불일치 0건), 효성(`004800`, `00117188`) 63건(정정 15건, 날짜불일치 0건).
- `filing_evidence.LEGAL_OBSERVATIONS`에는 효성 1건(`20190515002473`, 공시일 `2019-05-15`, 전환 효력일 `2019-01-01`, `HOLDING`, SHA-256 보존)만 동결되어 있음.
- ChatGPT Work에서 중단된 삼성전자 10건·효성 27건의 **공시 본문(HTML/XBRL) 기반 법적 지주사·업종·시장 변경 원문 대조**는 본문 캐시 파일이 저장소에 존재하지 않으며 미승인 신규 DART 수집이 금지되어 있으므로 **`CLOSEOUT-004-B2 (BLOCKED)`**로 명시 기록하고 임의 추정하지 않음.
