# 공급망 뉴스 수집기

2시간마다 혼자 돌면서 공급망 지도의 35개 산업 뉴스를 모으고, 기사에 나온 종목을 태그하고, 같은 사건을 다룬 기사를 하나로 묶어 `data/news.json`에 쌓습니다. Claude도, 유료 API도, 서버도 필요 없습니다. GitHub가 무료로 대신 돌려줍니다.

## 어떻게 돌아가나

```
2시간마다 17분 (GitHub Actions가 자동 실행)
  └─ collect.py
       1. 산업마다 검색어 2묶음으로 구글 뉴스 RSS 검색 (최근 하루치)
       2. 버리기: 36시간 넘은 기사, [포토]·[인사] 같은 꼬리표, 제목에 산업 관련어가 없는 기사
       3. 종목 태그: 제목에서 1,107개 종목 이름을 찾음 (예: "LG엔솔" → LG에너지솔루션)
       4. 묶기: 제목이 비슷한 기사는 한 건으로 합치고, 몇 개 언론이 썼는지 셈
       5. 저장: 산업별 최근 7일, 최대 60건 → data/news.json
  └─ 결과를 저장소에 커밋
```

## 파일

| 파일 | 내용 |
|---|---|
| `collect.py` | 수집기 본체 |
| `test_collect.py` | 인터넷 없이 돌아가는 테스트. 매번 수집 전에 먼저 돈다 |
| `config/chains.json` | 35개 산업, 산업별 검색어, 산업에 속한 종목 |
| `config/companies.json` | 1,107개 종목과 별칭 |
| `config/overrides.json` | 별칭 손보기 (예: '머스크'는 해운사 머스크로 보지 않음) |
| `config/filters.json` | 버릴 제목 패턴, 보관 기간, 산업별 최대 건수 |
| `.github/workflows/collect.yml` | 2시간마다 자동 실행 설정 |
| `data/news.json` | 수집 결과 (자동 생성) |
| `data/status.json` | 마지막 실행 시각, 새 기사 수, 실패한 검색 (자동 생성) |

## 설치 (한 번만, 10분)

1. **GitHub 가입** (github.com). 이미 있으면 건너뜁니다.
2. **새 저장소 만들기**: 오른쪽 위 `+` → `New repository` → 이름 `supply-news` → **Private** 선택 → `Create repository`.
3. **파일 올리기**: 저장소 화면에서 `uploading an existing file` → 이 폴더 안의 파일과 폴더를 전부 끌어다 놓기 → `Commit changes`.
   - `.github` 폴더는 이름이 점으로 시작해서 숨겨져 보일 수 있습니다. 맥은 Finder에서 `Cmd + Shift + .` 을 누르면 보입니다.
   - 끌어다 놓기가 안 되면: `Add file` → `Create new file` → 파일 이름 칸에 `.github/workflows/collect.yml` 입력 → 내용 붙여넣기.
4. **첫 실행**: 저장소 위쪽 `Actions` 탭 → 왼쪽 `뉴스 수집` → 오른쪽 `Run workflow` → 초록 버튼.
5. 1~2분 뒤 초록 체크가 뜨면 `data/news.json` 이 생겨 있습니다. 이후로는 2시간마다 17분쯤 알아서 돕니다.

### 잘 안 될 때

- **빨간 X, 마지막 줄에 `Permission denied` / `403`**: `Settings` → `Actions` → `General` → 맨 아래 `Workflow permissions` 를 `Read and write permissions` 로 바꾸고 저장.
- **초록 체크인데 기사가 0건**: `data/status.json` 의 `errors` 를 보세요. 구글이 잠깐 막았으면 다음 시간에 대개 풀립니다.
- **제때 안 돎**: GitHub 예약 실행은 붐비면 몇 분~수십 분 늦거나 건너뜁니다. 2026년 11월 기록으로는 매시간 설정에서 하루 4번쯤만 돌았습니다.

## 비용

- Private 저장소: 매달 2,000분 무료. 뉴스 수집은 한 번에 2~3분(신호 계산 포함)이라 매시간이면 한 달 약 2,200분으로 이것만으로 한도를 넘는다. 그래서 2시간마다 돈다(약 1,100분). 기업 카드는 공시 숫자를 일요일에만 전체로 받고 다른 날은 공시가 나온 회사만 받는다(`tools/changed_cards.py`). 2026-11 기록: 카드 전체 받기 한 번 약 27분, 주가 한 번 약 6분.
- Public 저장소: 무제한 무료. 대신 모은 뉴스 목록이 누구에게나 보입니다.

## 손보기

- **검색어 바꾸기**: `config/chains.json` 의 `queries`. 한 묶음은 OR 로 이어집니다. 띄어쓰기가 있는 말은 한 덩어리로 검색됩니다.
- **종목이 엉뚱하게 잡힐 때**: `config/overrides.json` 에 `block_after` 나 `replace` 를 추가.
- **고친 뒤 확인**: 컴퓨터에 파이썬이 있으면 `python -m unittest test_collect.py` 로 테스트, `python collect.py --dry-run` 으로 저장 없이 실제 검색 결과 확인.

## 알아둘 점

