# DB-024 최소 반례 (합성 자료 · ChatGPT Work 인계용)

모든 값은 합성 시험 자료다(실데이터 아님). DART 호출 없음.

## 반례
- 과거 재무 입력 고정: 법인 aco(corp_code 00000001), 2018 사업연도 값, 2020-04-16 정정 공시로 처음 알려짐.
- 바뀌는 것은 미래 종목코드 연결 하나: 2020-06-02 관찰된 현재 회사 정보에서 aco 의 종목코드가 000001 → 000777 로 바뀜(KRX: 000001 2020-06-01 폐지, 000777 2020-06-01 상장).
- 질문 시점 t = 2020-05-01 (변경 이전).

## 수정 전(C009, 7ea3413) 결과
`python -m unittest test_closeout_008` → test_C008_01 실패, 과거 조회 차이 6행.
- entity_class_asof(2020-05-01): 종목코드 000001 → 000777 로 바뀜(1행 빠짐 + 1행 생김)
- strict_listed_value_asof·research_eligible_listed_value_asof: aco 의 2행씩 사라짐(000777 이 2020-05-01 에 상장 전이라서)
- 원인: build_store.py 가 filing.stock_code 를 현재 company_info 스냅샷으로 모든 과거 공시에 채움. 기존 접두 비교는 company_info 를 통째로 복사해 이 경로를 비교하지 못함.

## 수정 후 결과
- 종목코드 연결은 관찰 시각(seen_at, KST 날짜)부터만 유효한 근거 원장(security_link)으로만 붙는다. 과거로 소급하지 않는다.
- 같은 반례: 2020-05-01 차이 0행. aco 는 2020-06-02 당일 연결 없음, 2020-06-03 부터 000777 로 연결.
- 회귀 방지: test_db024.A08 이 임시 사본에 '현재 종목코드 강제 주입'을 되살리면 000777 이 과거에 나타나 실패하고, 누출 검사 leak_link_not_known_asof 가 0 보다 커지는 것을 확인한다.

## 재현
```bash
cd research/hef_d01
git checkout 7ea3413 && python -m unittest test_closeout_008   # 실패(차이 6) 가 결함의 증거
git checkout 2bbedd4061080613d0b8311041c63f25cdfe9284 && python -m unittest test_closeout_008 test_db024 test_security_links
```
주의: 수정 후 test_C008_01 은 시험 계약이 바뀌었다(미래 관찰 시각을 찍은 근거 원장 사용). 원래 형태(관찰 시각 없는 현재 스냅샷만으로 과거 상장 표본 요구)는 C009 의 '스냅샷 소급 금지' 규칙과 동시에 만족할 수 없다. 원래 입력 형태 2가지는 test_C008_01b·01c 가 안전한 결과(보류·근거 없음)로 확인한다. 이 계약 변경은 독립 검토가 필요하다.
