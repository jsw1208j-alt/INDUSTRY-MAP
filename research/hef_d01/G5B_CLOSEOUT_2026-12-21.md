# HANDARI · HEF-D01 Gate 5-B 공식 종결
- 결정일: 2026-12-21 KST. 사용자 지시에 따른 **사업·반기 XBRL 원천 수집 및 보존 범위 종결**.
- 상태: `CLOSED_WITH_DOCUMENTED_EXCEPTIONS`. 이 결정은 해당 범위의 행정·기술 종결이다. 5-C 연구 착수만 허용하며, 판본 정본·M1 연구 표본·운영·제품 승인은 아니다. `approval: false` 유지.
- 동결 원천: `70a5a31f121b3966c601db8334b0c79db0a25156` / GitHub Release `g5b-raw-v1`. 수집 워크플로와 보관 Release에 변경을 가하지 않았다. 이후 추가 수집은 이 동결판을 덮어쓰지 않고 새 판본으로 기록한다.

## 범위와 예외
| 구분 | 결과 |
|---|---:|
| 사업·반기 XBRL 첫 요청 | 71,148 / 71,148 처리, 미처리 0 |
| 정확한 접수번호의 원본 XBRL 확보 | 63,416 |
| 미확보 (`NO_DATA`, DART 014) | 7,732 |
| 위 미확보 중 재조회 후에도 미확보 | 5,259 |
| 위 미확보 중 재조회 미실행 | 2,473 |

추가 재조회는 해당 동결판의 종결 요건에서 제외한다. `NOT_RECHECKED`를 재조회 결과 또는 영구 부재로 표현하지 않는다. 다른 판본이 확보된 735건도 누락 접수번호의 대체본으로 자동 채택하지 않는다. 시점 조회 시 적격 판본의 자료가 없으면 `SOURCE_UNAVAILABLE` 또는 `HOLD`를 기록한다. 분기보고서와 발행주식·자기주식 등 보조자료 완전성은 이 XBRL 종결 범위 밖이다. 원문(doc) 98건 중 1건 및 공시목록 NO_DATA 기업 512곳 역시 원장에 기록된 별도 예외다.

## 전량 복원 증거
- 독립 복원 `PASS_FULL_RESTORE`: 403/403개 묶음, 67,025/67,025개 구성원(XBRL 63,416·공시목록 응답 3,512·공시 원문 97).
- 압축 11,550,168,303 B, 실제 복원·재읽기 11,854,770,956 B. 묶음과 구성원의 누락·중복·미등록·크기·SHA-256 불일치 또는 비정규 파일 0.
- 사용자에게 전달한 `HANDARI_5B_전량복원_감사증거_2026-12-21.zip` SHA-256: `aac60fd38f66637d67b9867580d8a30cee90f25b7b882ca02bd82101a70cb9e8`.
- `result.json` SHA-256: `a4ad15124ad5a7113c9d5da2f39f0e2febc9873a70c8ea9f07425ef1cfa92595`. `assets.jsonl` SHA-256: `e8ace8db83d2d76984e2bf09fc447450d6924bc9a57aa49dabb50f3a508b4975`.
- [동결 수집 보고](https://github.com/jsw1208j-alt/INDUSTRY-MAP/blob/70a5a31f121b3966c601db8334b0c79db0a25156/research/hef_d01/out/gate5b_collection/G5B_INTEGRITY_REPORT.json) · [미확보 접수번호 분류](https://github.com/jsw1208j-alt/INDUSTRY-MAP/blob/70a5a31f121b3966c601db8334b0c79db0a25156/research/hef_d01/out/gate5b_collection/G5B_XBRL_NODATA_CLASSIFICATION.csv) · [전체 원천 예외 원장](https://github.com/jsw1208j-alt/INDUSTRY-MAP/blob/70a5a31f121b3966c601db8334b0c79db0a25156/research/hef_d01/out/gate5b_collection/G5B_MISSING_SOURCE_LEDGER.csv).

## 5-C 인계
공시일과 실제 수집시각을 분리한다. 공개시각 미상은 보수적 다음 KST 일자부터 허용한다. 해당 기간의 첫 공시와 적격 정정 판본을 접수번호로 선택하고, 정확한 원본과 계정·기간·연결/별도·통화·단위의 근거까지 추적한다. 철회·동일일 충돌·불명확한 첨부정정·원본 부재는 보류한다. 5-D·Gate 6 자동 통과 금지.
