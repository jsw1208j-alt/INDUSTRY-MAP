# M1 필드 매핑 — 명세 §02 논리 필드 ↔ 저장소 실제 원천

작성 2026-12-01 · Claude · 대상: HND-EFR-M1-SPEC v0.2.0 §02·§06
범위: 한국(DART) 기업. 미국(SEC)은 M1 v0 범위 밖 — 아래 'SEC' 열은 분리 검증용 참고.

## 1. 원천 데이터 세트
| 이름 | 위치 | 내용 | 판(version) |
|---|---|---|---|
| 기업 카드 분기 기록 qhist | `data/cards/<id>.json` `_fin.qhist` | 분기 독립 매출·영업이익·순이익(억원), 공시 접수일 f | 수집 시점 현재 판 (정정 반영). DART 주요계정(fnlttMultiAcnt) |
| 재무 장부 fin_snap | `data/fin_snap.json` | 회사·기준분기별 TTM 현금흐름·재무상태·주식 수 | 2026-11-28부터 판 이력(v·seen·why) |
| 과거 재무제표 fshist (M1 신규) | `research/m1/out/fshist/<id>.json.gz` | 보고서(연도×1Q/반기/3Q/사업)별 표준계정 전체 + extract_all 결과, 접수번호·연결/별도·응답 해시 | 수집일 판 (Level B). 원본 응답은 Actions 아티팩트 |
| 정기보고서 공시 이력 (M1 신규) | `research/m1/out/filings_periodic.json` | 2015~ 정기보고서 전 판(원본·기재정정·첨부정정)의 접수번호·접수일 | 판 판별 근거 |
| 기업개황 / KSIC 원장 (M1 신규) | `research/m1/out/company_info.json`, `ksic_ledger.json` | 고유번호·종목코드·induty_code·결산월·시장 | 현재 값만 (2026-12-01 관측) |

## 2. 논리 필드 매핑
| 명세 논리 필드 | 저장소 원천 | 비고 / 결함 |
|---|---|---|
| entity_id | DART 고유번호 corp_code (company_info) | 상호 변경에도 유지. 한다리 id 와 1:1 (ksic_ledger) |
| security_id | stock_code | 우선주는 별도 종목코드 없음 — 보통주 기준 |
| period_start / period_end / fiscal_q | 보고서 키 (bsns_year, reprt_code) → 12월 결산 기준 분기 말 | 비12월 결산 9곳: 분기 매핑 다름 → NON_DEC_FY 로 v0 제외 |
| published_at | filings_periodic 의 **최초(원본) 공시 접수일** | 날짜만 있음 → 당일 미사용(보수). 카드 qhist.f 는 1,615행이 정정 공시일이라 쓰지 않음 |
| ingested_at | fshist `fetched`, fin_snap `seen` | 실제 수집일 |
| filing_id / revision_id / supersedes | fshist `rcept_no` (값이 온 판) + filings_periodic 원본·정정 접수번호 목록 | 값의 판 = rcept_no 가 원본인지 정정본인지로 판별 |
| scope | fshist `fs` (CFS/OFS) | 기간 안 혼합 시 SCOPE_MISMATCH. qhist 는 주요계정에서 기간마다 연결 우선 선택이라 혼합 가능 — M1 은 fshist 사용 |
| currency / unit | DART 금액은 원 단위 정수 (KRW) | qhist 는 억원 float — M1 계산은 fshist 원 단위 |
| revenue | `IS|ifrs-full_Revenue` (없으면 `CIS|`) 3개월 값, 4분기 = 연간 − 3분기 누적 | 표준 ID 없는 회사(영업수익 등 자체 계정) 커버리지 측정 필요 — fshist 완료 후 |
| ebit | `dart_OperatingIncomeLoss` (K-IFRS 영업이익) | **명세의 EBIT 와 정의 다름**: 기타수익·비용 제외한 한국식 영업이익. 정의를 '영업이익'으로 고정할 것을 변경 요청서에 명시 |
| capex | extract_all `capex`(유형자산 취득) + `capex_int`(무형자산 취득) | 계정명 대체 포함. 현재 카드 기준 542/560 |
| da | extract_all `dna` | **한국 커버리지 약 21%** (V040 연구 대상). 재투자 I 는 D&A 없이 정의 불가 → M1-C 에서 대안 정의 필요 |
| op_nwc | 표준 BS: TradeAndOtherCurrentReceivables, Inventories, TradeAndOtherCurrentPayables, Contract assets/liabilities | 회사별 표준 ID 사용 여부에 따라 결측 — 커버리지 측정 후 확정 |
| tax_rate | extract_all `tax`/`pretax` (실효) 또는 법정세율 표 | 명세상 '검증된 정상화 정책' 필요 — 법정세율 표 신설 제안 |
| invested_capital | 자본 + 차입금 + 리스부채 − 현금 (재무 v2 ROIC 정의) | 영업자산−무이자부채 정의와 다름 — 정의 확정 필요 |
| industry_id | ksic_ledger `ksic3`→`ksic2`→`section` | 현재 분류 기반(ksic_basis=current). 2026-12-01부터 이력 |
| template_id | `config/fin_v2.json` 템플릿 (F 금융 하위분류 은행/보험/증권, O 수주형: 계약자산/매출 ≥ 0.08, L 적자형, G 일반) | 현재 판정 — 과거 시점 소급 금지 원칙에 따라 시점별 재판정 함수 필요 |
| equity, net_income, cash, debt | extract_all `equity_parent`, `ni_parent`, `cash`, `debt` | |
| 주식 수 | fin_snap `sh` (정기보고서 기준일) | M2 책임 |

## 3. SEC (분리 — M1 v0 밖)
companyfacts XBRL (`Revenues`/`RevenueFromContractWithCustomer…`, `OperatingIncomeLoss`, `NetCashProvidedByUsedInOperatingActivities`, `PaymentsToAcquirePropertyPlantAndEquipment`, `DepreciationDepletionAndAmortization`). 접수일 filed 가 사실 단위로 있음 → 판별 PIT 는 DART 보다 쉬움. 별도 명세·시험.

## 4. 재현
```
git checkout research/m1-data
python tools/m1/ksic_ledger.py
python tools/m1/diagnostics.py          # fshist 수집 완료 후
```
