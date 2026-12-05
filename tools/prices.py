"""주가 수집 → data/prices/ (개인판 2의 반응 괴리·주가 차트용)

  data/prices/c/<종목 id>.json   {"id", "s": 야후 심볼, "u": 통화, "b": 비교 지수 키, "d": [날짜], "c": [종가]}  최근 260거래일
  data/prices/c/_<지수 키>.json   비교 지수 (KOSPI·KOSDAQ·S&P500 등)
  data/prices/index.json        종목별 마지막 종가와 1·5·20·60거래일 등락률, 52주 고가·저가
  data/prices/symbols.json      찾아 둔 심볼 (다음 실행에서 다시 찾지 않는다)

한국 종목은 네이버 차트(fchart), 해외 종목은 네이버 해외주식 차트(api.stock.naver.com)로 받는다.
해외 종목 코드(로이터 코드)는 네이버 자동완성으로 찾아 symbols.json 에 적어 둔다. 야후 차트는 열려 있을 때만 먼저 쓴다
(GitHub Actions 에서는 야후가 429로 막히는 일이 많다).
받지 못한 종목은 이전 파일을 그대로 둔다. GitHub Actions에서 돈다 (이 작업 공간에서는 바깥 사이트가 막혀 있다).

  python tools/prices.py [--only id,id] [--range 1y]
  python tools/prices.py --long        # 긴 기록(약 3년, 780거래일) → data/prices/long/ (주 1회, prices_long.yml)

긴 기록은 화면이 읽지 않는다 (화면은 c/ 의 1년치만). 닮은 과거 장부(tools/cases.py)와 조건 검색 성적표(tools/screen_eval.py)가
long/ 앞부분에 c/ 의 최근 값을 이어 붙여 쓴다(load_series). 하루 두 번 커밋되는 c/ 를 3배로 키우지 않으려고 따로 둔다.
"""
import datetime as dt
import glob
import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import price_basis as PB
import price_obs as PO  # noqa: E402


def NOW():
    """관측 시각 (UTC). 시험에서 바꿀 수 있게 함수로"""
    return dt.datetime.now(dt.timezone.utc)


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/prices"
KEEP = 260
KEEP_LONG = 780                 # 약 3년 (--long)
LONG = [False]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
SUF = {"JP": ".T", "HK": ".HK", "TW": ".TW", "DE": ".DE", "FR": ".PA", "NL": ".AS", "GB": ".L", "CH": ".SW",
       "DK": ".CO", "SE": ".ST", "IT": ".MI", "FI": ".HE", "AU": ".AX", "CA": ".TO", "BE": ".BR", "SA": ".SR",
       "ES": ".MC", "NO": ".OL", "IN": ".NS", "SG": ".SI", "IL": ".TA", "BR": ".SA", "AT": ".VI", "PL": ".WA"}
# 비교 지수: 심볼 끝(거래소)으로 고른다
BENCH = {"KOSPI": ("^KS11", "코스피"), "KOSDAQ": ("^KQ11", "코스닥"), "SPX": ("^GSPC", "S&P 500"), "N225": ("^N225", "닛케이 225"),
         "TWII": ("^TWII", "대만 가권"), "HSI": ("^HSI", "항셍"), "CSI300": ("000300.SS", "CSI 300"), "DAX": ("^GDAXI", "DAX"),
         "CAC": ("^FCHI", "CAC 40"), "FTSE": ("^FTSE", "FTSE 100"), "AEX": ("^AEX", "AEX"), "SMI": ("^SSMI", "SMI")}
# 네이버에 없는 지수(SMI 등)는 받지 못하면 그 나라 회사도 '지수 대비'를 쓰지 않는다 (reactions.py 가 지수 0%로 두지 않고 건너뛴다)
BENCH_BY_SUF = {".KS": "KOSPI", ".KQ": "KOSDAQ", ".T": "N225", ".TW": "TWII", ".TWO": "TWII", ".HK": "HSI", ".SS": "CSI300",
                ".SZ": "CSI300", ".DE": "DAX", ".PA": "CAC", ".L": "FTSE", ".AS": "AEX", ".SW": "SMI"}


