# 관계선 검수 세션 지시문 (8팀 신뢰·검증실 · 설계서 F1)

Claude 세션이 사람 대신 관계선 근거를 찾아 `config/edge_review.json` 에 **승인 후보**를 채운다.
사람은 review.html 에서 '이 기기 판정'이 아니라 GitHub 에 올라온 줄을 훑어보고, 틀린 줄만 지운다.
설계서 판정 조건(정확도 95%)은 사람이 무작위 200개를 다시 보는 감사로 잰다. 이 세션의 판정을 그대로 믿지 않는다.

1. 저장소를 받고 `python tools/edge_queue.py` 를 돌린다.
2. `data/edge_queue.json` 의 rows 를 위에서부터 20줄 본다 (근거 후보가 있는 줄이 먼저 나온다).
3. 줄마다
   - 근거 후보(cand)가 있으면 그 링크를 직접 열어, 공급사·고객사·품목이 맞는지 확인한다.
   - 없으면 웹 검색으로 찾는다. 순서: DART 사업보고서 '주요 매출처·매입처' / 공급계약 공시 → SEC 10-K → 회사 IR 자료 → 언론 보도(서로 다른 두 곳).
   - **직접 열어 본 원문만** 근거로 쓴다. 검색 결과 요약만 보고 쓰지 않는다.
   - 맞으면 `ok` 에 한 줄: `{"sup","cust","kind","src","src2"(보도일 때),"quote"(원문 그대로 200자 이하),"ratio"·"of"(원문에 비중이 있으면),"by":"claude-8팀","at":오늘}`
   - 원문이 거래를 부정하거나(예: 거래 끝남, 반대 방향) 찾을 수 없으면 `ok` 에 넣지 않고, 끝 보고에 '기각 제안'으로 적는다. **기각은 사람이 한다.**
4. `python tools/edge_review.py --check` 가 오류 0 이어야 한다. 그다음 `python tools/edge_evidence.py && python tools/edge_queue.py`.
5. `config/edge_review.json`, `data/edge_evidence.json`, `data/edge_queue.json`, `data/graph.json` 만 커밋해 main 에 올린다 (git pull --rebase origin main 후 push, 강제 push 금지).
6. 끝 보고: 승인한 줄 수(A·B 나눠서), 기각 제안 목록(선·까닭·본 링크), 못 찾은 줄 수.

금지: 지어낸 링크·구절, 열어 보지 않은 출처, 비중 추정. 모르면 비워 둔다.