- 구글 뉴스 RSS는 공식 API가 아니라서 개인적·비상업적으로 쓰는 게 맞습니다. 앱을 공개하거나 돈을 받으려면 정식 데이터 계약이 필요합니다.
- 네이버 검색 API는 쓰지 않았습니다. 2026년 9월 7일부터 바뀐 약관이 검색 결과를 저장·캐싱하거나 AI에 넣는 것을 금지하고, 새 키는 신용카드를 등록해야 하는 NAVER API HUB에서만 발급됩니다.
- 저장하는 것은 제목, 링크, 언론사, 시각, 종목 태그뿐입니다. 기사 본문은 저장하지 않습니다.

## 기업 카드

지도에 있는 1,107개 회사 모두 `company.html?id=<id>` 카드가 있습니다(목록은 `company.html`). 지도에서 회사를 누르면 `기업 카드` 버튼이 나옵니다. 가치평가·목표가·매수·매도 의견은 싣지 않습니다.

| 회사 | 카드에 나오는 것 |
|---|---|
| 모든 회사 | 소개, 사업 구조, 공급망(고객·공급사·지분·경쟁), 관련 뉴스, 출처 |
| 한국 상장사 561곳 | + DART: 분기 실적, 10년 영업이익률, 재무, 배당, 주식 수, 최근 공시, 정기보고서 제출 기한, 숫자로 본 점검 항목 |
| 미국 상장사·미국 상장 해외 회사 | + SEC EDGAR: 같은 항목 (달력 분기 이름으로 표시). 해외 회사는 SEC 등록 이름이 영문명과 맞을 때만 받는다 |
| `config/cards/` 에 사람이 쓴 회사 | + 사업부별 실적, 최근 일, 회사 계획, 같이 볼 숫자, 위험 요인, 주주환원 등 |

```
매일 아침 6시 43분 (GitHub Actions)
  └─ tools/changed_cards.py: 일요일이면 ALL, 다른 날은 최근 2일 안에 공시가 나온 회사
  └─ build_cards.py (ALL 이면 전체를 받고, 아니면 --offline 으로 전체를 다시 만든 뒤 그 회사들만 --only 로 받음)
       1. 지도(map.html)에서 회사 설명·공급망 관계를 읽음
       2. 한국은 DART, 미국은 SEC 에서 분기 실적, 10년 영업이익률, 재무, 배당, 주식 수, 최근 90일 공시를 받음
          (못 받은 날은 지난번 숫자를 그대로 씀)
       3. config/cards/<id>.json 에 사람이 쓴 내용이 있으면 그 값을 우선
       4. 금지어(config/banned_terms.json)·출처 검사를 통과한 카드만 data/cards/<id>.json 으로 저장
```

| 파일 | 내용 |
|---|---|
| `company.html` | 카드 화면 (모든 회사 공용). `company.html` 만 열면 카드 목록 |
| `build_cards.py` | 카드 만들기 |
| `test_build_cards.py` | 인터넷 없이 도는 테스트 |
| `config/cards/sec.json` | 삼성전자 카드에서 사람이 쓴 부분 (사업부별 실적, 최근 일, 회사 계획, 위험 요인 등) |
| `config/banned_terms.json` | 카드에 쓰면 안 되는 말과 예외 |
| `data/cards/` | 만들어진 카드 (자동 생성) |

**DART 키 넣기 (한 번만)**: opendart.fss.or.kr → 인증키 신청 (무료, 이메일로 바로 발급) → GitHub 저장소 `Settings` → `Secrets and variables` → `Actions` → `New repository secret` → 이름 `DART_API_KEY`, 값에 인증키 → 저장. 다음 날 아침부터 한국 상장사 카드에 숫자가 채워집니다. 키가 없으면 한국 회사는 숫자 없는 기본 카드로 남습니다.

**SEC 연락처 넣기 (권장)**: SEC 는 자동 수집기에 연락처를 요구합니다. 같은 곳에 `SEC_USER_AGENT` 이름으로 `내이름 내이메일@example.com` 형식을 넣으면 막힐 일이 줄어듭니다.

**해외 회사 티커가 미국 회사와 겹칠 때**: 에어리퀴드(AI)와 C3.ai처럼 본국 티커가 다른 미국 회사 티커와 같으면 엉뚱한 숫자가 들어간다. 그래서 해외 회사는 SEC 등록 이름에 지도 영문명의 핵심 단어가 모두 들어 있을 때만 숫자를 받는다. 미국 ADR이 따로 있으면 지도 코드에 `2330 · TSM`처럼 미국 티커를 뒤에 적는다(이 경우 바로 받는다). 상장폐지돼 종목코드가 없어진 한국 회사는 지난 숫자를 버린다.

**종목코드 검사**: `python tools/audit_codes.py` 는 지도의 한국 종목코드를 DART 회사 목록(이름·본사·설립일·시장)과, 해외 티커를 SEC 등록 이름과 맞춰 본 결과를 `audit/result.json` 에 쓴다. DART 키가 있는 곳(GitHub Actions)에서 돌린다.

**사람이 쓴 카드 고치기**: `config/cards/<id>.json` 을 고쳐 저장하면 몇 분 안에 카드가 다시 만들어집니다. 숫자는 출처(`src`) 원문 그대로 쓰고, 다 확인했으면 `"reviewed": true` 로 바꿉니다. 금지어가 들어가면 그 카드는 저장되지 않고 Actions 기록에 이유가 남습니다.

## 개인판과 출시판