BENCH_BY_CC = {"US": "SPX", "JP": "N225", "TW": "TWII", "HK": "HSI", "CN": "CSI300", "DE": "DAX", "FR": "CAC", "GB": "FTSE",
               "NL": "AEX", "CH": "SMI"}
NAVER_IDX = {"SPX": ".INX", "N225": ".N225", "TWII": ".TWII", "HSI": ".HSI", "CSI300": ".CSI300", "DAX": ".GDAXI", "CAC": ".FCHI",
             "FTSE": ".FTSE", "AEX": ".AEX", "SMI": ".SSMI"}
NATION = {"US": "USA", "JP": "JPN", "TW": "TWN", "HK": "HKG", "CN": "CHN", "DE": "DEU", "FR": "FRA", "GB": "GBR", "NL": "NLD",
          "CH": "CHE", "DK": "DNK", "SE": "SWE", "IT": "ITA", "FI": "FIN", "AU": "AUS", "CA": "CAN", "BE": "BEL", "ES": "ESP",
          "NO": "NOR", "IN": "IND", "SG": "SGP", "IL": "ISR", "BR": "BRA", "SA": "SAU", "AT": "AUT"}


def bench_of(sym, cc="", market=""):
    """비교 지수: 한국은 코스피·코스닥, 해외는 나라별 대표 지수 (모르는 나라는 S&P 500)"""
    if cc == "KR" or re.search(r"\.(KS|KQ)$", sym or ""):
        return "KOSDAQ" if "코스닥" in (market or "") or (sym or "").endswith(".KQ") else "KOSPI"
    if cc:
        return BENCH_BY_CC.get(cc, "SPX")
    m = re.search(r"(\.[A-Z]{1,3})$", sym or "")
    return BENCH_BY_SUF.get(m.group(1), "SPX") if m else "SPX"


def candidates(code, cc, market=""):
    """회사 코드 → 야후 심볼 후보 (앞의 것부터 시도)"""
    parts = [p.strip() for p in str(code or "").split("·")]
    home = parts[0]
    if not home or home.startswith("비상장") or home == "—":
        return []
    out = []
    if cc == "KR":
        if not re.fullmatch(r"\d{6}|\d{5}[A-Z0-9]", home):
            return []
        return [home + ".KQ", home + ".KS"] if "코스닥" in (market or "") else [home + ".KS", home + ".KQ"]
    if cc == "CN" and re.fullmatch(r"\d{6}", home):
        out.append(home + (".SS" if home.startswith(("6", "9")) else ".SZ"))
    elif cc == "HK" or (cc == "CN" and re.fullmatch(r"\d{4,5}", home)):
        out.append(home.lstrip("0").zfill(4) + ".HK")
    elif cc in SUF and cc != "US":
        out.append(home + SUF[cc])
    if re.fullmatch(r"[A-Z][A-Z.\-]{0,6}", home):
        out.append(home.replace(".", "-"))
    for e in parts[1:]:
        if re.fullmatch(r"[A-Z][A-Z.\-]{0,6}", e):
            out.append(e.replace(".", "-"))
    seen = []
    for s in out:
        if s not in seen:
            seen.append(s)
    return seen


def parse_yahoo(body):
    """야후 차트 응답 → (통화, [(날짜, 종가)])"""
    d = json.loads(body)
    r = ((d.get("chart") or {}).get("result") or [None])[0]
    if not r:
        return None, []
    meta = r.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    closes = q.get("close") or []
    rows = {}
    for t, c in zip(ts, closes):
        if c is None or not isinstance(c, (int, float)) or c <= 0:
            continue
        day = dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date().isoformat()
        rows[day] = float(c)
    return meta.get("currency") or "", sorted(rows.items())


