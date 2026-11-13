# 2시간 팩트 요약 — Claude 실행 지시문 (개인판)

예약 작업이 2시간마다 이 내용으로 새 세션을 연다. 순서대로 한다. 지켜보는 사람이 없으니 질문하지 말고 끝까지 한다.

1. 저장소 `jsw1208j-alt/industry-map` 를 받고 `main` 최신으로 맞춘다.
2. `python digest.py prep --since-last` → `work/digest_input.json` 에 산업별 기사 묶음이 생긴다. 지난 요약 구간 끝부터 지금까지(2~24시간)를 보므로, 앞 회차가 빠져도 그 사이 기사를 놓치지 않는다.
   - 묶음에 `"rescued"` 가 붙어 있으면 등급표에 없는 매체의 단독 기사인데 살린 것이다. `dart` 는 같은 회사의 DART 공시가 앞뒤 3일 안에 있다는 뜻이고, `weighty` 는 제목에 수주·계약·인수·실적 같은 말이 있다는 뜻이다. 반드시 원문을 찾아 읽고, 다른 언론이나 공시로 확인되면 그 출처도 sources 에 함께 적는다(DART 공시 원문 링크도 출처로 쓸 수 있다). 그 매체 하나뿐이면 그대로 '단독 보도'로 쓰고, 원문이 안 열리거나 광고·시황 모음이면 버린다.
3. 산업마다 묶음을 읽는다. 기사 수(count)가 많고 등급(tier)이 높은 것부터 본다.
   - 구글 뉴스 링크는 바로 열리지 않는다. 제목으로 웹 검색해서 원문을 찾아 읽는다.
   - 원문을 못 찾으면 제목에 적힌 것만 사실로 쓴다. 제목에 없는 내용을 짐작해서 보태지 않는다.
4. `work/digest_draft.json` 을 쓴다. 형식:
   ```json
   {"window": <digest_input.json 의 window 그대로>,
    "chains": {"<산업 id>": [
      {"text": "사실 한두 문장", "date": "기사 날짜 YYYY-MM-DD (한국 시간)", "companies": ["종목 id"], "cluster_ids": ["묶음 id"],
       "sources": [{"name": "언론 이름", "url": "기사 링크", "evidence": "원문에서 옮겨 적은 짧은 구절"}],
       "kind": "order", "tone": "up", "why": "그렇게 본 이유 한 줄",
       "impact": [{"co": "종목 id", "dir": "up", "sup": "up", "cust": "down", "peer": "up"}]}
    ]}}
   ```
   `tone`·`why`·`impact` 는 호재·악재 표시다 (아래 6번). 판단이 안 서면 셋 다 빼도 된다.
   `kind` 는 무엇에 관한 사실인지다. 하나만 고른다: `order` 수주·공급계약, `earn` 실적, `invest` 투자·증설, `deal` 인수·합병·지분, `partner` 협력·제휴, `labor` 노사·파업, `legal` 소송·제재·조사, `people` 인사·경영진, `policy` 정책·규제, `product` 제품·기술·임상, `return` 배당·자사주, `fund` 자금·상장, `accident` 사고·유출, `view` 전망·증권사 의견, `market` 가격·판매·시장. 빼면 `tools/kinds.py` 규칙으로 짐작하지만 틀릴 수 있으니 직접 적는다. '한다리에게 묻기'가 "요즘 파업 난 회사", "삼성 최근 수주" 같은 질문을 이것으로 찾는다.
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
6. 호재·악재 표시. 화면이 이 표시를 공급망 지도에 얹어 '숨은 수혜주·피해주', '내 종목 레이더', '지도에서 번지는 모습'을 계산한다. 틀린 표시는 엉뚱한 회사까지 번지므로 **확실할 때만** 붙인다.
   - 기준은 **그 회사의 사업·실적**이다. 주가가 오를지 내릴지가 아니다.
   - `tone`: 이 사실이 그 산업에 호재(`up`)·악재(`down`)·엇갈림(`mixed`)인지. 단순 일정·인사·행사처럼 방향이 없으면 뺀다.
   - `impact`: 문장에 이름이 나온 회사(`companies` 안의 id)마다 한 줄. `dir` 은 그 회사에 `up`·`down`·`mixed`. 방향이 분명하지 않은 회사는 넣지 않는다.
   - 옆 회사로 번지는 방향은 **이치가 분명할 때만** 적는다. 없으면 그 키를 뺀다.
     - `sup`(그 회사에 납품하는 공급사): 주문이 늘 일(수주, 증설, 투자 확대, 판매 호조, 큰 이익으로 투자 여력 확대)이면 `up`, 줄 일(감산, 투자 축소, 파업·가동 중단, 판매 부진)이면 `down`.
     - `cust`(그 회사 제품을 사는 고객사): 값 인상·공급 차질이면 `down`, 값 인하·공급 확대면 `up`.
     - `peer`(같은 일을 하는 경쟁사): 경쟁사의 사고·탈락으로 반사이익이면 `up`, 점유율을 뺏기면 `down`. 업계 전체 가격이 같이 오르는 일이면 `up`.
     - 실적 숫자만 전하는 사실, 증권사 의견, 소송·규제, 주주환원은 보통 옆으로 번지지 않는다. `dir` 만 적는다.
   - `why`: 그렇게 본 이유를 내 말로 한 줄(80자 이하). 숫자는 그 사실 문장에 있는 것만 쓴다. '매수·매도·추천' 같은 말은 쓰지 않는다 (검사에서 떨어진다).
   - 문장에 회사 이름이 나오면 `companies` 에 그 종목 id 를 빠뜨리지 않는다. 내 종목 피드와 레이더가 이것으로 사실을 찾는다.
   - 이미 실린 사실의 표시를 고치려면 `tools/impact_backfill.py` 를 쓴다 (파일 머리말 참고).