같은 저장소에서 사이트 두 개가 나갑니다.

| | 개인판 | 출시판 |
|---|---|---|
| 주소 | industry-map-drab.vercel.app | 출시판 Vercel 프로젝트 |
| 올리는 것 | 저장소 전체 그대로 | `node build_public.mjs` 가 만든 `public/` 폴더만 |
| 뉴스 | `data/news.json` (구글 뉴스, 개인용) | `data/public_news.json` (이용 조건이 확인된 자료만, 아래 참고) |
| 판 설정 | 저장소의 `edition.js` | `public/edition.js` (빌드가 바꿔 씀) |

- `build_public.mjs` 는 **넣는 목록**에 적힌 파일만 담습니다. 새 파일을 출시판에 넣으려면 이 목록에 추가해야 합니다.
- 담은 뒤에 `data/news.json`, `.py` 파일, 구글 뉴스 링크(`news.google.com`)가 섞였는지 한 번 더 검사하고, 섞였으면 빌드를 멈춥니다. 그러면 출시판은 지난 배포가 그대로 유지됩니다.
- 정식 공개 전에는 `robots.txt` 로 검색 수집을 막습니다. 공개할 때 `build_public.mjs` 의 `LAUNCHED` 를 `true` 로 바꿉니다.
- 출시판 Vercel 설정: Build Command `node build_public.mjs`, Output Directory `public`, Install Command 비움.

### 출시판을 Cloudflare Pages 로 옮기기 (검토안, 아직 안 옮김)

Vercel 무료(Hobby)는 상업적 사용이 안 되고 Pro 는 월 $20 이다. Cloudflare Pages 무료는 상업적 사용이 되고 대역폭 제한이 없다.
출시판(`public/`)은 정적 파일 1,119개·13MB(2026-11)라 무료 한도(파일 2만 개, 파일당 25MB) 안이다.
Git 연동 빌드는 무료 월 500회인데 이 저장소는 하루 수십 번 저장하므로, 빌드를 쓰지 않는 직접 올리기(Direct Upload)로
'뉴스 수집' 작업 끝에서 4시간마다 올린다(`collect.yml` 마지막 단계). 키를 넣기 전에는 그 단계가 아무것도 하지 않는다.

1. Cloudflare 가입 → Workers & Pages → Create → Pages → 'Upload assets' 로 프로젝트 이름 `handari` 를 만든다 (아무 파일 하나 올려도 된다)
2. My Profile → API Tokens → Create Token → 권한 `Account · Cloudflare Pages · Edit` 로 토큰을 만든다
3. 대시보드 오른쪽의 Account ID 를 복사한다
4. GitHub 저장소 Settings → Secrets and variables → Actions 에 `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` 를 넣는다
5. Actions → '뉴스 수집' → Run workflow 로 한 번 올려 보고 `handari.pages.dev` 를 확인한다
6. 돈을 받기 시작하기 전에 Vercel 출시판 프로젝트(`industry-map-public`)를 끄고 도메인을 Cloudflare 쪽으로 옮긴다

### 출시판 뉴스 수집기 (`collect_public.py`)

매시간 개인판 수집기와 **같은 작업 안에서 동시에** 돈다. 개인판 수집기가 검색 사이에 쉬는 동안 끝나서 Actions 사용 시간이 거의 늘지 않는다. 출시판 테스트나 수집이 실패해도 개인판 수집과 저장은 그대로 된다.

| 자료 | 무엇을 | 이용 조건 | 상태 |
|---|---|---|---|
| 금융감독원 DART | 지도에 있는 한국 상장사 288곳의 주요 공시 (주요사항보고서 전부 + 실적·공급계약·배당·자사주·증자·조회공시 등) | 공공 공시 | 켜짐 (`DART_API_KEY` 필요, 기업 카드와 같은 키) |
| 미국 SEC EDGAR | 기업 카드가 SEC 에서 확인한 회사 285곳의 8-K(수시공시)·6-K(해외 발행사 보고). 첨부서류만 있는 8-K는 뺌 | 미국 정부 공시 | 켜짐 (Secret `SEC_USER_AGENT` 를 같이 씀) |
| 산업통상부 보도자료 | 목록 첫 화면을 매시간 한 번 읽고, 제목에 산업별 말(`press_terms`)이 있는 산업에 넣음 | 공공누리 제1유형 (출처 표시하면 상업 이용 가능) | 켜짐 |
| GDELT (해외 영어 기사 제목·링크) | 산업별 영어 검색어, 정해 둔 해외 언론만 | 상업 이용 가능, 출처·링크 표시 | **꺼짐**: GitHub Actions 서버에서 보낸 요청이 대부분 429(요청 너무 많음)로 막힘 |

- 설정: `config/public_sources.json` (공시 고르는 규칙, 보도자료 출처와 산업별 말, GDELT 검색어·언론 목록)
- 결과: `data/public_news.json` (화면용), `data/public_status.json` (마지막 실행·오류)
- 화면 아래 "자료:" 줄은 그 실행에서 실제로 쓴 자료만 적는다(공공누리·GDELT 는 출처 표시가 조건).
- 시험: `python -m unittest test_collect_public.py`, `python collect_public.py --dry-run` (인터넷 필요). `--dart-date 20261106` 으로 지난 날 공시를 받아 볼 수 있다.