def parse_naver(body):
    """네이버 차트(XML) → [(날짜, 종가)]  item data="YYYYMMDD|시가|고가|저가|종가|거래량" """
    text = body.decode("euc-kr", "ignore") if isinstance(body, bytes) else body
    rows = {}
    for m in re.finditer(r'data="(\d{8})\|[^|]*\|[^|]*\|[^|]*\|([\d.]+)\|', text):
        d, c = m.group(1), float(m.group(2))
        if c > 0:
            rows["%s-%s-%s" % (d[:4], d[4:6], d[6:])] = c
    return sorted(rows.items())


def merge(old_d, old_c, rows, keep=None):
    """이전 시계열과 새로 받은 것을 날짜로 합친다 (새 값 우선)"""
    keep = keep or (KEEP_LONG if LONG[0] else KEEP)
    m = dict(zip(old_d or [], old_c or []))
    for d, c in rows:
        m[d] = c
    days = sorted(m)[-keep:]
    return days, [m[d] for d in days]


LIMIT = {"KR": 0.3, "TW": 0.1, "CN": 0.2}   # 하루 가격 제한폭

# 일본(도쿄증권거래소) 제한값폭: 비율이 아니라 기준값(전날 종가) 구간별 금액 (JPX 制限値幅 표 — kabu.com 制限値幅 표로 대조, 2026-12-03)
# (기준값 미만, 제한폭 엔). 연속 상·하한가 때 임시로 넓히는 경우는 아래 1.5배 여유로 흡수한다
JP_LIMIT = [(100, 30), (200, 50), (500, 80), (700, 100), (1000, 150), (1500, 300), (2000, 400), (3000, 500),
            (5000, 700), (7000, 1000), (10000, 1500), (15000, 3000), (20000, 4000), (30000, 5000), (50000, 7000),
            (70000, 10000), (100000, 15000), (150000, 30000), (200000, 40000), (300000, 50000), (500000, 70000),
            (700000, 100000), (1000000, 150000)]


def jp_limit(prev):
    """전날 종가 → 그날 제한폭 비율 (HEF-T01 F-014). 예: 6,000엔 → 1,000엔 → 0.167, 27엔 → 30엔 → 1.11"""
    for top, yen in JP_LIMIT:
        if prev < top:
            return yen / prev
    return 0.15


def adjust_splits(closes, cc):
    """가격 제한폭이 있는 시장에서 제한폭을 크게 넘는 하루 변화는 액면분할·병합 같은 주식 수 변화로 보고
    그 앞 종가들을 같은 비율로 맞춘다 (차트와 등락률이 가짜 급등락을 보이지 않게)
    한국·미국은 네이버가 수정주가를 준다 (HEF-T02 price_basis 확인, 2026-12-02). 일본은 분할 전 값을 그대로 줘서
    (HEF-T01 F-014: 브리지스톤 0.494배·스크린 0.478배·키엔스 0.200배가 하루 등락으로 들어감) 구간별 제한폭 표로 판정한다."""
    lim = LIMIT.get(cc)
    if (not lim and cc != "JP") or len(closes) < 2:
        return closes
    c = list(closes)
    for i in range(len(c) - 1, 0, -1):
        if not c[i - 1] or not c[i]:
            continue
        if cc == "JP":
            lim = jp_limit(c[i - 1])
        r = c[i] / c[i - 1]
        if r > 1 + lim * 1.5 or r < 1 - min(0.9, lim * 1.5):
            k = round(1 / r) if r < 1 else round(r)          # 보통 2:1, 3:1 같은 정수 비율
            f = (1 / k if r < 1 else k) if k >= 2 else r
            if not (1 - lim <= r / f <= 1 + lim):            # 정수 비율로 맞춰도 제한폭 밖이면 그날 변화를 통째로 맞춘다
                f = r
            c[:i] = [x * f for x in c[:i]]
    return [rnd(x) for x in c]


