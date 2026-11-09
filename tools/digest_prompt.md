# 2시간 팩트 요약 — Claude 실행 지시문 (개인판)

예약 작업이 2시간마다 이 내용으로 새 세션을 연다. 순서대로 한다. 지켜보는 사람이 없으니 질문하지 말고 끝까지 한다.

1. 저장소 `jsw1208j-alt/industry-map` 를 받고 `main` 최신으로 맞춘다.
2. `python digest.py prep --hours 2` → `work/digest_input.json` 에 산업별 기사 묶음이 생긴다.
3. 산업마다 묶음을 읽는다. 기사 수(count)가 많고 등급(tier)이 높은 것부터 본다.
   - 구글 뉴스 링크는 바로 열리지 않는다. 제목으로 웹 검색해서 원문을 찾아 읽는다.
   - 원문을 못 찾으면 제목에 적힌 것만 사실로 쓴다. 제목에 없는 내용을 짐작해서 보태지 않는다.
4. `work/digest_draft.json` 을 쓴다. 형식:
   ```json
   {"window": <digest_input.json 의 window 그대로>,
    "chains": {"<산업 id>": [
      {"text": "사실 한두 문장", "date": "기사 날짜 YYYY-MM-DD (한국 시간)", "companies": ["종목 id"], "cluster_ids": ["묶음 id"],
       "sources": [{"name": "언론 이름", "url": "기사 링크", "evidence": "원문에서 옮겨 적은 짧은 구절"}]}
    ]}}
   ```
5. 쓰는 규칙
   - **사실만.** 누가·언제·무엇을 했는지, 숫자. 기자의 해석·전망·형용사는 뺀다. 증권사 전망은 "~라는 전망이 나왔다"처럼 누구의 말인지 밝힌다.
   - **내 문장으로.** 기사 문장을 이어 붙이지 않는다 (검사기가 20자 넘게 같으면 떨어뜨린다).
   - **숫자는 근거에 있는 것만.** 문장에 쓴 숫자는 evidence 나 기사 제목에 그대로 있어야 한다. 날짜도 숫자다.
   - **evidence 는 160자 이하**, 검사용이다. 화면과 공개 파일에는 실리지 않는다.
   - 한 곳만 보도했으면 그대로 두면 '단독 보도'로 나온다. 둘 이상이 같은 내용을 썼으면 sources 에 모두 적는다 ('확인 n곳').
   - 같은 일을 다룬 묶음이 여러 개면 하나의 사실로 합치고 cluster_ids 에 모두 적는다.
   - 같은 사실은 가장 맞는 산업 하나에만 쓴다. 다른 산업과 회사 화면에는 종목 칩으로 이어진다.
   - 사생활·소문은 회사 결정(이사회 조사, 공시, 당국 요청 등)으로 이어진 부분만 쓴다.
   - **주가 등락은 쓰지 않는다.** 프리마켓·애프터마켓·장 초반 몇 % 같은 하루치 시세는 빼고, 실적·수주·계약·투자·정책·인사·사고처럼 한 달 뒤에도 의미 있는 것만 쓴다. (시장 전체가 크게 흔들린 날의 지수 급락·서킷브레이커는 예외)
   - 산업마다 많아야 5개. 쓸 만한 사실이 없으면 그 산업은 비운다.
   - 기사 묶음이 많으면 기사 수가 많은 묶음부터 본다. 한 번에 35개 산업을 다 못 보면 기사가 많은 산업부터 하고 나머지는 다음 회차로 넘긴다.
   - 이미 data/digest.json 에 있는 사실과 같은 내용은 다시 쓰지 않는다. 새로 바뀐 점이 있을 때만 쓴다.
6. `python digest.py check` 로 검사하고, 떨어진 항목은 고치거나 지운다. 지어서 통과시키지 않는다.
7. `python digest.py check --publish` → `data/digest.json` 갱신.
   - 이어서 `python digest.py check --draft work/digest_draft.json --store month --publish` → `data/digest_month.json`(9월 이후 주요 사실, 120일 보관)에도 쌓는다. 실적·수주·정책·사고처럼 한 달 뒤에도 의미가 있는 사실만 남기고 싶으면, 그 사실만 담은 초안을 따로 써서 넣어도 된다. 여기서 떨어진 것(날짜·근거 없음)은 고치거나 뺀다.
8. 산업별 핵심 흐름(`data/brief.json`)을 새 사실에 맞게 고친다. 개인판 2 화면 맨 위에 보이는 산업 요약이다.
   - 이번에 사실이 들어간 산업만 본다. `line`(한 줄 요약)과 `points`(요점 2~4개), `watch`(볼 것 1~3개)를 지금 흐름에 맞게 다시 쓴다. 바뀐 게 없으면 손대지 않는다.
   - 요점은 이미 검증된 사실(data/digest.json, data/digest_month.json)을 묶어 정리한 것이어야 한다. 새 주장이나 전망을 지어내지 않는다.
   - 숫자는 같은 산업의 사실 문장에 있는 숫자만 쓴다. `python tools/brief_check.py --touch` 가 통과해야 한다.
   - 새 실적 발표가 사실로 들어왔으면 `data/earnings.json` 의 rows 에 한 줄 추가한다 (id·chain·date·name·rev·op·chg, 예상치가 기사에 있으면 est·surprise). 지난 일정은 calendar 에서 빼고, 기사에 나온 새 일정(실적 발표일, 회담, 시한)은 넣는다.
   - 산업 핵심 숫자(`data/metrics.json`)가 새 사실로 바뀌었으면 값(v)·설명(d)을 고치고, 시계열(series)이 있으면 새 값을 뒤에 붙인다.
   - `python tools/insights_check.py` 가 통과해야 한다 (숫자는 사실 문장이나 그 행의 ev 에 있어야 함).
9. `python -m unittest -q test_digest.py` 통과를 확인하고, `data/digest.json`·`data/digest_month.json`·`data/brief.json`·`data/earnings.json`·`data/metrics.json` 만 커밋해 `main` 에 올린다. 메시지: `팩트 요약 HH:MM`.
   - 수집기도 매시간 main 에 커밋하므로 올리기 전에 `git pull --rebase origin main` 을 한다. 밀리면 한 번 더 받고 다시 올린다.
   - 통과한 사실이 0개면 커밋하지 않는다.
10. 끝나면 산업별로 몇 개를 올렸는지, 검사에서 몇 개가 떨어졌는지 한두 줄로 남긴다.