## 개인판 2 (`v2.html` · `map2.html`)

구글 뉴스 재료로 Claude 가 쓴 사실 요약이 메인인 판이다. 개인용이고 출시판에는 들어가지 않는다 (`build_public.mjs` 금지 목록).
사실마다 호재·악재를 표시하고, 그 표시를 공급망 지도의 거래 관계·경쟁 묶음에 얹어 옆 회사로 번지는 곳을 계산한다.

화면은 아래 탭 다섯 곳(넓은 화면에서는 왼쪽 레일)으로 나뉜다. 하위 화면은 위쪽 막대에 뒤로 가기가 생기고, 뒤로 가면 보던 자리로 돌아간다.
색은 한국 증권 화면 관례대로 빨강 = 호재·상승, 파랑 = 악재·하락이고, 초록은 누를 수 있는 곳에만 쓴다.

| 탭 | 주소 | 들어 있는 것 |
|---|---|---|
| 오늘 | `v2.html` | 공급망 온도(35개 산업 30일 호재−악재 막대) · (5~10시) 아침 브리핑 바로가기 · 내 종목 · 핵심 5건 · 아직 조용한 연결 종목 3곳 · 숨은 수혜·피해 · 해외 → 한국 · 다가오는 일정 · 분위기가 바뀐 산업 · 시끄러운 곳 |
| 내 종목 | `v2.html#my` (`=direct`·`radar`·`near`) | 관심종목, 내 종목 일정, 내 피드(거르기), 뉴스 흐름, 반응 괴리, 공시 |
| 산업 | `v2.html#sectors` | 분위기가 바뀐 산업, 묶음별 35개 산업(온도·한 줄 요약), 지도·온도계·테마·전망·지표 보드·산업별 흐름 |
| 일정 | `v2.html#agenda` | 앞으로 2주, 이어지는 이슈, 실적 시즌, 다음 차례 |
| 찾기 | `v2.html#find=낱말` | 회사·산업·사건을 한 칸에서 찾기, 반응 괴리·시끄러운 곳·아직 조용한 연결 종목·숨은 수혜·해외→한국·거꾸로 찾기·수주·공시보다 먼저·지분·최근 공시(`#aux`) |
| 이 화면에 대해 | `v2.html#about` | 요약 규칙, 호재·악재와 색의 뜻 |