def rnd(x):
    """가격 반올림: 큰 값은 소수점 없이, 작은 값은 유효숫자 5자리"""
    if x >= 1000:
        return round(x)
    if x >= 1:
        return round(x, 2 if x < 100 else 1)
    return float("%.5g" % x)


def pct(a, b):
    return round((a / b - 1) * 100, 2) if a and b else None


def summary(days, closes):
    """종가 시계열 → 등락률 요약"""
    if not closes:
        return None
    last = closes[-1]

    def back(n):
        return pct(last, closes[-1 - n]) if len(closes) > n else None
    win = closes[-252:]
    return {"c": last, "dt": days[-1], "r1": back(1), "r5": back(5), "r20": back(20), "r60": back(60),
            "hi": max(win), "lo": min(win)}


def get(url, tries=2, timeout=12):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            code = getattr(e, "code", 0)
            if code == 404:
                break
            time.sleep(4 if code == 429 else 1.2 * (i + 1))
    raise RuntimeError(str(last)[:120])


def fetch_yahoo(sym, rng):
    body = get("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=1d" % (urllib.parse.quote(sym), rng))
    return parse_yahoo(body)


def parse_naver_foreign(body):
    """네이버 해외주식 일봉 → [(날짜, 종가)]"""
    d = json.loads(body)
    if isinstance(d, dict):
        d = d.get("priceInfos") or []
    rows = {}
    for x in d or []:
        ld, c = str(x.get("localDate") or ""), x.get("closePrice")
        if re.fullmatch(r"\d{8}", ld) and isinstance(c, (int, float)) and c > 0:
            rows["%s-%s-%s" % (ld[:4], ld[4:6], ld[6:])] = float(c)
    return sorted(rows.items())


def naver_range(days=None):
    days = days or (1130 if LONG[0] else 380)
    end = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)
    start = end - dt.timedelta(days=days)
    return start.strftime("%Y%m%d0000"), end.strftime("%Y%m%d2359")


def fetch_naver_foreign(rc, kind="item"):
    a, b = naver_range()
    body = get("https://api.stock.naver.com/chart/foreign/%s/%s/day?startDateTime=%s&endDateTime=%s" % (kind, urllib.parse.quote(rc), a, b))
    return parse_naver_foreign(body)


def naver_codes(code, cc):
    """네이버 자동완성으로 로이터 코드 찾기 (같은 나라, 같은 코드인 것)"""
    try:
        d = json.loads(get("https://ac.stock.naver.com/ac?" + urllib.parse.urlencode({"q": code, "target": "stock"}), tries=1))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in d.get("items") or []:
        if NATION.get(cc) and it.get("nationCode") != NATION[cc]:
            continue
        if str(it.get("code", "")).upper() == code.upper() and it.get("reutersCode"):
            out.append(it["reutersCode"])
    return out


# 네이버 해외주식은 미국·일본·중국·홍콩만 다룬다. 유럽 등 회사 가운데 미국에도 상장(또는 예탁증서)된 것은 그 값을 쓴다 (달러, 비교 지수 S&P 500).
# 같은 회사의 미국 상장이 확실한 것만 적는다 (티커만 같은 다른 회사로 잘못 받지 않도록 추측하지 않는다).
US_LINE = {"arm": "ARM", "asml": "ASML", "nok": "NOK", "eric": "ERIC", "ccj": "CCJ", "shel": "SHEL", "bhp": "BHP", "rio": "RIO",
           "vale": "VALE", "baba": "BABA", "tme": "TME", "spot": "SPOT", "nvo": "NVO", "azn": "AZN", "nvs": "NVS", "gsk": "GSK",
           "sny": "SNY", "nxp": "NXPI", "mobileye": "MBLY", "pdd": "PDD", "celestica": "CLS", "magna": "MGA", "sony": "SONY"}


