# 재무 판(版) 이력 관리 및 as-of 조회 명세 (R15) — 설계안

상태: 설계안 (구현 전, 연구소 검토 대상). 작성 2026-12-02.

## 1. 문제

DART 재무 API는 보고기간마다 **최신 판 하나만** 준다. 그래서 최초판, 중간 정정판, 최종 정정판이 서로 덮어써진다.
XBRL 표본 시험에서 정정본과 원본 값이 실제로 다른 경우(바이넥스 2016)와 비교값이 재작성된 경우(한화오션 2015)가 확인됐다.

## 2. 저장 단위: 판(version)

한 판은 하나의 접수번호에서 온 하나의 보고기간·회계범위 값 묶음이다. 키는 `(회사, 보고기간 YYYYMM, 보고서 종류, 회계범위 fs, 접수번호)`다.

| 칸 | 내용 |
|---|---|
| `rcept_no` | 이 값이 실린 접수번호 (최초판 또는 [기재정정]) |
| `published_at` | 접수번호 공시일 (날짜). 시각이 없으므로 공시일 당일은 쓰지 않는다 |
| `kind` | `original` · `amendment` (n번째 정정) · `comparative` (다음 기간 보고서의 전기 열) |
| `source` | `api_latest` (fnlttSinglAcntAll) · `xbrl_original` (fnlttXbrl 원본 zip) · `api_comparative` |
| `amends` | 정정판이면 앞 판의 접수번호 |
| `values` | 추출기 결과 (계정별 값, 근거 계정 ID·라벨, 경보, 통화) |
| `extractor` | 추출기 버전 |
| `raw_sha256` | 원본 응답 또는 zip 해시 (Release `m1-raw`에 원본 보관) |

규칙은 세 가지다. 판은 **추가만** 하고 덮어쓰지 않는다. 같은 키가 다시 오면 해시를 비교해 같으면 무시하고, 다르면 `refetch_conflict`를 기록한다. 비교값(comparative)은 원래 보고기간의 판이 아니라 **실린 보고서의 판**으로 저장한다 (원래 기간 날짜를 붙이지 않는다).

## 3. as-of 조회

`value_asof(회사, 보고기간, 범위, t, policy)` = 공시일 < t인 판 중 **가장 늦은 판**이다.

| policy | 허용 판 |
|---|---|
| `strict` (Dataset S) | `original`·`amendment` 중 출처가 확인된 것 (`xbrl_original` 또는, 접수번호가 그 보고기간 공시 이력에 있는 `api_latest`) |
| `extended` (Dataset E) | strict + 정합성 판정을 통과한 `comparative` (`C_OK_ANNUAL`) |

결과에는 `version_status`를 붙인다:
- `A1`: 원본 XBRL로 확인
- `A2`: 원본 접수번호의 API 값
- `A2R`: 원본 접수번호지만 뒤에 정정 있음
- `B`: 정정본
- `C`: 비교값
- `U`: 출처 불명
- `RESTORE_NEEDED`: t 이전에 원본이 공개됐지만 보관된 판이 모두 t 이후 → t의 값을 모름

## 4. 파생값 (4분기·TTM)

4분기 = 연간 − 3분기 누적이다. 구성 판 각각을 as-of로 고르고, `srcs` 배열에 구성 판(접수번호·공시일·열)을 모두 남긴다 (R09). 사용 가능 시점은 구성 판 공시일 중 가장 늦은 날이다. 범위·통화가 다르면 만들지 않는다.

## 5. 현재 구현과의 차이

- 현재 `fshist`는 보고기간당 최신 판 하나만 있다. 판 등급은 공시 이력과 맞대어 추정한다.
- 원본 XBRL은 표본 시험 61건이 `research/m1/raw/xbrl`과 Release에 있다.
- 이행 순서:
  1. 저장 구조를 `fshist/<id>/versions.jsonl`(추가 전용)로 바꾼다.
  2. 기존 최신 판을 `api_latest` 판으로 옮긴다.
  3. 표본 시험 원본을 `xbrl_original` 판으로 넣는다.
  4. 진단기의 `series()`를 `value_asof`로 교체한다.

이 작업은 561개사 수집이 끝난 뒤, 정정 원본 1차 복원(최대 100회, RD-003 §5)과 함께 한다.