| 화면 | 주소 | 무엇을 |
|---|---|---|
| 오늘의 핵심 | `v2.html#today` (`=up`·`=down`) | 최근 이틀 사실을 중요도 순서로 (호재·악재가 분명할수록, 확인한 곳이 많을수록, 많이 번질수록 위) |
| 산업 온도계 | `v2.html#heat` | 산업별 최근 30일과 8주 흐름의 호재·악재 수, 분위기가 바뀐 산업(최근 30일 vs 그 전 30일). 분위기는 (호재−악재)÷(호재+악재)가 ±0.3을 넘는지로 정한다 |
| 사이클 지표 | `v2.html#cycle` (`=<산업>`) | 원자재·물가·환율·수요 지표 28개가 5년 중 어디쯤(백분위)이고 3달 동안 어느 쪽인지 → 사이클 시계(확장·둔화·수축·회복). 산업마다 판가 쪽·원가 쪽·수요 쪽. 산업 화면과 내 종목 겹침 지도('함께 노출된 바깥 요인')에도 나온다 |
| 다가오는 일정 | `v2.html#cal` | `data/catalysts.json` + 실적 일정 + 이슈의 다음 일정 + 분기보고서 기한. 시나리오마다 웃는 쪽·우는 쪽 |
| 이슈 | `v2.html#issues`, `#i-<이슈 id>` | `data/issues.json`: 같은 사안의 사실을 날짜순으로 이은 묶음. 이슈마다 지금 단계(발생 → 확산 → 확인 → 마무리)와 그 까닭, 이 사건과 닮은 과거 |
| 실적 시즌 | `v2.html#season` | 예상 대비, 같은 산업 안 순위, 공급망 이웃의 실적, 이 실적이 번지는 곳 |
| 산업별 핵심 흐름 | `v2.html#month` | 산업마다 한 줄 요약·핵심 숫자·최근 사실, 기업별로 보기 |
| 내 종목 | `v2.html#my` | 관심종목(이 기기에만 저장)과 그 고객사·공급사·경쟁사 소식. 옆 회사의 일이 번져 오면 '레이더'. 내 종목에 걸린 진행 중 사건(마무리 안 된 이슈) |
| 찾기 | `v2.html#find=낱말` | 낱말이 들어간 사실을 찾고, 호재·악재가 걸린 종목을 공급망까지 따라가 모음 |
| 숨은 수혜주·피해주 | `v2.html#hidden` | 기사에 이름은 없지만 공급망으로 바로 이어진 회사 (최근 7일) |
| 해외 → 한국 | `v2.html#us` | 해외 회사만 나온 사실과 거기에 이어진 한국 종목 (최근 3일) |
| 기업 | `v2.html#co-<종목 id>` | 30일 뉴스 흐름(호재 위·악재 아래, 직접·번져 온 것), 실적, 얽힌 이슈, 다가오는 일정, 공급망 연결, 사건 타임라인 |
| 다음 차례 | `v2.html#next` | 고객사·공급사·경쟁사는 실적을 냈는데 아직 실적이 확인되지 않은 회사 |
| 번지는 곳 | `v2.html#f-<사실 id>` | 사실 하나가 직접 → 1단계 → 2단계로 번지는 곳 |
| 지도에서 번지는 모습 | `map2.html#f-<산업>-<사실 id>` | 흐름도 칸에 빨강(호재)·파랑(악재)이 단계별로 켜짐 |
| 반응 괴리 | `v2.html#react` (`=my`) | 호재 표시인데 5거래일 동안 지수보다 3%p 넘게 못 오른 종목, 악재 표시인데 버틴 종목. 방향 표시의 성적 |
| 주가와 사실 | 기업 화면 | 1년 종가 차트 위 사실 점, 지수 대비 크게 움직인 날과 그 무렵 사실('왜 움직였나') |
| 2027 전망 추적 | `v2.html#outlook`, `#<산업>-outlook` | `data/outlook.json` 의 강세론·약세론에 Claude가 근거 사실을 붙인 줄다리기 (`data/outlook_track.json`) |
| 거꾸로 찾기 | `v2.html#graph=<id>[,<id>][|kr]` | 품목별 공급사·고객, 두 회사의 공통 공급사·고객, 허브, 병목(공급사가 한 곳뿐인 거래) |
| 수주·투자 | `v2.html#deals` (`=수주` 등) | DART 공급계약·시설투자·지분 투자 공시와 원문에서 읽은 금액, 매출 대비 비율 누적 |
| 지분·자사주 | `v2.html#own` (`=buyback`·`stake`·`fund`·`div`) | 최대주주·자사주·전환사채·유상증자·배당 공시 |
| 시끄러운 곳 | `v2.html#buzz` | 최근 24시간 기사 수가 평소 비중의 3배를 넘은 회사 |
| 테마 | `v2.html#themes`, `#theme=<id>` | Claude가 고른 테마(`data/themes.json`)의 가치사슬·거래·사실, 자동으로 센 떠오르는 낱말 |
| 두 종목 나란히 | `v2.html#vs=<id>,<id>` | 주가·실적·공시·재무 요약·1년 주가를 나란히. 기업 화면에는 재무 요약과 같은 단계 회사 비교 |
| 지표 보드 | `v2.html#ind` (`=<산업>`) | 핵심 숫자 79개(숫자·단위·기간 칸)와 기준값 알림(이 기기에만 저장) |
| 닮은 과거 | 사실 화면 | 문장·회사가 비슷한 지난 사실과 그 뒤 30일에 이어진 일, 주가 움직임 |
| 공시로 확인된 거래 | 기업 화면, 번지는 곳, 공급망 연결 | 최근 1년 DART 공급계약 공시로 확인된 '판 곳'·'이 회사에 팔았다고 공시한 곳'과 매출 대비 비율. 번지는 곳·공급망 칩에는 '공시 매출의 X%'가 붙고 앞으로 올라온다 |
| 공시로 새로 확인된 거래 | `v2.html#deals` | 공급계약 공시에 나왔는데 공급망 지도에 아직 없는 관계 (비중 큰 것부터) |
| 아직 조용한 연결 종목 | `v2.html#quiet` (`=down`) | 호재·악재가 공급망으로 이어졌는데 7일 동안 기사에 이름이 없고, 시끄럽지도 않고, 주가가 5거래일 동안 지수보다 3%p 넘게 같은 방향으로 움직이지 않은 한국 종목. 점수 = 새로움 × 확실함 × 공시 계약 무게 |
| 공시보다 먼저 짚은 기록 | `v2.html#lead` (`=same`·`chain`·`direct`) | 새 수주 공시마다 그 회사가 공시 전날까지 화면에 호재 가능으로 나왔는지. 상대방까지 짚음 / 공급망으로 짚음 / 호재로 나왔던 곳, 못 짚은 것도 센다. 며칠 먼저만, 수익률 없음 |
| 고친 기록 | `v2.html#fixes` (`=<사실 id>`) | 실린 사실을 고치거나 내린 기록과 까닭. 고친 사실 옆에 '고침' |
| 아침 브리핑 | `v2.html#am` | 지난 평일 15:30 장 마감 뒤에 나온 사실·해외 → 한국·새 수주 공시·새로 확인된 거래·조용한 종목·오늘 일정 |
| 내 종목 겹침 지도 | `v2.html#overlap` (`=<id>,<id>…`) | 관심종목끼리 최근 1년 주간 수익률 상관, 거래·경쟁·같은 고객·공급사·산업 관계, 최근 30일 같은 사실에 함께 걸린 횟수. 사실상 몇 종목만큼 나눠 담았나(n ÷ (1+(n−1)×평균 상관))와 한 묶음으로 움직이는 종목. 내 종목 탭에 요약 |
| 공유 카드 | 사실 화면 '카드로 공유' | 사실·이유·번지는 곳을 1080×1350 그림으로. 휴대폰은 공유 창, 컴퓨터는 내려받기 |