def fetch_twse(code, months=None):
    """대만 증권거래소(TWSE) 월별 일봉 → [(날짜, 종가)]  날짜는 민국 연도(115/11/12)"""
    rows = {}
    months = months or (37 if LONG[0] else 13)
    today = dt.date.today()
    for k in range(months):
        y, m = today.year, today.month - k
        while m <= 0:
            y, m = y - 1, m + 12
        body = get("https://www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=%d%02d01&stockNo=%s" % (y, m, code), tries=1)
        d = json.loads(body)
        for r in d.get("data") or []:
            mm = re.fullmatch(r"(\d{2,3})/(\d{2})/(\d{2})", str(r[0]).strip())
            try:
                c = float(str(r[6]).replace(",", ""))
            except (ValueError, IndexError):
                continue
            if mm and c > 0:
                rows["%d-%s-%s" % (int(mm.group(1)) + 1911, mm.group(2), mm.group(3))] = c
        time.sleep(0.4)
        if k == 0 and not rows:
            break
    return sorted(rows.items())


def foreign_guesses(code, cc):
    """자동완성에 없을 때 시도할 로이터 코드"""
    if cc == "US":
        return [code + ".O", code, code + ".K"]
    if cc == "JP":
        return [code + ".T"]
    if cc == "TW":
        return [code + ".TW", code + ".TWO"]
    if cc == "HK" or (cc == "CN" and re.fullmatch(r"\d{4,5}", code)):
        return [code.lstrip("0").zfill(4) + ".HK"]
    if cc == "CN":
        return [code + (".SS" if code.startswith(("6", "9")) else ".SZ")]
    return []


def fetch_naver(code):
    body = get("https://fchart.stock.naver.com/sise.nhn?symbol=%s&timeframe=day&count=%d&requestType=0" % (code, KEEP_LONG if LONG[0] else KEEP))
    return "KRW", parse_naver(body)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def markets():
    m = {}
    for p in glob.glob(str(ROOT / "data/cards/*.json")):
        if p.endswith("index.json"):
            continue
        c = load(p, {}) or {}
        if c.get("id"):
            m[c["id"]] = c.get("market") or ""
    return m


YAHOO_OK = [True]
# HEF-T01 F-016: 시작 때 MSFT 1회가 통과해도 곧바로 429로 막히는 일이 잦다. 그때 종목마다 재시도 대기(4초×2)를
# 하다 보면 1,061종목이 25분 한도를 넘어 실행 전체가 취소되고 그날 주가가 하나도 저장되지 않았다
# (2026-11-26, 2026-12-02). 야후가 연속으로 이만큼 실패하면 이번 회차에서는 야후를 끈다.
YAHOO_TRIP = 8
YAHOO_STREAK = [0]
_YLOCK = threading.Lock()


def yahoo_result(ok):
    """야후 한 번의 성공·실패를 기록한다. 연속 실패가 YAHOO_TRIP에 이르면 YAHOO_OK를 끈다."""
    with _YLOCK:
        if ok:
            YAHOO_STREAK[0] = 0
            return
        YAHOO_STREAK[0] += 1
        if YAHOO_OK[0] and YAHOO_STREAK[0] >= YAHOO_TRIP:
            YAHOO_OK[0] = False
            print("야후 연속 실패 %d회: 이번 회차는 야후를 끔 (네이버·대만거래소만 사용)" % YAHOO_STREAK[0], flush=True)


CUR = {"US": "USD", "JP": "JPY", "TW": "TWD", "HK": "HKD", "CN": "CNY", "DE": "EUR", "FR": "EUR", "NL": "EUR", "IT": "EUR", "ES": "EUR",
       "FI": "EUR", "BE": "EUR", "AT": "EUR", "GB": "GBP", "CH": "CHF", "DK": "DKK", "SE": "SEK", "NO": "NOK", "AU": "AUD", "CA": "CAD",
       "IN": "INR", "SG": "SGD", "IL": "ILS", "BR": "BRL", "SA": "SAR"}


