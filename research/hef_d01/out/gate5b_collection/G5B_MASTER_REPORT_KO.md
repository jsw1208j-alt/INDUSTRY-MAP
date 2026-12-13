# HEF-D01 Gate 5-B 원천 데이터 수집 결과 보고서 (종결 후보 보고서)

- 지시서: HEF-D01-G5B-EXECUTION-001 v1.1
- 브랜치: `research/hef-d01-g5b-collection` (main 병합 없음, Gate 5-A 결함 수정 브랜치 변경 없음)
- 영구 저장소: GitHub Release `g5b-raw-v1` (묶음 49개, 원천 파일 3,616개, 41.4MB)
- 작성: 2026-12-13 (UTC 13:40 기준)
- **판정: PARTIAL_COMPLETED.** 공시 목록 단계는 전체 대상에 대해 끝났고, 전 판본 원문·원본 XBRL 전체 수집과 보조 자료(D)는 하루 호출 한도와 저장 용량 때문에 다음 단계로 남음.
- **Gate 5-A: HOLD 유지.** 이 작업은 5-A 판정, M1~M4 연결, 제품 적용을 바꾸지 않음.

## 1. 단계별 결과
| 단계 | 결과 |
|---|---|
| G5B-0 사전 점검 | 기존 자산(176개 일괄 재무 ZIP, 식별 원장, KRX 상장 구간, CLOSEOUT-007~009 산출물) 재사용 확인. 키는 저장소 비밀값으로만 사용 |
| 수집 대상 | 법인 4,024곳: 기존 수집 561, 연결 확인 추가 2,220, 연결 미확정 669, 주식코드만 있는 법인 574. 지주·금융사 제외 없음 |
| G5B-1 시범 20곳 | 원천 저장, 해시, 재개(중단 후 이어받기), 중복 방지, 복원 모두 통과 |
| G5B-2 전체 공시 목록 | 4,024곳 상태 100% 기록. 접수 목록 있음 3,512곳, 없음(DART 013) 512곳, 미완 0 |
| 정정·최초 연결 | 정기보고서 접수 133,080건 색인. 최초 116,115건, 정정·첨부 16,965건(기재정정 15,276, 첨부추가 966, 첨부정정 723). 정정본→최초 연결 130,723건, 목록에 꼬리표 없는 최초본이 없는 1,985건은 추정하지 않고 표시 |
| B2 원문 98건 | 97건 확보(38.7MB). (주)효성 [첨부정정]사업보고서(2023.12) 1건은 DART가 "파일이 존재하지 않습니다"(014)로 답함 |
| 원본 XBRL 시범 16건 | 7건 확보, 9건은 DART에 파일 없음(014). 정정본 XBRL 은 원본과 해시가 달라 판본별 보관 가능함을 확인 |
| G5B-3 실패 복구 | 일시 오류 0건 남음. 014 를 일시 오류로 잘못 분류해 1건을 53번 다시 부른 수집기 결함을 고치고 시험 추가(7건 통과) |
| G5B-4 무결성 | 영구 저장소 49개 묶음 전부 내려받아 3,616개 파일 해시 재검증: 문제 0, 중복 완료 0, 미보존 0 |

## 2. 10절 종결 기준 대비
| 기준 | 상태 |
|---|---|
| 수집 상태 기록 100% | 공시 목록 4,024/4,024. 요청한 원문 98/98, XBRL 16/16 종결 기록. 전 판본 원문·XBRL 전체는 미요청 |
| 무결성 검증 100% | 수집한 3,616개 파일 100% |
| 추적 가능 100% | 원장(G5B_COLLECTION_LEDGER.csv)·자료 목록(G5B_SOURCE_MANIFEST.csv)·묶음 목록(G5B_ASSET_MANIFEST.csv)으로 접수번호→원천 파일→묶음→해시 추적 |
| 결손 사유 기록 100% | G5B_MISSING_SOURCE_LEDGER.csv 522건, 모두 DART 상태코드와 메시지 기록 |
| 영구 보존 100% | 3,616/3,616 |
| 기록 없는 결손 0, 추정 0, 덮어쓰기 0, 키 노출 0 | 충족(키는 Actions 비밀값으로만 전달, 파일·로그·대화에 값 없음) |
| 재개·중복 방지 시험 | 통과(시범과 전체 실행 모두에서 중단 후 이어받기 실행) |
| 실제 성공률(별도) | 공시 목록 87.3%(3,512/4,024). 원문 99.0%(97/98). XBRL 시범 43.8%(7/16) |

## 3. 다음 단계에 필요한 것 (미수집 범위)
| 범위 | 호출 수 | 예상 용량 | 비고 |
|---|---|---|---|
| 원본 XBRL: 사업·반기보고서 전 판본 | 약 71,000 | 약 4GB(시범 기준 44% 존재, 건당 약 120KB) | 분기보고서는 1분기·3분기 구분(보고서코드)을 확정할 근거를 먼저 만들어야 함 |
| 전 판본 원문(document.xml) | 약 133,000 | 약 50GB(B2 표본 건당 약 400KB) | 저장 위치를 정해야 함 |
| 보조 자료(D) | 사업보고서 기준 약 22만 | 작음 | G5B_AUX_D_SCOPE_KO.md |
OpenDART 키 하루 한도(통상 2만 호출)를 기존 수집 작업과 함께 쓰므로, 하루 1만~1.5만 호출로 나누면 XBRL 약 5~7일, 원문 약 9~13일이 걸림.

## 4. 열린 과제
G5B_OPEN_ISSUES.csv 의 G5B-OI-01~13. 주요 항목: 기존 키 사용(A11 열림), 철회 공시는 목록 API 에 없음, 주식코드 변경 이력은 DART API 밖(KRX 자료 필요), 연결 미확정 669곳은 연구 연결 금지 상태 유지, 효성 원문 1건 결손, 정기공시 목록이 빈 512곳.

## 5. 산출물
G5B_TARGET_UNIVERSE.csv, G5B_STOCK_OBSERVATION_LEDGER.csv, G5B_IDENTITY_UNRESOLVED.csv, G5B_COLLECTION_LEDGER.csv, G5B_FAILURE_LEDGER.csv, G5B_SOURCE_MANIFEST.csv, G5B_ASSET_MANIFEST.csv, G5B_MISSING_SOURCE_LEDGER.csv, G5B_RECEIPT_INDEX.csv.gz, G5B_RECEIPT_INDEX_SUMMARY.json, G5B_CHECKPOINT.json, G5B_API_USAGE_REPORT.json(총 4,203 호출), G5B_INTEGRITY_REPORT.json, G5B_RUNS.jsonl, G5B_OPEN_ISSUES.csv, SHA256SUMS.txt. 코드와 문서는 `research/hef_d01/g5b/`(collect.py, persist.py, verify.py, receipts.py, universe.py, sha256sums.py, run_request.sh, 시험, G5B_REPRODUCE.md, G5B_RESTORE_GUIDE_KO.md, G5B_AUX_D_SCOPE_KO.md).