- 표시 형식과 검사: `digest.py` 의 `clean_impact` (`tone`·`impact`·`why`). 붙이는 기준은 `tools/digest_prompt.md` 6번.
- 신뢰 등급·사건 상태: `tools/trust.py`. 모든 사실에 `tier`(1 공식: DART·SEC·정부 원문 링크나 DART 장부 확인 · 2 시세·통계 · 3 보도)와 `state`(denied 부인·해명 · forecast 전망 · official · reported · single)를 붙인다. 공급망 계산 화면(숨은 수혜·조용한 종목·해외→한국·번지는 곳·만약에)에는 화면이 '추정'(4)을 붙인다. 부인·해명 상태는 공급망으로 번지지 않는다(`spread_rules.json` 의 `hold_states`).
- 발행 전 검사 3단계(`tools/trust.py`): 숫자는 같은데 단위(조·억·만)·통화(원·달러…)가 근거와 다르면, 대표·CEO 사임·선임 같은 경영진 변경인데 공식 원문도 없고 언론도 한 곳뿐이면 싣되 '근거 약함'(`weak: "leader"`)으로 표시하고 공급망으로 번지지 않는다. 저장 직전에는 모든 사실(지난 것 포함)에 등급·상태를 다시 붙이고 id·문장·출처·날짜·등급·상태가 하나라도 빠지면 저장하지 않는다(`digest.py` 의 `gate`). 지난 저장본을 다시 매기려면 `python tools/trust.py`, 검사만 `--check`.
- 번지는 계산: `spread.js` (요약과 지도가 같이 씀). 지도의 거래 관계에는 매출 비중이 없어서, 공시로 확인된 짝(`data/weights.json`)만 크기를 보여 준다.
- 공시 계약 장부와 가중치: `tools/weights.py` (매시간 수집 뒤, 주가 수집 뒤). 수주 공시를 `data/contracts.json` 에 3년 쌓고, 상대방 이름을 지도 회사와 맞춰(`config/party_alias.json`: 직접 지정·자회사→모회사·이름 숨긴 선주 묶음·비공개·공공 발주·회사 아님) '판 회사>산 회사' 짝마다 1년 건수·금액·매출 대비 비율을 센다 → `data/weights.json`. 정정 공시는 고친 값만, 지주회사가 다시 낸 자회사 계약은 한 번만. 못 맞춘 이름은 `unmatched` 에 남으니 가끔 보고 별칭을 더한다.
- 지난 수주 공시 채우기: Actions 의 '지난 수주 공시 채우기'(`backfill.yml`, 손으로 실행) → `tools/contracts_backfill.py` 가 OpenDART 에서 지도 회사의 지난 3년 공급계약 공시를 받아 `data/contracts_old.json` 에 쌓는다. 하루 요청 한도에 걸리면 다음 날 다시 돌리면 이어서 받는다.
- 이슈 단계: `v2.html` 의 `issueStage`. 마무리 = 이슈가 닫혔거나 14일 동안 새 사실 없음 · 확인 = 첫 사실 뒤에 실적·수주(`kind` earn·order) 사실이 붙었거나 이슈 회사의 수주·투자 공시가 나옴 · 확산 = 첫 사실 뒤에 새 사실이 붙었고 새 회사가 나오거나 공급망 1단계로 번짐 · 발생 = 그 밖.
- 정기보고서 매출처: Actions '정기보고서 매출처 읽기'(`customers.yml`, 매달 18일, 손으로도 실행) → `tools/customers.py` 가 사업·반기·분기보고서의 '주요 매출처·매입처' 문단과 표에서 상대방별 비중을 읽어 `data/customers.json` 에 쌓는다. 회사마다 지난번과 같은 보고서면 원문을 다시 받지 않는다. 화면에는 `show` 인 짝만 '보고서 매출의 X%'(또는 매입의 X%)로 나온다: 지도에 같은 방향 거래가 있고, 계열사(같은 그룹 이름)끼리가 아니고, 지주회사 보고서가 아닌 것. 나머지(지도에 없던 거래 등)는 사람이 볼 검토 목록이다. 시험: `python -m unittest test_customers.py`.
- 공시보다 먼저: `tools/lead.py` (매시간 수집 뒤) → `data/lead.json`. 한 번 판정한 공시는 고치지 않는다.
- 고친 기록: `python tools/fixes.py [work/fixes.json]` (형식은 파일 머리말) → `data/corrections.json`. `digest.py --publish` 와 `tools/impact_backfill.py` 가 이미 있던 표시를 바꿀 때도 남는다. `digest.py --publish` 는 재료 제목과 실린 사실을 `data/train/YYYY-MM.jsonl` 에 쌓는다(학습 기록, 근거 구절 없음).
- 경쟁 묶음: `python tools/export_graph.py` 가 `map.html` 의 `PEERS` 를 `data/graph.json` 에 같이 뽑는다. `map.html` 을 고치면 `tools/make_map2.py` 와 함께 다시 돌린다.
- 다음 차례 자료: `python tools/reported.py` → `data/reported.json` (기업 카드의 마지막 분기 + 공시 목록의 실적 공시). 공시 목록에 안 잡힌 지난 발표는 '아직'으로 남을 수 있다.
- 이미 실린 사실에 표시를 붙이거나 고칠 때: `python tools/impact_backfill.py` (파일 머리말 참고).
- 이슈·일정 검사: `python tools/events_check.py` (형식은 파일 머리말). 시나리오 표시는 사실과 같은 `clean_impact` 로 검사한다.
- 주가: `.github/workflows/prices.yml` 이 평일 하루 두 번(한국·미국 장 마감 뒤) `tools/prices.py`(야후 차트, 한국 종목은 네이버로 보충) → `data/prices/c/<id>.json`·`index.json` (한국·미국·일본·중국·홍콩은 네이버, 대만은 대만증권거래소, 유럽 회사는 미국 상장분이 있을 때만. 나머지 약 110곳은 주가 없음), 이어서 `tools/reactions.py` → `data/prices/reactions.json`. 작업 공간에서는 주가 사이트가 막혀 있어 Actions 에서만 돈다.
- 공시 갈래: `tools/filings.py` (매시간 수집 뒤, 주가 수집 뒤). 기업 카드·보조 공시의 공시 제목을 갈래로 나누고, DART 키가 있으면 수주·투자·자사주 원문을 한 번씩 읽어 금액을 적는다 → `data/deals.json`·`data/holdings.json`.
- 시끄러운 곳·떠오르는 낱말: `tools/buzz.py` (매시간 수집 뒤) → `data/buzz.json`·`data/trends.json`, 날짜별 기록 `data/buzz_hist.json`. 처음 한 번은 `--backfill` 로 git 기록의 지난 뉴스 파일을 읽어 기준을 채운다.
- Claude가 채우는 전망 근거·테마 검사: `python tools/deep_check.py [--drop]`.
- 사이클 지표: `.github/workflows/cycle.yml`(매일 08:20, 지표 목록·코드가 바뀌면 바로) → `tools/cycle.py` 가 FRED(키 없이)·중국 상품선물(시나)을 받아 `data/cycle.json`. 지표와 산업별 쪽(판가·원가·수요)은 `config/cycle.json`. D램 고정가·신조선가처럼 공개 시계열이 없는 것은 기사에서 읽은 값(`data/cycle_readings.json`, 출처 URL 필수)을 `python tools/cycle.py add <id> <YYYY-MM> <값> "<출처>" <URL>` 로 넣는다. 받지 못한 지표는 이전 값을 두고 '갱신 실패'로 보인다.
- 2027 전망 근거: `data/outlook_track.json` 의 asof 뒤로는 화면이 자동으로 붙인다(여러 언론·공시로 확인된 그 산업의 실적·수주·투자·제품·정책·시장·협력 사실, 산업 표시 호재 → 강세, 악재 → 약세, '자동'으로 표시).
- 쉬운 말 모드: 위쪽 '쉬운 말' 단추. 사실·사이클 지표 아래에 `config/glossary.json` 의 '시장·산업 말'·'공시와 실적' 풀이 첫 문장을 붙인다. 뜻이 여럿인 말(선물·임상 등)은 용어의 `m`(정규식)으로만 찾는다. 이 기기에만 저장.
- 달라진 것(`v2.html#delta`, 오늘 화면 맨 위): 지난 브리핑 시각(08:15·18:30) 뒤 새 사실, 다른 언론·공시로 확인된 단독 보도, 새로 부인된 일, 30일 분위기가 바뀐 산업, 기사량 평소의 2.5~3.5배인 '관심 초입', 내 종목에 닿은 새 소식. 서버 없이 화면이 계산한다.
- 캘린더(`v2.html#calendar`, 내 종목만 `#calendar=my`): `data/calendar.json` + 화면의 일정(catalysts·실적 일정·이슈 다음 단계·보고서 기한). `tools/cal_build.py` 가 `config/calendar_fixed.json`(직접 확인한 금리 결정·물가·고용·휴장·산업 행사, 출처 링크), 규칙 일정(옵션 만기·수출입동향·보고서 기한), DART 공급계약 종료일, IR 개최일(`tools/ir_events.py` → `data/ir_events.json`, 공시 원문의 일시·목적)을 합친다. 수집 작업마다 다시 만든다. 고정 일정은 해마다 `config/calendar_fixed.json` 에 새로 넣는다(확인일 `checked`).
- 오늘 화면 4칸: ① 내 종목 레이더(관심종목이 3개 이하이고 안내를 닫기 전이면 '10초 공급망 지도': 종목을 고르면 관심종목에 담기고 고객사·공급사·30일 소식이 펼쳐짐) ② 달라진 것 ③ 핵심 연쇄 TOP 3(번진 곳이 많은 사실, 민감도 순) ④ 사이클 괴리 스캐너 상위 3 + 성적표 요약.
- 사이클 괴리 스캐너(`v2.html#scan`): 국면 전환(5년 95%↑에서 3달 내림 / 20%↓에서 3달 오름), 기사와 실물 엇갈림(산업 30일 분위기 vs 판가·수요 쪽 지표 국면), 마진 스프레드(판가 쪽 5년 80%↑ + 원가 쪽 3달 −10%↓), 조용한 산업 깨어남(그 전 14일 사실 1건↓ → 7일 공식 호재 2건↑). 임계값은 가설.
- 추정 성적표(`v2.html#track`, `tools/track.py` → `data/track.json`, 주가 수집 뒤): 공급망 1단계 수혜·피해 가능을 T+14/30/90(달력일) 지수 대비로 채점. 거래 크기 확인·추정·기사에 나온 회사(비교)를 따로, 사실 하나 = 표본 하나, 기준율·95% 구간, 틀린 까닭 태그. 규칙은 `config/score_rules.json` 의 `track`(2026-11-22 고정) — 그 전 사실은 '지난 기록 채점'으로 따로 보인다. 공시보다 먼저·반응 괴리·조용한 종목 성적도 같은 화면에 같은 틀로.
- 데이터 칸 나누기 (화면 글자 대신 칸으로 저장):
  - 지표 보드: `tools/metric_parse.py` 가 `data/metrics.json` 타일마다 `x` 를 붙인다 — 갈래(금액·비율·수량·지수·범위·비교·날짜·글), 숫자(조·억·만·천 계산), 단위, 기간(제목 괄호), 어림값·이상·연율. 나눌 수 없는 글은 `text` 로 두고 억지로 숫자로 만들지 않는다. 알림은 금액·비율·수량·지수만. `tools/insights_check.py --build` 가 저장할 때 붙이고, 검사는 `x` 가 없으면 실패.
  - 수주·투자: `tools/weights.py` 의 `status()` 가 접수번호마다 정정본(원공시 링크)·정정됨(고친 공시 링크)·해지 공시·해지됨을 붙인다. 원공시가 3년 장부에 없으면 비워 두고, 해지 공시는 같은 회사 진행 계약이 딱 하나일 때만 잇는다(`m: 유일 후보`). 매출 인식은 분기 보고서와 맞춰 보기 전까지 `rev: 미확인`. 전체는 `data/contracts.json`, 화면에 나오는 것만 `data/weights.json` 의 `status`. 해지된 계약은 90일 합계에서 뺀다.
  - 거래 관계: `tools/edge_evidence.py` → `data/edge_evidence.json`. 지도 선마다 근거(DART 공급계약·정기보고서·10-K·핵심 거래 출처), 확인 등급(A 공시 확인 · B 출처 확인 · C 근거 미첨부 — 틀렸다는 뜻 아님), 마지막 확인일, 1년 넘으면 `old`. 연쇄 카드 공급망 칸에 ‘거래 확인’ 줄로 보인다. C 가 대부분(1,474개 중 1,395개)이라 출시 전 0단계 정리에서 출처를 붙인다.