def one(item, known, rng):
    """한 종목 받기 → (id, 심볼, 통화, rows, 메모)"""
    cid, c, market = item
    cc = c.get("country") or ""
    cands = candidates(c.get("code"), cc, market)
    if cc != "KR":                                   # 해외: 네이버 해외주식 (찾아 둔 코드 → 자동완성 → 추측)
        tried = []
        k = known.get(cid) or ""
        homes = [p.strip() for p in str(c.get("code") or "").split("·") if p.strip()]
        rcs = ([k[2:]] if k.startswith("n:") else [])
        for h in homes:
            rcs += naver_codes(h, cc) if not rcs else []
        for h in homes:
            rcs += foreign_guesses(h, cc)
        us = homes[1:] + ([US_LINE[cid]] if cid in US_LINE else [])
        for e in us:                                 # "2330 · TSM" 처럼 미국 예탁증서가 같이 적힌 경우, 미국에도 상장된 회사
            rcs += naver_codes(e, "US") + foreign_guesses(e, "US")
        for rc in rcs:
            if rc in tried:
                continue
            tried.append(rc)
            try:
                rows = fetch_naver_foreign(rc)
                if len(rows) >= 5:
                    ucc = "US" if rc in [x for e in us for x in foreign_guesses(e, "US")] or (us and rc.split(".")[0] in us) else cc
                    return cid, "n:" + rc, CUR.get(ucc, ""), rows, "naver"
            except Exception:  # noqa: BLE001
                pass
            if len(tried) >= 6:
                break
        if cc == "TW" and re.fullmatch(r"\d{4}", homes[0] if homes else ""):
            try:
                rows = fetch_twse(homes[0])
                if len(rows) >= 5:
                    return cid, "TWSE:" + homes[0], "TWD", rows, "twse"
            except Exception:  # noqa: BLE001
                pass
    if cc == "KR" and cands:                         # F-016: 한국은 네이버(수정주가 확인됨)를 먼저, 야후는 예비로만
        code = cands[0].split(".")[0]
        try:
            cur, rows = fetch_naver(code)
            if len(rows) >= 5:
                sym = known.get(cid) if known.get(cid) in cands else cands[0]
                return cid, sym, cur, rows, "naver"
        except Exception:  # noqa: BLE001
            pass
    for sym in cands:
        if not YAHOO_OK[0]:
            break
        try:
            cur, rows = fetch_yahoo(sym, rng)
        except Exception as e:  # noqa: BLE001
            yahoo_result("404" in str(e))            # 404는 없는 심볼일 뿐 막힌 게 아님 → 연속 실패로 세지 않음
            time.sleep(0.15)
            continue
        yahoo_result(True)                           # 응답이 왔으면 막힌 것은 아님 (빈 자료는 종목 문제)
        if len(rows) >= 5:
            return cid, sym, cur, rows, "yahoo"
        time.sleep(0.15)
    return cid, None, None, [], "실패"