7. `python digest.py check` 로 검사하고, 떨어진 항목은 고치거나 지운다. 지어서 통과시키지 않는다.
   - 읽다가 **이미 실린 사실이 틀렸음**을 알게 되면(숫자·상대방·날짜를 잘못 옮김, 같은 일을 두 번 실음, 오보로 밝혀짐, 호재·악재 표시가 지나침) 새 사실로 덮지 말고 `work/fixes.json` 에 적어 `python tools/fixes.py` 로 고친다. 형식은 그 파일 머리말. `reason` 에 까닭을 한 줄로 꼭 적는다. 고친 것은 `data/corrections.json` 에 남고 화면의 '고친 기록'에 그대로 보인다. 틀린 것을 조용히 지우지 않는다.
8. `python digest.py check --publish` → `data/digest.json` 갱신.
   - 이어서 `python digest.py check --draft work/digest_draft.json --store month --publish` → `data/digest_month.json`(9월 이후 주요 사실, 120일 보관)에도 쌓는다. 실적·수주·정책·사고처럼 한 달 뒤에도 의미가 있는 사실만 남기고 싶으면, 그 사실만 담은 초안을 따로 써서 넣어도 된다. 여기서 떨어진 것(날짜·근거 없음)은 고치거나 뺀다.
9. 산업별 핵심 흐름(`data/brief.json`)을 새 사실에 맞게 고친다. 개인판 2 화면 맨 위에 보이는 산업 요약이다.
   - 이번에 사실이 들어간 산업만 본다. `line`(한 줄 요약)과 `points`(요점 2~4개), `watch`(볼 것 1~3개)를 지금 흐름에 맞게 다시 쓴다. 바뀐 게 없으면 손대지 않는다.
   - 요점은 이미 검증된 사실(data/digest.json, data/digest_month.json)을 묶어 정리한 것이어야 한다. 새 주장이나 전망을 지어내지 않는다.
   - 숫자는 같은 산업의 사실 문장에 있는 숫자만 쓴다. `python tools/brief_check.py --touch` 가 통과해야 한다.
   - 새 실적 발표가 사실로 들어왔으면 `data/earnings.json` 의 rows 에 한 줄 추가한다 (id·chain·date·name·rev·op·chg, 예상치가 기사에 있으면 est·surprise). 지난 일정은 calendar 에서 빼고, 기사에 나온 새 일정(실적 발표일, 회담, 시한)은 넣는다.
   - 산업 핵심 숫자(`data/metrics.json`)가 새 사실로 바뀌었으면 값(v)·설명(d)을 고치고, 시계열(series)이 있으면 새 값을 뒤에 붙인다.
   - `python tools/insights_check.py` 가 통과해야 한다 (숫자는 사실 문장이나 그 행의 ev 에 있어야 함).
   - 이슈(`data/issues.json`): 새 사실이 이미 있는 이슈와 같은 사안이면 그 이슈의 `facts` 에 id 를 붙이고, 상황이 바뀌었으면 `line` 을 고친다 (숫자는 묶인 사실에 있는 것만). 같은 사안의 사실이 둘 이상 새로 쌓이면 이슈를 새로 만든다. 끝난 사안은 `status` 를 `closed` 로. 형식은 `tools/events_check.py` 머리말.
   - 다가오는 일정(`data/catalysts.json`): 사실에 날짜가 정해진 앞일(실적 발표, 협상, 시한, 총회, 상장, 회의)이 나오면 넣는다. 결과에 따라 누가 웃고 우는지가 분명하면 `scenarios` 에 좋게 풀릴 때(`good`)와 나쁘게 풀릴 때(`bad`)를 적는다. 표시 규칙은 6번과 같고, 어느 쪽이 될지 예측하지 않는다. 지난 일정은 지운다. `data/earnings.json` 의 `calendar` 에도 같은 날짜·산업으로 적어 둔다.
   - `python tools/events_check.py` 가 통과해야 한다.
   - 2027 전망 추적(`data/outlook_track.json`): 새 사실이 그 산업의 강세론(`data/outlook.json` 의 `out[산업].bull`) 근거면 `chains[산업].bull` 에, 약세론(`bear`) 근거면 `bear` 에 id 를 붙인다. 호재·악재 표시만 보고 넣지 않는다. 그 글에 적힌 논리(수요·가격·투자·규제·경쟁 등)와 직접 이어질 때만 넣고, 한 사실은 한쪽에만 둔다.
   - 테마(`data/themes.json`): 여러 산업에 걸친 새 흐름이 사실 셋 이상으로 확인되면 테마를 만든다(`id`·`name`·`why`·`kw` 낱말·`roles` 단계별 회사 id). `why` 에는 숫자와 전망을 쓰지 않는다. `data/trends.json`(떠오르는 낱말, 자동)을 힌트로 볼 수 있다. 이미 있는 테마에 새 회사가 분명히 들어가면 그 단계에 더한다.
   - `python tools/deep_check.py --drop` 이 통과해야 한다 (보관 기간이 지난 사실 id 는 지운다).
   - 끝으로 `python tools/reported.py` 를 돌려 `data/reported.json`('다음 차례' 화면: 이번 분기 실적이 나온 회사와 아직인 회사)을 새로 만든다. 분기가 바뀌면 `data/earnings.json` 의 `quarter` 를 먼저 고친다.
10. `python -m unittest -q test_digest.py test_fixes.py test_reported.py test_events.py test_signals.py` 통과를 확인하고, `data/digest.json`·`data/digest_month.json`·`data/brief.json`·`data/earnings.json`·`data/metrics.json`·`data/reported.json`·`data/issues.json`·`data/catalysts.json`·`data/outlook_track.json`·`data/themes.json`·`data/corrections.json`·`data/radar.json`·`data/kb/`·`data/train/` 만 커밋해 `main` 에 올린다. (`data/train/YYYY-MM.jsonl` 은 `--publish` 가 재료 제목과 실린 사실을 쌓는 학습 기록이고, `data/radar.json` 과 `data/kb/` 는 `--publish` 가 다시 만드는 휴대폰 '한 다리 알림' 재료와 회사별 정리본이다.) 메시지: `팩트 요약 HH:MM`.
   - 수집기도 매시간 main 에 커밋하므로 올리기 전에 `git pull --rebase origin main` 을 한다. 밀리면 한 번 더 받고 다시 올린다.
   - 통과한 사실이 0개면 커밋하지 않는다.
11. 끝나면 산업별로 몇 개를 올렸는지, 검사에서 몇 개가 떨어졌는지 한두 줄로 남긴다.