- 시험: `python -m unittest test_metric_parse.py test_edge_evidence.py test_digest.py test_fixes.py test_reported.py test_events.py test_prices.py test_signals.py test_weights.py test_lead.py test_customers.py`

## 다음 단계

1. ~~매시간 검색·분류~~ ← 지금 여기
2. 핵심 문장 요약 (AI 없이: 기사 첫 문장 뽑기)
3. 화면 (산업 탭, 종목 필터, 폰 홈 화면 앱)

## 관계 정밀도 (2026-11-22)

지도 선(거래 관계)과 뉴스 태그의 정확도를 높인 장치들. `map.html` 의 회사·관계(`C`·`E`·`PEERS`)를 고친 뒤에는 아래 순서로 다시 만든다.

```
python tools/edge_types.py      # 관계 종류(ETYPE)·표준 품목 다시 정하기 → map.html
python tools/export_graph.py    # data/graph.json (관계 종류 t·품목 it·묶음 고객군 groups·영문 이름 en 포함)
python tools/make_map2.py       # map2.html
python -m unittest test_edge_types.py test_spread.py
```

| 파일 | 내용 |
|---|---|
| `tools/edge_types.py` | 관계 종류(거래·지분·기술·돈·정책)를 한 곳에서 정한다. 화면·파이썬 여러 곳이 각자 낱말로 짐작하던 것을 대신한다 |
| `config/edge_meta.json` | 사람이 붙이는 관계 정보: 종류(t), 표준 품목(it), 시작·끝(since·until — 끝난 날이 지나면 번짐에서 빠짐), 고객사 쪽 비중(cc) |
| `config/items.json` | 표준 품목표(HBM·변압기·조선 기자재 …). 관계마다 품목 코드가 붙는다 |
| `config/entity_members.json` | 묶음 고객군(하이퍼스케일러·미국 유틸리티·선주·빅파마)과 그 안 회사. 마이크로소프트 사실이 '하이퍼스케일러' 납품사로 번진다(방향 추정) |
| `config/spread_rules.json` | version 3: 반도체 장비·기판·디스플레이·방산·제약 품목 맞추기 추가 |
| `data/edge_evidence.json` | 선마다 근거 등급과 함께 양쪽 비중: 공급사 매출 중 %(sr), 고객사 쪽 무게(cr, 공시 계약 ÷ 고객사 매출 짐작이면 cr_est) |
| `config/tag_gold.json` · `tools/tag_eval.py` | 종목 태그 정답지 200건과 정확도 측정 (`data/tag_eval.json`). 별칭을 고친 뒤 `python -m unittest test_tag_eval.py` |
| `config/companies.json` `en` | 영문 정식 이름. 대소문자까지 같을 때만 태그한다 |

- 공시 상대방 이름은 영문 정식 이름으로도 맞춘다('The Boeing Company' → 보잉).
- 정기보고서 매출처: '○○ 등 53.7%' 처럼 여러 회사를 합친 비중은 버리고, 매출처/매입처 방향은 숫자 바로 앞의 말로 정한다.
- SEC 10-K: '…, respectively'·'percent'·'Revenue from X' 문장도 읽고, 이름 없는 큰 고객(Customer A 12%)은 `anon` 에 남긴다. 읽는 규칙(PARSER)이 바뀌면 지난 10-K 도 한 번 다시 읽는다.