def main(argv):
    only = set()
    rng = "1y"
    for i, a in enumerate(argv):
        if a == "--only" and i + 1 < len(argv):
            only = set(argv[i + 1].split(","))
        if a == "--range" and i + 1 < len(argv):
            rng = argv[i + 1]
    if "--long" in argv:
        LONG[0] = True
        rng = "3y"
    sub = "long" if LONG[0] else "c"
    (OUT / sub).mkdir(parents=True, exist_ok=True)
    cos = load(ROOT / "config/companies.json", {})
    mk = markets()
    known = load(OUT / "symbols.json", {}) or {}
    items = [(k, v, mk.get(k, "")) for k, v in cos.items()
             if (not only or k in only) and candidates(v.get("code"), v.get("country") or "", mk.get(k, ""))]
    t0 = time.time()
    try:                                       # 야후가 막혔으면 처음부터 네이버(한국 종목)만 쓴다
        YAHOO_OK[0] = len(fetch_yahoo("MSFT", "5d")[1]) > 0
    except Exception as e:  # noqa: BLE001
        YAHOO_OK[0] = False
        print("야후 시험 실패:", e)
    print("야후 %s · 종목 %d개" % ("사용" if YAHOO_OK[0] else "건너뜀", len(items)), flush=True)
    pb = PB.load()
    po = PO.load()
    today = dt.date.today().isoformat()
    ok, fail, via = 0, [], {"yahoo": 0, "naver": 0}
    done = 0
    with ThreadPoolExecutor(4) as ex:
        for cid, sym, cur, rows, how in ex.map(lambda it: one(it, known, rng), items):
            done += 1
            if done % 100 == 0:
                print("  %d/%d · 성공 %d · %.0f초" % (done, len(items), ok, time.time() - t0), flush=True)
            if not sym:
                fail.append(cid)
                continue
            p = OUT / sub / ("%s.json" % cid)
            old = load(p, {}) or {}
            if old.get("s") and old["s"] != sym:
                old = {}
            days, closes = merge(old.get("d"), old.get("c"), [(d, rnd(c)) for d, c in rows])
            cc = cos[cid].get("country") or ""
            closes = adjust_splits(closes, "US" if cur == "USD" else cc)
            # HEF-T01 F-003: 원천이 과거 가격을 소급 조정했는지 감시 → 가격 기준 원장 (과거 시가총액의 F)
            fm = dict(zip(days, closes))
            found = PB.detect(old.get("d"), old.get("c"), [(d, fm[d]) for d, _ in rows if d in fm])
            decisive = PB.record(pb, cid, found, today, last_stored=max(old.get("d") or [""]) or None)
            new_adj = found[0] == "adjust"
            if found[0] not in ("no_change",):
                print("  가격 기준 %s: %s" % (cid, found[:3] if new_adj else "%s %s" % (found[0], found[1] if found[0] == "unknown" else len(found[1]))), flush=True)
            PB.start(pb, [cid], today, decisive=decisive and bool(old.get("d")))   # 비교할 예전 값이 있던 회차만 감시로 인정
            # HEF-T01 F-003 경로 A: 장 마감 뒤 ~ 다음 장 시작 전에 받은 그날 원천 종가 (소급 조정 전 실제 가격)
            if rows and not LONG[0]:
                ld, lc = max(rows)
                PO.observe(po, cid, "US" if cur == "USD" else cc, ld, rnd(lc), NOW(), how, chain_since=PB.chain_since(pb, cid))
            b = "SPX" if cc != "KR" and cur == "USD" else bench_of(sym, cc, mk.get(cid, ""))
            save(p, {"id": cid, "s": sym, "u": cur or old.get("u", ""), "b": b, "d": days, "c": closes})
            if new_adj and not LONG[0]:
                fix_long(cid, found[1], found[2])            # 새 기준으로 저장한 최근 기록과 견줘 긴 기록을 맞춘다
            known[cid] = sym
            ok += 1
            via[how] = via.get(how, 0) + 1
    for key, (sym, name) in BENCH.items():
        try:
            if key in ("KOSPI", "KOSDAQ"):
                cur, rows = fetch_naver(key)
            elif key in NAVER_IDX:
                cur, rows = "", fetch_naver_foreign(NAVER_IDX[key], "index")
            else:
                cur, rows = fetch_yahoo(sym, rng)
            if len(rows) < 5:
                raise RuntimeError("자료 없음")
            p = OUT / sub / ("_%s.json" % key)
            old = load(p, {}) or {}
            days, closes = merge(old.get("d"), old.get("c"), [(d, round(c, 2)) for d, c in rows])
            save(p, {"id": "_" + key, "s": sym, "n": name, "u": cur, "d": days, "c": closes})
        except Exception as e:  # noqa: BLE001
            print("지수 실패", key, e)
    save(OUT / "symbols.json", dict(sorted(known.items())))
    PB.save(pb, today=today)
    if not LONG[0]:
        PO.save(po, today=today)
    if not LONG[0]:
        write_index()
    print("주가: 성공 %d (야후 %d · 네이버 %d · 대만거래소 %d) · 실패 %d · %.0f초" % (ok, via.get("yahoo", 0), via.get("naver", 0), via.get("twse", 0), len(fail), time.time() - t0))
    if fail:
        print("실패:", ",".join(fail[:60]) + (" …" if len(fail) > 60 else ""))
    if items and ok < len(items) * 0.3:
        print("✗ 성공이 30% 미만: 사이트가 막혔을 수 있음")
        return 1
    return 0


def fix_long(cid, ex, k):
    """원천이 소급 조정했는데 긴 기록(long/)이 아직 예전 기준이면 ex 앞 날짜를 같은 기준으로 (HEF-T01 F-003).
    긴 기록과 최근 기록이 겹치는 ex 앞 날짜에서 long/c 비율이 k 일 때만 바꾼다 (이미 맞으면 그대로)"""
    lp, cp = OUT / "long" / ("%s.json" % cid), OUT / "c" / ("%s.json" % cid)
    lg, rc = load(lp, {}) or {}, load(cp, {}) or {}
    cm = dict(zip(rc.get("d") or [], rc.get("c") or []))
    rs = [lv / cm[d] for d, lv in zip(lg.get("d") or [], lg.get("c") or []) if d < ex and cm.get(d) and lv]
    if not rs or abs(statistics.median(rs) / k - 1) > PB.TOL:
        return 0
    lg["c"], n = PB.rescale_long(lg["d"], lg["c"], ex, k)
    save(lp, lg)
    print("  긴 기록 %s: ex %s 앞 %d일을 1/%s 로 맞춤" % (cid, ex, n, k), flush=True)
    return n


def load_series(cid, root=None):
    """긴 기록(long/) 앞부분 + 최근 기록(c/). 같은 날짜는 c/ 값. 둘 다 없으면 None.
    닮은 과거 장부·조건 검색 성적표가 쓴다 (화면은 c/ 만 읽는다)."""
    base = Path(root) if root else OUT
    if base.name != "prices":
        base = base / "data" / "prices"
    c = load(base / "c" / (cid + ".json"))
    lg = load(base / "long" / (cid + ".json"))
    ok = lambda s: bool(s) and bool(s.get("d")) and len(s["d"]) == len(s.get("c") or [])   # noqa: E731
    if not ok(lg):
        return c if ok(c) else None
    if not ok(c):
        return lg
    if lg.get("s") and c.get("s") and lg["s"] != c["s"]:
        return c                                           # 심볼이 바뀌었으면 섞지 않는다
    first = c["d"][0]
    head = [(d, v) for d, v in zip(lg["d"], lg["c"]) if d < first]
    if head:
        # 이어 붙이는 자리에서 값이 크게 어긋나면(그 사이 액면분할 보정이 달랐다) 긴 기록 쪽을 비율로 맞춘다
        both = {d: v for d, v in zip(lg["d"], lg["c"])}
        if first in both and both[first]:
            f = c["c"][0] / both[first]
            if abs(f - 1) > 0.02:
                head = [(d, v * f) for d, v in head]
    out = dict(c)
    out["d"] = [d for d, _ in head] + list(c["d"])
    out["c"] = [v for _, v in head] + list(c["c"])
    return out


def write_index():
    idx = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "cos": {}, "bench": {}}
    for p in sorted(glob.glob(str(OUT / "c" / "*.json"))):
        s = load(p, {}) or {}
        sm = summary(s.get("d") or [], s.get("c") or [])
        if not sm:
            continue
        if s["id"].startswith("_"):
            sm.update({"n": s.get("n", ""), "s": s.get("s", "")})
            idx["bench"][s["id"][1:]] = sm
        else:
            sm.update({"u": s.get("u", ""), "b": s.get("b", "")})
            idx["cos"][s["id"]] = sm
    save(OUT / "index.json", idx)
    return idx


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
