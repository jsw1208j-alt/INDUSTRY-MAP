"""기업 카드 빌더.

하루 한 번 실행되어 지도(map.html)에 있는 모든 회사의 '기업 카드' 데이터를 만든다.
  1. 모든 회사: 지도에서 이름·설명·공급망 관계·경쟁사를 읽는다.
  2. 한국 상장사: DART 오픈API에서 분기 실적, 10년 영업이익률, 재무, 배당, 주식 수,
     최근 공시를 받는다. (환경변수 DART_API_KEY 가 있어야 한다.)
  3. 미국 상장사(와 SEC에 공시하는 외국 회사): SEC EDGAR 에서 같은 항목을 받는다.
     (키는 필요 없고, SEC 규칙대로 연락처가 든 SEC_USER_AGENT 를 쓰면 막힐 일이 적다.)
  4. 숫자가 있으면 '숫자로 본 점검 항목', 영업이익·순이익 엇갈림, 법정 제출 기한을 자동으로 붙인다.
  5. config/cards/<id>.json 에 사람이 쓴 내용이 있으면 그 값을 우선한다.
  6. 금지어(투자 권유·가치 판단)와 출처를 검사해 통과한 카드만 data/cards/<id>.json 으로 저장한다.
파이썬 표준 라이브러리만 쓴다.

실행:  python build_cards.py              (키가 있는 만큼 수집해서 전체 카드)
       python build_cards.py --only sec   (한 회사만)
       python build_cards.py --offline    (인터넷 없이 지도·수동 내용만으로)
       python build_cards.py --dry-run    (저장하지 않고 검사 결과만 출력)
"""

import argparse
import io
import json
import os
import re
import sys
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config"
MANUAL_DIR = CONFIG / "cards"
OUT_DIR = ROOT / "data" / "cards"
KST = timezone(timedelta(hours=9))
DART_BASE = "https://opendart.fss.or.kr/api/"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"
SEC_SUBS = "https://data.sec.gov/submissions/CIK%010d.json"
UA = "Mozilla/5.0 (compatible; supply-news-cards/1.0)"
SEC_UA_DEFAULT = "supply-news-cards github.com/jsw1208j-alt/INDUSTRY-MAP"

DISCLAIMER = ("이 카드는 공시와 공개 자료를 정리한 것이며 투자 권유가 아닙니다. "
              "가치평가·목표가·매수·매도 의견을 담지 않습니다.")
REPRT_Q = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}
REPRT_NAME = {"11013": "1분기보고서", "11012": "반기보고서", "11014": "3분기보고서", "11011": "사업보고서"}
STALE_DAYS = 120
QUARTERS_SHOWN = 5
QHIST = 48          # 조건 검색 성적표(tools/screen_eval.py)용 분기 기록 (화면에는 안 보임, _fin.qhist). 2015년부터 약 12년
HIST_FROM = 2015    # DART 주요계정(fnlttMultiAcnt)이 주는 가장 오래된 해
HIST_YEARS = 2      # 한 번 실행에 새로 받는 오래된 해 수 (가장 덜 쌓인 해부터). 환경변수 CARDS_HIST_YEARS 로 바꿀 수 있다
HIST_MAX_SEC = 300  # 오래된 분기 받기에 쓰는 최대 시간(초). 회사별 상세를 받을 시간을 뺏지 않게


# ───────────────────────── 공통

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def today_kst():
    return datetime.now(KST).date()


def fmt_money(v, cur="KRW"):
    """카드 숫자(원화는 억 원, 그 밖은 백만 단위)를 화면 글자로."""
    if v is None:
        return "—"
    sign = "−" if v < 0 else ""
    a = abs(v)
    if cur == "KRW":
        if a >= 10000:
            return "%s%.1f조" % (sign, a / 10000)
        return "%s%s억" % (sign, format(int(round(a)), ","))
    if cur == "USD":
        if a >= 100000:
            return "%s%s억 달러" % (sign, format(int(round(a / 100)), ","))
        if a >= 100:
            return "%s%.1f억 달러" % (sign, a / 100)
        return "%s%s백만 달러" % (sign, format(int(round(a)), ","))
    return "%s%s백만 %s" % (sign, format(int(round(a)), ","), cur)


def fmt_eok(v):
    return fmt_money(v, "KRW")


def pct_change(new, old):
    if new is None or old in (None, 0) or old < 0:
        return None
    return (new - old) / old * 100


def fmt_pct(v, signed=True):
    if v is None:
        return None
    s = "%.1f%%" % abs(v)
    if not signed:
        return ("−" if v < 0 else "") + s
    return ("+" if v >= 0 else "−") + s


def _as_list(v):
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


# ───────────────────────── 지도 읽기

def _grab(src, name):
    """map.html 의 `const 이름 = <JSON>` 값을 읽는다. 같은 이름의 다른 변수(화면 스크립트의 지역 변수 등)는 건너뛴다."""
    for m in re.finditer(r"(?:const|let|var)\s+" + name + r"\s*=\s*", src):
        if src[m.end():m.end() + 1] not in "[{":
            continue
        try:
            obj, _ = json.JSONDecoder().raw_decode(src[m.end():])
        except ValueError:
            continue
        return obj
    return None


def read_map(path=ROOT / "map.html"):
    src = path.read_text(encoding="utf-8")
    m = {k: _grab(src, k) for k in ("C", "E", "ETAG", "ETYPE", "PEERS", "CHAINS", "KOSDAQ", "DESC", "PROF")}
    for k, empty in (("E", []), ("ETAG", {}), ("ETYPE", {}), ("PEERS", []), ("CHAINS", []), ("KOSDAQ", []), ("DESC", {}), ("PROF", {})):
        if m[k] is None:
            m[k] = empty
    cm = re.search(r"var\s+COUNTRY\s*=\s*\{([^}]*)\}", src)
    m["COUNTRY"] = dict(re.findall(r"(\w+):\s*\"([^\"]+)\"", cm.group(1))) if cm else {}
    return m


def companies(m):
    """기업이 아닌 항목(정부·시장·고객군, 코드 '—')을 뺀 모든 회사."""
    return [k for k, v in m["C"].items() if v[1] != "—"]


KR_CODE = r"\d{6}|\d{4}[0-9A-Z]\d"   # 2024년부터 새로 상장한 회사는 '0126Z0'처럼 영문이 섞인다


def stock_code(m, cid):
    if m["C"][cid][2] != "KR":
        return None
    code = str(m["C"][cid][1]).split("·")[0].strip()
    return code if re.fullmatch(KR_CODE, code) else None


def ticker(m, cid):
    """해외 상장사의 티커(또는 현지 종목코드). 비상장·미정이면 None."""
    if m["C"][cid][2] == "KR":
        return None
    t = str(m["C"][cid][1]).split("·")[0].strip()
    return t if re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,9}", t) else None


def listed_kr(m):
    return [k for k in companies(m) if stock_code(m, k)]


def listed_us(m):
    return [k for k in companies(m) if m["C"][k][2] == "US" and ticker(m, k)]


def sec_symbol(m, cid):
    """SEC 에서 찾을 티커와, 이름 확인 없이 믿어도 되는지.
    미국 회사: 티커 그대로(믿음). 해외 회사: 코드에 '2330 · TSM'처럼 미국 티커를 따로 적었으면 그 티커(믿음),
    아니면 본국 티커(같은 글자의 다른 미국 회사일 수 있어 SEC 회사 이름이 영문명과 맞을 때만 쓴다)."""
    c = m["C"][cid]
    if c[2] == "KR":
        return None, False
    if c[2] == "US":
        return ticker(m, cid), True
    for part in [p.strip() for p in str(c[1]).split("·")][1:]:
        if re.fullmatch(r"[A-Z][A-Z.\-]{0,5}", part):
            return part, True
    return ticker(m, cid), False


_NAME_STOP = {"inc", "corp", "corporation", "co", "ltd", "limited", "plc", "group", "holdings", "holding", "the",
              "company", "technologies", "technology", "international", "industries", "industrial", "energy", "systems",
              "class", "global", "and", "nv", "ag", "se", "sa", "spa", "asa", "oyj"}


def _name_tokens(s, keep_stop=False):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"['’`]", "", s)
    words = [t for t in re.split(r"[^a-z0-9]+", s) if t]
    if keep_stop:
        return {t for t in words if len(t) >= 2}
    return {t for t in words if len(t) >= 3 and t not in _NAME_STOP}


def same_company(eng, title):
    """지도 영문명과 SEC 등록 이름이 같은 회사를 가리키는지.
    영문명의 핵심 단어가 모두 SEC 이름에 들어 있어야 한다('Merck KGaA' ≠ 'Merck & Co').
    핵심 단어가 하나도 안 남는 짧은 이름('On Holding')은 흔한 단어까지 넣어 비교한다."""
    want = _name_tokens(eng)
    have = _name_tokens(title)
    if not want:
        want, have = _name_tokens(eng, True), _name_tokens(title, True)
    return bool(want) and want <= have


def eng_name(m, cid):
    return ((m.get("PROF") or {}).get(cid) or [""])[0] or m["C"][cid][0]


def prev_fin_ok(m, cid, fin):
    """지난번 숫자를 계속 써도 되는지. 상장폐지돼 종목코드가 없어진 한국 회사, 다른 미국 회사로 잘못 받은 숫자는 버린다."""
    if not fin:
        return True
    if fin.get("src") == "dart":
        return bool(stock_code(m, cid))
    return sec_fin_ok(m, cid, fin)


def sec_fin_ok(m, cid, fin):
    """지난번에 받아 둔 SEC 숫자를 계속 써도 되는지. 이름 확인이 필요한 해외 회사는 확인된 이름이 있어야 한다."""
    if not fin or fin.get("src") != "sec":
        return True
    t, trusted = sec_symbol(m, cid)
    if not t:
        return False
    return trusted or same_company(eng_name(m, cid), fin.get("sec_name", ""))


def market_info(m, cid):
    c = m["C"][cid]
    country = m["COUNTRY"].get(c[2], c[2])
    sc = stock_code(m, cid)
    if sc:
        return [{"code": sc, "label": "보통주"}], ("코스닥" if cid in m["KOSDAQ"] else "코스피")
    t = ticker(m, cid)
    if t:
        return [{"code": t, "label": "티커" if c[2] == "US" else "종목코드"}], country + " 상장"
    return [], country + " · " + str(c[1])


def rel_type(label, etype=None, key=None):
    """map.html 의 relType 과 같은 규칙. 지도의 ETYPE(tools/edge_types.py 가 정함)이 먼저."""
    if etype and key and etype.get(key):
        return etype[key]
    if re.search(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|(?:^|[^장])비용|결정", label):
        return "money"
    if re.search(r"최대주주|주주|지분|자회사|계열|투자|인수", label):
        return "stake"
    if re.search(r"라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서", label):
        return "tech"
    return "trade"


EV_ORDER = {"확인": 0, "보도": 1, "일반": 2}


def map_chain(m, cid, limit=8):
    C, tags = m["C"], m["ETAG"]

    def ev(e):
        t = tags.get("%s>%s>%s" % (e[0], e[1], e[2]), "")
        return {"r": "보도", "g": "일반"}.get(t, "확인")

    def row(other, e):
        return {"name": C[other][0], "id": other, "item": e[2], "note": e[3] if len(e) > 3 else "", "ev": ev(e)}

    cust, sup, other = [], [], []
    for e in m["E"]:
        if cid not in (e[0], e[1]) or e[0] not in C or e[1] not in C:
            continue
        t = rel_type(e[2], m.get("ETYPE"), e[0] + ">" + e[1] + ">" + e[2])
        if t == "trade":
            (cust if e[0] == cid else sup).append(row(e[1] if e[0] == cid else e[0], e))
        else:
            other.append(row(e[1] if e[0] == cid else e[0], e))
    peers, seen = [], set()
    for p in m["PEERS"]:
        if cid in p.get("m", []):
            for o in p["m"]:
                if o != cid and o in C and o not in seen:
                    seen.add(o)
                    peers.append({"name": C[o][0], "id": o, "item": p.get("t", ""), "note": "", "ev": ""})

    def top(rows):
        return sorted(rows, key=lambda r: EV_ORDER.get(r["ev"], 3))[:limit]

    groups = []
    for title, rows in (("파는 곳 (고객)", cust), ("사는 곳 (공급사)", sup), ("지분·협력·돈", other), ("경쟁·비교", peers)):
        if rows:
            groups.append({"title": title, "rows": top(rows), "total": len(rows)})
    return {"groups": groups}


def chain_titles(m, cid):
    out = []
    for c in m["CHAINS"]:
        if re.search(r'"%s"' % re.escape(cid), json.dumps(c.get("stages", []), ensure_ascii=False)):
            out.append(c.get("title", c.get("id", "")))
    return out


# ───────────────────────── 내려받기

class FetchError(Exception):
    pass


DartError = FetchError


class Pace:
    """여러 스레드가 같이 써도 호출 간격을 지키는 속도 조절기."""

    def __init__(self, interval):
        self.interval = interval
        self.lock = threading.Lock()
        self.next = 0.0
        self.calls = 0

    def wait(self):
        with self.lock:
            self.calls += 1
            now = time.monotonic()
            at = max(now, self.next)
            self.next = at + self.interval
        if at > now:
            time.sleep(at - now)


def _default_open(ua):
    def go(url):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=25).read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
    return go


class Dart:
    """DART 오픈API. 분당 1,000회를 넘지 않게 호출 사이를 띄운다."""

    def __init__(self, key, pause=0.07, opener=None):
        self.key = key
        self.pace = Pace(pause)          # 0.07초 간격 = 분당 약 850회 (한도 1,000회)
        self.open = opener or _default_open(UA)

    @property
    def calls(self):
        return self.pace.calls

    def raw(self, endpoint, **params):
        params["crtfc_key"] = self.key
        url = DART_BASE + endpoint + "?" + urllib.parse.urlencode(params)
        last = None
        for attempt in range(2):
            try:
                self.pace.wait()
                body = self.open(url)
                if body is None:
                    raise FetchError("404")
                return body
            except Exception as e:  # 네트워크 오류는 잠깐 쉬고 한 번 더
                last = e
                time.sleep(2)
        raise FetchError("%s 연결 실패: %s" % (endpoint, last))

    def get(self, endpoint, **params):
        for attempt in range(3):
            d = json.loads(self.raw(endpoint, **params).decode("utf-8"))
            st = d.get("status")
            if st == "000":
                return d
            if st == "013":            # 조회된 데이터 없음
                return {"status": "013", "list": []}
            if st in ("020", "800"):   # 요청 제한·점검: 쉬었다가 다시
                time.sleep(10 * (attempt + 1))
                continue
            raise FetchError("%s %s %s" % (endpoint, st, d.get("message", "")))
        raise FetchError("%s 요청 제한이 풀리지 않음" % endpoint)

    def corp_codes(self):
        """{종목코드: 고유번호}"""
        body = self.raw("corpCode.xml")
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            xml = z.read(z.namelist()[0])
        return parse_corp_codes(xml)


class Sec:
    """SEC EDGAR. 초당 10회 제한보다 천천히 부른다."""

    def __init__(self, ua=None, pause=0.12, opener=None):
        self.pace = Pace(pause)          # 0.12초 간격 = 초당 약 8회 (한도 10회)
        self.open = opener or _default_open(ua or SEC_UA_DEFAULT)

    @property
    def calls(self):
        return self.pace.calls

    def json(self, url):
        last = None
        for attempt in range(2):
            try:
                self.pace.wait()
                body = self.open(url)
                return None if body is None else json.loads(body.decode("utf-8"))
            except Exception as e:
                last = e
                time.sleep(3)
        raise FetchError("SEC 연결 실패: %s (%s)" % (url, last))

    def tickers(self):
        d = self.json(SEC_TICKERS) or {}
        self.titles = {v["ticker"].upper(): v.get("title", "") for v in d.values()}
        return {v["ticker"].upper(): int(v["cik_str"]) for v in d.values()}

    def facts(self, cik):
        return self.json(SEC_FACTS % cik)

    def subs(self, cik):
        return self.json(SEC_SUBS % cik)


# ───────────────────────── DART 해석

def parse_corp_codes(xml_bytes):
    out = {}
    for el in ET.fromstring(xml_bytes).iter("list"):
        sc = (el.findtext("stock_code") or "").strip()
        cc = (el.findtext("corp_code") or "").strip()
        if re.fullmatch(KR_CODE, sc) and cc:
            out[sc] = cc
    return out


def amt(s):
    """'1,234' → 1234, '-1,234' → -1234, '' / '-' → None"""
    if s is None:
        return None
    s = str(s).strip().replace(",", "")
    if s in ("", "-"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = int(float(s))
    except ValueError:
        return None
    return -v if neg else v


ACCOUNTS = {
    "rev": ("매출액", "수익(매출액)", "영업수익", "매출"),
    "op": ("영업이익",),
    "ni": ("당기순이익", "분기순이익", "반기순이익"),
    "assets": ("자산총계",),
    "liab": ("부채총계",),
    "equity": ("자본총계",),
    "cur_assets": ("유동자산",),
    "cur_liab": ("유동부채",),
}
IS_FIELDS = ("rev", "op", "ni")
BS_FIELDS = ("assets", "liab", "equity", "cur_assets", "cur_liab", "cash")


def extract_main(rows):
    """주요계정 행 → {field: {"amt", "cum"}}. 연결(CFS)이 있으면 연결, 없으면 별도."""
    if not rows:
        return {}
    has_cfs = any(r.get("fs_div") == "CFS" for r in rows)
    use = [r for r in rows if r.get("fs_div") == ("CFS" if has_cfs else "OFS")] or rows
    out = {}
    for f, names in ACCOUNTS.items():
        for r in use:
            nm = re.sub(r"\s", "", r.get("account_nm", ""))
            if any(nm.startswith(n) for n in names):
                a = amt(r.get("thstrm_amount"))
                c = amt(r.get("thstrm_add_amount"))
                out[f] = {"amt": a, "cum": c if (f in IS_FIELDS and c is not None) else a}
                break
    out["_fs"] = "연결" if has_cfs else "별도"
    rc = next((str(r.get("rcept_no") or "") for r in use if re.fullmatch(r"\d{14}", str(r.get("rcept_no") or ""))), "")
    if rc:                                          # 접수번호 앞 8자리 = 공시 접수일 (그날부터 시장이 안 숫자)
        out["_filed"] = "%s-%s-%s" % (rc[:4], rc[4:6], rc[6:8])
    return out


def group_rows(rows, stock_to_id, corp_to_id):
    by = {}
    for r in rows:
        cid = corp_to_id.get(r.get("corp_code", "")) or stock_to_id.get((r.get("stock_code") or "").strip())
        if cid:
            by.setdefault(cid, []).append(r)
    return by


def plabel(y, r):
    return "%dQ%02d" % (REPRT_Q[r], int(y) % 100)


def quarters_from(periods, n=QUARTERS_SHOWN, filed=False):
    """periods: {(연도, 보고서코드): extract_main 결과} → 분기 단독 실적 목록(억 원).
    분기 값은 누적 값의 차이로 만든다: 2Q = 반기누적 − 1Q누적, 4Q = 연간 − 3Q누적.
    filed=True 면 그 분기 보고서의 접수일(f)도 붙인다 (성적표가 '그날 알 수 있었던 숫자'만 쓰게)."""
    order = ["11013", "11012", "11014", "11011"]
    rows = []
    years = sorted({int(y) for y, _ in periods})
    for y in years:
        prev_cum = {f: 0 for f in IS_FIELDS}
        prev_ok = {f: True for f in IS_FIELDS}
        for r in order:
            p = periods.get((str(y), r)) or periods.get((y, r))
            if not p:
                prev_ok = {f: False for f in IS_FIELDS}
                continue
            row = {"p": plabel(y, r), "_y": y, "_q": REPRT_Q[r]}
            if filed and p.get("_filed"):
                row["f"] = p["_filed"]
            for f in IS_FIELDS:
                cum = (p.get(f) or {}).get("cum")
                if cum is not None and prev_ok[f]:
                    row[f] = round((cum - prev_cum[f]) / 1e8, 1)
                if cum is not None:
                    prev_cum[f], prev_ok[f] = cum, True
                else:
                    prev_ok[f] = False
            add_margin(row)
            if "rev" in row or "op" in row:
                rows.append(row)
    rows.sort(key=lambda x: (x["_y"], x["_q"]))
    out = rows[-n:]
    for x in out:
        x.pop("_y"), x.pop("_q")
    return out


def add_margin(row):
    if row.get("rev") and row.get("op") is not None and row["rev"] > 0:
        row["margin"] = round(row["op"] / row["rev"] * 100, 1)


def annual_margins(annual):
    """{연도: extract_main(사업보고서)} → [{"y", "m"}]"""
    rows = []
    for y in sorted(annual, key=int):
        p = annual[y]
        rev, op = (p.get("rev") or {}).get("cum"), (p.get("op") or {}).get("cum")
        if rev and op is not None and rev > 0:
            rows.append({"y": str(y), "m": round(op / rev * 100, 2)})
    return rows


# 전체 재무제표(fnlttSinglAcntAll)에서 뽑을 계정 (2026-11-28 재무 v2).
# 한국 회사는 표준계정 ID 대신 회사 자체 ID('-표준계정코드 미사용-', 'entity…')를 쓰는 일이 많아
# ID 로 못 찾으면 띄어쓰기를 지운 계정명 정규식으로 찾는다.
#   이름: (재무제표 종류, 표준 ID들, 계정명 정규식, 방식)
#   방식 first = 처음 맞는 한 줄, sum = 맞는 줄을 (같은 이름은 한 번만) 더함, abs = 처음 한 줄의 절댓값
IS_SJ = ("IS", "CIS")
ALL_ACCOUNTS = {
    "cash": (("BS",), ("ifrs-full_CashAndCashEquivalents",), r"^현금및현금성자산$", "first"),
    "cfo": (("CF",), ("ifrs-full_CashFlowsFromUsedInOperatingActivities",), r"^영업활동.*현금흐름$", "first"),
    "capex": (("CF",), ("ifrs-full_PurchaseOfPropertyPlantAndEquipment",
                         "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                         "dart_PurchaseOfPropertyPlantAndEquipment"), r"^유형자산의?(취득|구입|증가)", "abs"),
    "capex_int": (("CF",), ("ifrs-full_PurchaseOfIntangibleAssets",
                             "ifrs-full_PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
                             "dart_PurchaseOfIntangibleAssets"), r"^무형자산의?(취득|구입|증가)", "abs"),
    "lease_pay": (("CF",), ("ifrs-full_PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities",
                             "ifrs-full_PaymentsOfFinanceLeaseLiabilitiesClassifiedAsFinancingActivities",
                             "dart_RepaymentsOfLeaseLiabilities"), r"^(금융)?리스(부채|료)의?(상환|지급|감소)", "abs"),
    "int_paid": (("CF",), ("ifrs-full_InterestPaidClassifiedAsOperatingActivities",
                            "ifrs-full_InterestPaidClassifiedAsFinancingActivities"), r"^이자(의)?지급(액)?$", "abs"),
    "dna": (("CF",), ("ifrs-full_AdjustmentsForDepreciationAndAmortisationExpense",
                       "ifrs-full_AdjustmentsForDepreciationExpense", "ifrs-full_AdjustmentsForAmortisationExpense"),
            r"^(유형자산|사용권자산|투자부동산)?감가상각비$|^(무형자산)?상각비$", "sum"),
    "debt": (("BS",), ("ifrs-full_ShortTermBorrowings", "ifrs-full_LongtermBorrowings",
                        "ifrs-full_CurrentPortionOfLongtermBorrowings", "dart_ShortTermBorrowings",
                        "dart_LongTermBorrowingsGross", "dart_BondsIssued", "dart_CurrentPortionOfLongTermBorrowings"),
             r"^(단기|장기|유동성장기|유동|비유동)?차입금$|^유동성장기부채$|^(유동성)?(사채|전환사채|신주인수권부사채|교환사채)$", "sum"),
    "lease_liab": (("BS",), ("ifrs-full_LeaseLiabilities", "ifrs-full_CurrentLeaseLiabilities",
                              "ifrs-full_NoncurrentLeaseLiabilities"), r"^(유동|비유동)?리스부채$", "sum"),
    "contract_liab": (("BS",), ("ifrs-full_ContractLiabilities", "ifrs-full_CurrentContractLiabilities",
                                 "ifrs-full_NoncurrentContractLiabilities"),
                      r"^(유동|비유동)?(계약부채|선수금|초과청구공사)$", "sum"),
    "contract_asset": (("BS",), ("ifrs-full_ContractAssets", "ifrs-full_CurrentContractAssets",
                                  "ifrs-full_NoncurrentContractAssets"), r"^(유동|비유동)?(계약자산|미청구공사)$", "sum"),
    "equity_parent": (("BS",), ("ifrs-full_EquityAttributableToOwnersOfParent",), r"^지배기업.*(소유주|지분)", "first"),
    "ni_parent": (IS_SJ, ("ifrs-full_ProfitLossAttributableToOwnersOfParent",), r"^지배기업.*(소유주|지분)", "first"),
    "tax": (IS_SJ, ("ifrs-full_IncomeTaxExpenseContinuingOperations",), r"^(계속영업)?법인세(비용|수익)(\((수익|이익|비용)\))?$", "first"),
    "pretax": (IS_SJ, ("ifrs-full_ProfitLossBeforeTax",), r"^(계속영업)?법인세(비용)?차감전.*(이익|손익|손실)", "first"),
    "int_exp": (IS_SJ, ("ifrs-full_InterestExpense", "dart_InterestExpenseFinanceExpense"), r"^이자비용$", "first"),
}
# 유형자산 취득을 한 줄로 안 적고 토지·건물·기계장치 … 로 나눠 적는 회사
CAPEX_PARTS = re.compile(r"^(토지|건물|구축물|기계장치|차량운반구|공구와기구|공구기구|공기구비품|비품|집기비품|"
                         r"건설중인자산|시설장치|선박|기타유형자산)의?(취득|구입|증가)$")
FLOW_FIELDS = ("cfo", "capex", "capex_int", "lease_pay", "int_paid", "dna", "ni_parent", "tax", "pretax", "int_exp")
FIN_SECTION = re.compile(r"^재무활동.*현금흐름$")
INV_SECTION = re.compile(r"^투자활동.*현금흐름$")
CF_ABS = ("capex", "capex_int", "lease_pay", "int_paid")


def _nm(r):
    return re.sub(r"\s", "", r.get("account_nm") or "")


def _vals(r, sj):
    """한 줄 → (이번 값, 작년 같은 시점 값). 손익은 누적(add) 칸이 있으면 누적, 현금흐름은 원래 누적, 재무상태는 기말."""
    if sj in IS_SJ:
        cur = amt(r.get("thstrm_add_amount"))
        prev = amt(r.get("frmtrm_add_amount"))
        return (cur if cur is not None else amt(r.get("thstrm_amount")),
                prev if prev is not None else amt(r.get("frmtrm_amount")))
    return amt(r.get("thstrm_amount")), amt(r.get("frmtrm_amount"))



# D&A is a cash-flow reconciliation item. Do not use accumulated depreciation,
# impairments, acquisition amounts or income-statement expenses as substitutes.
_DNA_IDS = {
    "ifrs-full_AdjustmentsForDepreciationAndAmortisationExpense": "total",
    "ifrs-full_AdjustmentsForDepreciationExpense": "dep",
    "ifrs-full_AdjustmentsForAmortisationExpense": "amort",
}
_DNA_TOTAL_NAMES = {
    "감가상각비및무형자산상각비", "감가상각비와무형자산상각비",
    "감가상각비및상각비", "감가상각비와상각비", "감가상각및상각비",
    "감가상각및무형자산상각비", "감가상각비무형자산상각비포함",
    "감가상각비와무형자산의상각비", "감가상각비및무형자산의상각비",
    "유형자산감가상각비및무형자산상각비", "유형및무형자산상각비",
    "유무형자산상각비", "유무형자산감가상각비",
}
_DNA_COMPONENT_NAMES = {
    "감가상각비": "dep", "감가상각비용": "dep",
    "유형자산감가상각비": "ppe", "사용권자산감가상각비": "rou",
    "투자부동산감가상각비": "ip", "무형자산상각비": "amort",
    "무형자산상각비용": "amort", "상각비": "amort",
}


def _dna_kind(row):
    name = unicodedata.normalize("NFKC", row.get("account_nm") or "")
    name = re.sub(r"[\s·ㆍ,()\[\]]", "", name).replace("의", "")
    # The standard aggregate which includes impairment is NOT a D&A total.
    if any(word in name for word in ("손상", "누계", "처분", "취득", "상각후원가", "채권", "할인발행")):
        return None
    aid = row.get("account_id")
    if aid and "Impairment" in aid:
        return None
    by_name = "total" if name in _DNA_TOTAL_NAMES else _DNA_COMPONENT_NAMES.get(name)
    by_id = _DNA_IDS.get(aid)
    if by_id == "total" and by_name not in (None, "total"):
        return None
    if by_id == "amort" and by_name not in (None, "amort"):
        return None
    if by_id == "dep" and by_name not in (None, "dep", "ppe", "rou", "ip"):
        return None
    # A generic depreciation adjustment ID is sometimes used for a named subcomponent.
    return (by_name or by_id, "id" if by_id else "nm") if by_name or by_id else None


def _dna_amount(value):
    """Exact integer KRW; no float coercion, no sign flipping, no unknown-to-zero."""
    if value is None:
        return None
    s = str(value).strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", s):
        return None
    return int(s.replace(",", ""))


def _dna_extract(rows, sections):
    """Return current/prior YTD, extraction method and explicit audit reason.
    A sole depreciation component is not treated as complete D&A.
    """
    groups = {}
    for i, row in enumerate(rows):
        if row.get("sj_div") != "CF" or sections[i] in ("inv", "fin"):
            continue
        hit = _dna_kind(row)
        if hit:
            kind, method = hit
            groups.setdefault(kind, []).append((row, method))

    def single(kind, field):
        candidates = groups.get(kind, [])
        values = {_dna_amount(r.get(field)) for r, _ in candidates}
        # A missing or malformed duplicate is ambiguous rather than evidence of zero.
        if len(values) != 1 or None in values:
            return None
        return next(iter(values))

    def period(field):
        if "total" in groups:
            v = single("total", field)
            if v is None:
                return None, "TOTAL_MISSING_OR_CONFLICT"
            # A disclosed subcomponent cannot exceed the complete aggregate.
            if any((x := single(k, field)) is not None and x > v
                   for k in groups if k != "total"):
                return None, "TOTAL_COMPONENT_CONFLICT"
            return v, "TOTAL"
        if not groups:
            return None, "NO_CF_ACCOUNT_OR_NOTE_REQUIRED"
        if "amort" not in groups or not any(k in groups for k in ("dep", "ppe", "rou", "ip")):
            return None, "PARTIAL_COMPONENTS"
        vals = {k: single(k, field) for k in groups}
        if any(v is None for v in vals.values()):
            return None, "COMPONENT_MISSING_OR_CONFLICT"
        parts = [vals[k] for k in ("ppe", "rou", "ip") if k in vals]
        if "dep" in vals and parts and vals["dep"] != sum(parts):
            # The generic row may already include the detailed rows; no reliable sum.
            return None, "OVERLAPPING_DEPRECIATION"
        dep = vals["dep"] if "dep" in vals else sum(parts)
        return dep + vals["amort"], "COMPONENT_SUM"

    cur, cur_reason = period("thstrm_amount")
    prev, prev_reason = period("frmtrm_amount")
    used = groups.get("total", []) if "total" in groups else [x for v in groups.values() for x in v]
    method = "id" if used and all(m == "id" for _, m in used) else "nm"
    audit = {"current": cur_reason, "prior_ytd": prev_reason, "groups": sorted(groups)}
    return cur, prev, method, audit


def extract_all(rows):
    """전체 재무제표 → {이름: 이번 값(원)} + _prev(작년 같은 시점 누적, 흐름 항목만) + _how(찾은 방법) + int_cls(이자 지급 분류).
    재무제표 종류는 연결(CFS)을 먼저 쓰고, 이 함수에는 한 종류의 행만 넘어온다고 본다."""
    out, prev, how = {}, {}, {}
    if not rows:
        return out
    rows = list(rows)                               # DART 가 주는 순서 = 재무제표에 적힌 순서
    section, sec_of = None, []
    for r in rows:                                  # 현금흐름표의 각 줄이 어느 활동 구간인지 (이자 지급 분류용)
        if r.get("sj_div") == "CF":
            nm = _nm(r)
            if INV_SECTION.match(nm):
                section = "inv"
            elif FIN_SECTION.match(nm):
                section = "fin"
            elif re.match(r"^영업활동.*현금흐름$", nm):
                section = "op"
        sec_of.append(section)
    for name, (sjs, ids, pat, mode) in ALL_ACCOUNTS.items():
        if name == "dna":
            c, p, by, diagnostic = _dna_extract(rows, sec_of)
            out["_dna_audit"] = diagnostic
            if c is not None:
                out[name], how[name] = c, by
                if p is not None:
                    prev[name] = p
            continue
        rx = re.compile(pat)
        if mode == "sum":                           # 더하는 항목은 ID·이름 어느 쪽으로 잡혀도 모은다 (같은 이름은 한 번)
            hit = [i for i, r in enumerate(rows) if r.get("sj_div") in sjs and (r.get("account_id") in ids or rx.search(_nm(r)))]
            by = "id" if hit and all(rows[i].get("account_id") in ids for i in hit) else "nm"
        else:
            hit = [i for i, r in enumerate(rows) if r.get("sj_div") in sjs and r.get("account_id") in ids]
            by = "id"
            if not hit:
                hit = [i for i, r in enumerate(rows) if r.get("sj_div") in sjs and rx.search(_nm(r))]
                by = "nm"
        if sjs == IS_SJ and hit:                    # 손익계산서(IS)를 포괄손익계산서(CIS)보다 먼저
            hit.sort(key=lambda i: (rows[i].get("sj_div") != "IS", i))
        if not hit and name == "capex":
            hit = [i for i, r in enumerate(rows) if r.get("sj_div") == "CF" and CAPEX_PARTS.match(_nm(r))]
            by, mode = "parts", "sum"
        if not hit:
            continue
        if mode == "sum":
            seen, cur, pv, ok_prev = set(), None, None, True
            for i in hit:
                key = _nm(rows[i]) or rows[i].get("account_id")
                if key in seen:
                    continue
                seen.add(key)
                c, p = _vals(rows[i], rows[i].get("sj_div"))
                if c is None:
                    continue
                cur = (cur or 0) + (abs(c) if name == "capex" else c)
                if p is None:
                    ok_prev = False
                else:
                    pv = (pv or 0) + (abs(p) if name == "capex" else p)
            if cur is None:
                continue
            out[name], how[name] = cur, by
            if name in FLOW_FIELDS and ok_prev and pv is not None:
                prev[name] = pv
        else:
            for i in hit:
                c, p = _vals(rows[i], rows[i].get("sj_div"))
                if c is None:
                    continue
                if name in CF_ABS:
                    c, p = abs(c), (abs(p) if p is not None else None)
                out[name], how[name] = c, by
                if name in FLOW_FIELDS and p is not None:
                    prev[name] = p
                if name == "int_paid":
                    out["int_cls"] = ("fin" if rows[i].get("account_id") == ids[1] else "op") if by == "id" \
                        else ("fin" if sec_of[i] == "fin" else "op")
                break
    out["_prev"], out["_how"] = prev, how
    return out


def dividends_from(rows):
    """배당에 관한 사항 → {"years": [Y, Y-1, Y-2], "보통주": [...], "우선주": [...]} (원)"""
    out = {}
    year = None
    for r in rows:
        if year is None and r.get("stlm_dt"):
            year = int(str(r["stlm_dt"])[:4])
        if "주당" in r.get("se", "") and "현금배당금" in r.get("se", ""):
            kind = (r.get("stock_knd") or "보통주").strip() or "보통주"
            out[kind] = [amt(r.get("thstrm")), amt(r.get("frmtrm")), amt(r.get("lwfr"))]
    if not out:
        return None
    out["years"] = [year, year - 1, year - 2] if year else ["당기", "전기", "전전기"]
    return out


STOCK_SEEN = {}     # 알아보지 못한 '구분' 글자 → 횟수 (Actions 기록으로 확인용)


def stock_kind(se):
    """주식의 총수 현황 '구분' 칸 → 보통주·우선주·합계. 회사가 직접 적는 칸이라 '보통주식', '의결권 있는 주식', '합 계' 처럼 제각각이다"""
    nm = re.sub(r"\s", "", se or "")
    if not nm:
        return None
    if "합계" in nm or nm in ("계", "총계"):
        return "합계"
    if "우선" in nm or "종류" in nm or "의결권없는" in nm:
        return "우선주"
    if "보통" in nm or "의결권있는" in nm:
        return "보통주"
    return None


def stock_from(rows):
    out = {}
    for r in rows:
        kind = stock_kind(r.get("se"))
        if kind is None:
            k = re.sub(r"\s", "", r.get("se") or "")[:20]
            STOCK_SEEN[k] = STOCK_SEEN.get(k, 0) + 1
            continue
        if kind in out:                                  # 같은 종류가 두 줄이면 처음 것
            continue
        out[kind] = {"issued": amt(r.get("istc_totqy")), "treasury": amt(r.get("tesstk_co")),
                     "float": amt(r.get("distb_stock_co"))}
    if "보통주" not in out and "우선주" not in out and "합계" in out:
        out["보통주"] = out["합계"]                       # 한 종류만 발행한 회사는 합계 = 보통주
    if out and rows and rows[0].get("stlm_dt"):
        out["_date"] = str(rows[0]["stlm_dt"]).replace("-", "")
    return out or None


# 매일 수십 건씩 나오는 지분 변동 신고 같은 반복 공시는 카드 목록에서 뺀다 (DART 원문에는 그대로 있음)
NOISE_FILING = re.compile(r"특정증권등소유상황보고서|특정증권등거래계획보고서|주식등의대량보유상황보고서|자기주식취득결과보고서$|증권발행실적보고서|투자설명서|일괄신고추가서류")
KEY_FILING = re.compile(r"잠정|실적|공급계약|배당|자기주식|유상증자|무상증자|전환사채|신주인수권|교환사채|합병|분할|최대주주|타법인주식|영업정지|소송|상장폐지|감자|투자판단")


def filings_from(rows, limit=12):
    out = []
    rows = [r for r in rows if not NOISE_FILING.search(r.get("report_nm", ""))]
    for r in rows[:limit]:
        d = str(r.get("rcept_dt", ""))
        title = re.sub(r"\s+", " ", r.get("report_nm", "")).strip()
        out.append({"date": "%s.%s.%s" % (d[:4], d[4:6], d[6:8]) if len(d) == 8 else d, "title": title,
                     "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + r.get("rcept_no", ""),
                     "key": bool(KEY_FILING.search(title))})
    return out


def kr_deadline(latest, today):
    """다음 정기보고서 법정 제출 기한 (12월 결산 기준: 분기·반기 45일, 사업보고서 90일)."""
    y, r = int(latest[0]), latest[1]
    seq = ["11013", "11012", "11014", "11011"]
    i = seq.index(r)
    ny, nr = (y, seq[i + 1]) if i < 3 else (y + 1, seq[0])
    due = {"11013": date(ny, 5, 15), "11012": date(ny, 8, 14), "11014": date(ny, 11, 14), "11011": date(ny + 1, 3, 31)}[nr]
    if due < today:
        return None
    return {"date": due.strftime("%Y.%m.%d"), "text": "%d년 %s 제출 기한" % (ny, REPRT_NAME[nr]),
            "status": "법정 기한 · 12월 결산 기준"}


BS_X_FIELDS = ("debt", "lease_liab", "contract_liab", "contract_asset", "equity_parent")


def ttm_from(cur, annual_prev, is_annual):
    """흐름 항목의 최근 4분기 합(TTM) = 올해 누적 + 작년 연간 − 작년 같은 시점 누적.
    최신 보고서가 사업보고서면 그 연간 값. 셋 중 하나라도 없으면 None (부분 연환산은 하지 않는다)."""
    out = {}
    prev = (cur or {}).get("_prev") or {}
    for f in FLOW_FIELDS:
        c = (cur or {}).get(f)
        if c is None:
            continue
        if is_annual:
            out[f] = c
            continue
        a, p = (annual_prev or {}).get(f), prev.get(f)
        if a is not None and p is not None:
            value = c + a - p
            if f != "dna" or value >= 0:
                out[f] = value
    return out


def shares_struct(st):
    """stock_from 결과 → 계산용 주식 수 {date, common, common_treasury, common_float, pref, pref_treasury, pref_float}"""
    if not st:
        return None
    out = {"date": st.get("_date", "")}
    for k, key in (("보통주", "common"), ("우선주", "pref")):
        v = st.get(k) or {}
        if v.get("issued"):
            out[key] = v["issued"]
            if v.get("treasury") is not None:
                out[key + "_treasury"] = v["treasury"]
            if v.get("float"):
                out[key + "_float"] = v["float"]
    return out if len(out) > 1 else None


def normalize_dart(rec, today):
    ly, lr = rec["latest"]
    latest = rec["periods"][rec["latest"]]
    al = rec.get("all") or {}

    def eok(v):
        return None if v is None else round(v / 1e8, 1)

    fin = {
        "src": "dart", "cur": "KRW", "fs_word": latest.get("_fs", "연결"),
        "period_name": "%s년 %s" % (ly, REPRT_NAME[lr]),
        "quarters": quarters_from(rec["periods"]),
        "qhist": quarters_from(rec["periods"], n=QHIST, filed=True),
        "annual": annual_margins(rec["annual"])[-10:],
        "bs": {f: eok((latest.get(f) or {}).get("amt")) for f in BS_FIELDS if f != "cash"},
        "cf": {"cfo": eok(al.get("cfo")), "capex": eok(abs(al["capex"])) if al.get("capex") is not None else None,
               "label": "%s년 %s (연초부터 누적)" % (ly, REPRT_NAME[lr])},
        "filings": rec.get("filings") or [],
        "calendar": [x for x in [kr_deadline(rec["latest"], today)] if x],
    }
    fin["bs"]["cash"] = eok(al.get("cash"))
    if latest.get("_filed"):
        fin["filed"] = latest["_filed"]
    # 재무 v2 재료 (화면에는 안 나옴): 재무상태 추가 항목, 최근 4분기 흐름 합, 계정을 찾은 방법
    bx = {f: eok(al.get(f)) for f in BS_X_FIELDS if al.get(f) is not None}
    if bx:
        fin["bs_x"] = bx
    tt = ttm_from(al, rec.get("all_annual"), lr == "11011")
    if tt:
        fin["ttm"] = dict({f: eok(v) for f, v in tt.items()}, end=plabel(ly, lr))
        if al.get("int_cls") and "int_paid" in tt:
            fin["ttm"]["int_cls"] = al["int_cls"]
    if al.get("_how"):
        fin["_cov"] = al["_how"]
    annual_al = rec.get("all_annual") or {}
    if lr == "11011":
        dna_ttm_reason = "OK" if "dna" in tt else "CURRENT_MISSING"
    elif "dna" not in al:
        dna_ttm_reason = "CURRENT_MISSING"
    elif "dna" not in (al.get("_prev") or {}):
        dna_ttm_reason = "PRIOR_YTD_MISSING"
    elif "dna" not in annual_al:
        dna_ttm_reason = "PRIOR_ANNUAL_MISSING"
    else:
        dna_ttm_reason = "OK" if "dna" in tt else "NEGATIVE_TTM"
    expected_scope = "CFS" if latest.get("_fs", "연결") == "연결" else "OFS"
    if rec.get("all_fs") and rec["all_fs"] != expected_scope:
        fin.get("ttm", {}).pop("dna", None)
        dna_ttm_reason = "SCOPE_MISMATCH"
    fin["_dna_audit"] = {
        "current_report": al.get("_dna_audit", {"current": "NO_REPORT"}),
        "prior_annual_report": annual_al.get("_dna_audit", {"current": "NO_REPORT"}),
        "ttm": dna_ttm_reason,
    }
    if "xbrl_dna" in rec:
        fin["_dna_audit"]["xbrl"] = rec["xbrl_dna"]
    sh = shares_struct(rec.get("stock"))
    if sh:
        fin["shares"] = sh
    dv = rec.get("div")
    if dv:
        fin["div"] = {"years": dv["years"], "unit": "원",
                      "rows": {k: dv[k] for k in ("보통주", "우선주") if k in dv}}
    st = rec.get("stock")
    if st:
        d8 = st.get("_date", "")
        when = " (%s.%s.%s)" % (d8[:4], d8[4:6], d8[6:8]) if len(d8) == 8 else ""
        rows = []
        issued = [("%s %s" % (k[:2], format(st[k]["issued"], ","))) for k in ("보통주", "우선주") if k in st and st[k].get("issued")]
        if issued:
            rows.append(["발행주식 수" + when, " · ".join(issued)])
        tre = [("%s %s주" % (k[:2], format(st[k]["treasury"], ","))) for k in ("보통주", "우선주") if k in st and st[k].get("treasury")]
        if tre:
            rows.append(["자기주식" + when, " · ".join(tre)])
        fin["stock_rows"] = rows
    return fin


def run_parallel(ids, work, deadline, log, label, workers=4):
    """ids 마다 work(cid) 를 동시에 돌린다. 마감 시각이 지나면 새 회사는 시작하지 않는다."""
    out, done, skipped = {}, [0], [0]
    t0 = time.monotonic()
    lock = threading.Lock()

    def one(cid):
        if deadline and time.monotonic() > deadline:
            with lock:
                skipped[0] += 1
            return
        try:
            r = work(cid)
        except Exception as e:     # 한 회사가 실패해도 나머지는 계속
            log("  %s %s 실패: %s" % (label, cid, e))
            r = None
        with lock:
            if r is not None:
                out[cid] = r
            done[0] += 1
            if done[0] % 25 == 0:
                log("  %s %d/%d곳 (%.0f초)" % (label, done[0], len(ids), time.monotonic() - t0))

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, ids))
    if skipped[0]:
        log("  %s 시간 예산이 다 돼 %d곳은 이번에 건너뜀 (지난번 숫자 유지)" % (label, skipped[0]))
    return out


def pick_hist_years(prev_fins, today, n=HIST_YEARS):
    """지난번 카드들의 qhist 에 1분기가 가장 적게 들어 있는 오래된 해 n개 (같으면 최근 해 먼저).
    2026-11-28 첫 실행에서 오래된 분기를 '전체 예산의 25%' 안에 받게 했더니 최근 분기만으로 예산이 다 차서 한 해도 못 받았다
    → 해를 골라 조금씩 쌓는다. 끝난 해는 숫자가 안 바뀌어 merge_qhist 로 계속 남는다."""
    y = today.year
    years = list(range(y - 4, HIST_FROM - 1, -1))
    have = {yy: 0 for yy in years}
    for fin in prev_fins:
        if not isinstance(fin, dict) or fin.get("src") != "dart":
            continue
        ps = {str(r.get("p")) for r in (fin.get("qhist") or []) if isinstance(r, dict)}
        for yy in years:
            if "1Q%02d" % (yy % 100) in ps:
                have[yy] += 1
    return sorted(years, key=lambda yy: (have[yy], -yy))[:max(0, n)]


def collect_dart(d, m, ids, today, log=print, deadline=None, hist_years=None, have_shares=()):
    """DART 에서 ids 회사들의 자료를 모은다. 실패한 회사는 빠진다."""
    t0 = time.monotonic()
    codes = {cid: stock_code(m, cid) for cid in ids}
    cc = d.corp_codes()
    corp = {cid: cc[c] for cid, c in codes.items() if c in cc}
    stock_to_id = {c: cid for cid, c in codes.items()}
    corp_to_id = {v: k for k, v in corp.items()}
    ids = [cid for cid in ids if cid in corp]
    log("DART 고유번호 찾음: %d / %d (%.0f초)" % (len(ids), len(codes), time.monotonic() - t0))

    periods = {cid: {} for cid in ids}
    y = today.year
    wanted = [(str(yy), r) for yy in (y - 1, y) for r in ("11013", "11012", "11014", "11011")]
    wanted += [(str(yy), "11011") for yy in range(y - 11, y - 1)]
    # 3년 전까지의 분기 보고서 (성적표용 분기 기록 qhist). 맨 뒤에 두어 시간 예산이 모자라면 이것부터 빠진다
    wanted += [(str(yy), r) for yy in (y - 2, y - 3) for r in ("11013", "11012", "11014")]
    # 그보다 오래된 분기 (DART 주요계정은 2015년부터). 끝난 해라 숫자가 안 바뀌므로 지난번 카드 기록과 합쳐 쓰고(merge_qhist),
    # 실행마다 덜 쌓인 해 몇 개(pick_hist_years)만, HIST_MAX_SEC 안에서 받는다
    old = [(str(yy), r) for yy in (hist_years or []) for r in ("11013", "11012", "11014")]
    if old:
        log("  오래된 분기: %s년" % ", ".join(str(x) for x in hist_years))
    old_t0 = None
    batches = [ids[i:i + 100] for i in range(0, len(ids), 100)]
    fails = 0
    for yy, r in wanted + old:
        if deadline and time.monotonic() > deadline:
            log("  주요계정: 시간 예산이 다 돼 멈춤")
            break
        if (yy, r) in old:
            old_t0 = old_t0 or time.monotonic()
            if time.monotonic() - old_t0 > HIST_MAX_SEC:
                log("  주요계정: 오래된 분기는 %s년 %s 에서 멈춤 (다음 실행에 이어 받음)" % (yy, REPRT_NAME[r]))
                break
        if fails >= 5:
            raise FetchError("주요계정 요청이 연달아 실패함")
        for b in batches:
            try:
                res = d.get("fnlttMultiAcnt.json", corp_code=",".join(corp[c] for c in b), bsns_year=yy, reprt_code=r)
                fails = 0
            except FetchError as e:
                fails += 1
                log("  주요계정 %s %s 실패: %s" % (yy, r, e))
                continue
            for cid, rows in group_rows(res.get("list", []), stock_to_id, corp_to_id).items():
                ex = extract_main(rows)
                if ex.get("rev") or ex.get("op") or ex.get("assets"):
                    periods[cid][(yy, r)] = ex
    log("DART 주요계정 %d개 기간 받음 (%.0f초)" % (len(wanted) + len(old), time.monotonic() - t0))

    since = (today - timedelta(days=90)).strftime("%Y%m%d")

    def detail(cid):
        ps = periods[cid]
        if not ps:
            return None
        latest = max(ps, key=lambda k: (int(k[0]), REPRT_Q[k[1]]))
        annual = {k[0]: v for k, v in ps.items() if k[1] == "11011"}
        rec = {"periods": ps, "latest": latest, "annual": annual}
        try:
            fs_div = "CFS"
            fs = d.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=latest[0], reprt_code=latest[1], fs_div="CFS")
            if not fs.get("list"):
                fs_div = "OFS"
                fs = d.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=latest[0], reprt_code=latest[1], fs_div="OFS")
            rec["all"] = extract_all(fs.get("list", []))
            rec["all_fs"] = fs_div
            annual_rows = []
            if latest[1] != "11011" and rec["all"]:
                # 최근 4분기 합(TTM)용 작년 사업보고서. 작년 같은 시점 누적은 이번 보고서의 전기 칸에 이미 있다
                try:
                    fa = d.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=str(int(latest[0]) - 1),
                               reprt_code="11011", fs_div=fs_div)
                    annual_rows = fa.get("list", [])
                    rec["all_annual"] = extract_all(annual_rows)
                except FetchError as e:
                    log("  %s 작년 사업보고서 실패: %s" % (cid, e))
            # Research-only opt-in; no network change to normal card collection.
            if os.environ.get("CARDS_XBRL_DNA") == "1" and "dna" not in ttm_from(
                    rec["all"], rec.get("all_annual"), latest[1] == "11011"):
                from tools.dart_xbrl_notes import recover_ttm
                expected = "CFS" if ps[latest].get("_fs", "연결") == "연결" else "OFS"
                if fs_div == expected:
                    recovery = recover_ttm(d, current_rows=fs.get("list", []), annual_rows=annual_rows,
                        current=rec["all"], annual=rec.get("all_annual") or {},
                        year=latest[0], report=latest[1], scope=fs_div)
                    if recovery["status"] != "OK" and os.environ.get("CARDS_DOCUMENT_DNA") == "1":
                        from tools.dart_document_notes import recover_document
                        fallback = recover_document(d, current_rows=fs.get("list", []), annual_rows=annual_rows,
                            current=rec["all"], annual=rec.get("all_annual") or {},
                            year=latest[0], report=latest[1], scope=fs_div)
                        rec["document_dna"] = fallback
                        if fallback["status"] == "OK":
                            recovery = fallback
                    rec["xbrl_dna"] = recovery
                    if recovery["status"] == "OK":
                        rec["all"]["dna"] = recovery["dna"]
                        rec["all"].setdefault("_how", {})["dna"] = ("document" if recovery.get("reason") == "VERIFIED_DOCUMENT" else "xbrl")
                        if latest[1] != "11011":
                            rec["all"].setdefault("_prev", {})["dna"] = recovery["prior_ytd"]
                            rec.setdefault("all_annual", {})["dna"] = recovery["prior_annual"]
            st = d.get("stockTotqySttus.json", corp_code=corp[cid], bsns_year=latest[0], reprt_code=latest[1])
            rec["stock"] = stock_from(st.get("list", []))
            # 2026-11-28 첫 수집: 최신 분기보고서로는 560곳 중 214곳만 주식 수가 나왔다 → 같은 해 반기, 작년 사업보고서 순으로 더 찾는다
            #   (지난번 카드에 주식 수가 있으면 build() 가 그것을 이어 쓰므로 더 찾지 않는다)
            for yy, rr in ((latest[0], "11012"), (str(int(latest[0]) - 1), "11011")):
                if rec["stock"] or cid in have_shares or (yy, rr) == tuple(latest):
                    continue
                try:
                    st = d.get("stockTotqySttus.json", corp_code=corp[cid], bsns_year=yy, reprt_code=rr)
                    rec["stock"] = stock_from(st.get("list", []))
                except FetchError:
                    pass
            if not rec["stock"] and cid not in have_shares:
                k = "(빈 응답)" if not st.get("list") else "(읽은 줄 없음)"
                STOCK_SEEN[k] = STOCK_SEEN.get(k, 0) + 1
            if annual:
                ay = max(annual, key=int)
                al = d.get("alotMatter.json", corp_code=corp[cid], bsns_year=ay, reprt_code="11011")
                rec["div"] = dividends_from(al.get("list", []))
            ls = d.get("list.json", corp_code=corp[cid], bgn_de=since, end_de=today.strftime("%Y%m%d"), page_count=100)
            rec["filings"] = filings_from(ls.get("list", []))
        except FetchError as e:
            log("  %s 상세 실패: %s" % (cid, e))
        return normalize_dart(rec, today)

    out = run_parallel(ids, detail, deadline, log, "DART")
    log("DART 호출 %d회, 숫자 채운 회사 %d곳 (%.0f초)" % (d.calls, len(out), time.monotonic() - t0))
    log_coverage(out, "DART", log)
    if STOCK_SEEN:
        log("  주식 수 '구분' 못 읽은 글자: %s" % ", ".join("%s %d" % kv for kv in sorted(STOCK_SEEN.items(), key=lambda kv: -kv[1])[:15]))
    return out


def log_coverage(out, label, log):
    """재무 v2 재료가 몇 곳에서 채워졌나 (계정 매핑이 실제 공시에서 먹히는지 Actions 기록으로 확인)"""
    if not out:
        return
    n = len(out)
    c = {}
    for fin in out.values():
        for f, v in (fin.get("ttm") or {}).items():
            if f not in ("end", "int_cls") and v is not None:
                c["ttm." + f] = c.get("ttm." + f, 0) + 1
        for f in (fin.get("bs_x") or {}):
            c["bs." + f] = c.get("bs." + f, 0) + 1
        for f, how in (fin.get("_cov") or {}).items():
            c["by_%s.%s" % (how, f)] = c.get("by_%s.%s" % (how, f), 0) + 1
        if fin.get("_dna_audit"):
            reason = fin["_dna_audit"]["ttm"]
            c["dna_ttm." + reason] = c.get("dna_ttm." + reason, 0) + 1
        if fin.get("shares"):
            c["shares"] = c.get("shares", 0) + 1
        if len(fin.get("qhist") or []) >= 20:
            c["qhist>=20"] = c.get("qhist>=20", 0) + 1
    log("%s 재무 v2 채움 (%d곳 중): %s" % (label, n, ", ".join("%s %d" % (k, v) for k, v in sorted(c.items()))))


# ───────────────────────── SEC 해석

SEC_DUR = {
    "rev": [("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
            ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"),
            ("us-gaap", "SalesRevenueGoodsNet"), ("ifrs-full", "Revenue")],
    "op": [("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")],
    "ni": [("us-gaap", "NetIncomeLoss"), ("us-gaap", "ProfitLoss"), ("ifrs-full", "ProfitLoss")],
    "cfo": [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")],
    "capex": [("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"), ("us-gaap", "PaymentsToAcquireProductiveAssets"),
              ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
              ("ifrs-full", "PurchaseOfPropertyPlantAndEquipment")],
    "dps": [("us-gaap", "CommonStockDividendsPerShareDeclared"), ("us-gaap", "CommonStockDividendsPerShareCashPaid")],
    # 재무 v2 재료 (최근 4분기 합 TTM 으로 저장)
    "capex_int": [("us-gaap", "PaymentsToAcquireIntangibleAssets"),
                  ("ifrs-full", "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities")],
    "lease_pay": [("us-gaap", "FinanceLeasePrincipalPayments"),
                  ("ifrs-full", "PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities")],
    "int_paid": [("us-gaap", "InterestPaidNet"), ("us-gaap", "InterestPaid"),
                 ("ifrs-full", "InterestPaidClassifiedAsOperatingActivities"),
                 ("ifrs-full", "InterestPaidClassifiedAsFinancingActivities")],
    "dna": [("us-gaap", "DepreciationDepletionAndAmortization"), ("us-gaap", "DepreciationAmortizationAndAccretionNet"),
            ("us-gaap", "DepreciationAndAmortization"), ("us-gaap", "Depreciation"),
            ("ifrs-full", "AdjustmentsForDepreciationAndAmortisationExpense")],
    "tax": [("us-gaap", "IncomeTaxExpenseBenefit"), ("ifrs-full", "IncomeTaxExpenseContinuingOperations")],
    "pretax": [("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"),
               ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
               ("ifrs-full", "ProfitLossBeforeTax")],
    "int_exp": [("us-gaap", "InterestExpense"), ("us-gaap", "InterestExpenseNonoperating"),
                ("us-gaap", "InterestExpenseDebt")],
}
SEC_TTM = ("cfo", "capex", "capex_int", "lease_pay", "int_paid", "dna", "ni", "tax", "pretax", "int_exp")
SEC_INST = {
    "assets": [("us-gaap", "Assets"), ("ifrs-full", "Assets")],
    "liab": [("us-gaap", "Liabilities"), ("ifrs-full", "Liabilities")],
    "equity": [("us-gaap", "StockholdersEquity"), ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
               ("ifrs-full", "Equity")],
    "cur_assets": [("us-gaap", "AssetsCurrent"), ("ifrs-full", "CurrentAssets")],
    "cur_liab": [("us-gaap", "LiabilitiesCurrent"), ("ifrs-full", "CurrentLiabilities")],
    "cash": [("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("ifrs-full", "CashAndCashEquivalents")],
    # 재무 v2 재료: 차입금은 조각별로 받아 normalize_sec 에서 더한다
    "debt_lt": [("us-gaap", "LongTermDebt"), ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities")],
    "debt_lt_nc": [("us-gaap", "LongTermDebtNoncurrent"), ("us-gaap", "LongTermDebtAndCapitalLeaseObligations")],
    "debt_lt_c": [("us-gaap", "LongTermDebtCurrent"), ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent")],
    "debt_st": [("us-gaap", "ShortTermBorrowings"), ("us-gaap", "CommercialPaper")],
    "debt_ifrs": [("ifrs-full", "Borrowings")],
    "oplease_liab": [("us-gaap", "OperatingLeaseLiability")],
    "finlease_liab": [("us-gaap", "FinanceLeaseLiability")],
    "lease_ifrs": [("ifrs-full", "LeaseLiabilities")],
    "contract_liab": [("us-gaap", "ContractWithCustomerLiability"), ("us-gaap", "ContractWithCustomerLiabilityCurrent"),
                      ("ifrs-full", "ContractLiabilities")],
    "contract_asset": [("us-gaap", "ContractWithCustomerAssetNet"), ("us-gaap", "ContractWithCustomerAssetNetCurrent"),
                       ("ifrs-full", "ContractAssets")],
    "equity_parent": [("us-gaap", "StockholdersEquity"), ("ifrs-full", "EquityAttributableToOwnersOfParent")],
}


def _d(s):
    return date.fromisoformat(s[:10])


def sec_currency(facts):
    count = {}
    for tags in (SEC_DUR["rev"], SEC_INST["assets"]):
        for tax, tag in tags:
            for u in ((facts.get(tax) or {}).get(tag) or {}).get("units", {}):
                if re.fullmatch(r"[A-Z]{3}", u):
                    count[u] = count.get(u, 0) + len(facts[tax][tag]["units"][u])
    if not count:
        return None
    return "USD" if "USD" in count else max(count, key=count.get)


def extract_sec(facts_json):
    """companyfacts → {"cur", "q": {field: {end: (val, start)}}, "a": {...}, "i": {field: {end: val}}, "shares": (end, n)}"""
    facts = (facts_json or {}).get("facts") or {}
    cur = sec_currency(facts)
    if not cur:
        return None
    q, a, inst, ytd, first = {}, {}, {}, {}, {}

    def put(store, field, key, val, start, prio, filed):
        old = store.setdefault(field, {}).get(key)
        if old is None or prio < old[2] or (prio == old[2] and filed > old[3]):
            store[field][key] = (val, start, prio, filed)

    for field, tags in SEC_DUR.items():
        unit = cur + "/shares" if field == "dps" else cur
        for prio, (tax, tag) in enumerate(tags):
            for e in (((facts.get(tax) or {}).get(tag) or {}).get("units", {}).get(unit) or []):
                if not e.get("start") or e.get("val") is None:
                    continue
                days = (_d(e["end"]) - _d(e["start"])).days
                store = q if 80 <= days <= 100 else (a if 350 <= days <= 380 else None)
                if store is not None:
                    put(store, field, e["end"][:10], e["val"], e["start"][:10], prio, e.get("filed", ""))
                if field in SEC_TTM and 80 <= days <= 380:     # 10-Q 현금흐름은 연초부터 누적(3·6·9개월)이라 기간별로 모아 둔다
                    put(ytd, field, (e["start"][:10], e["end"][:10]), e["val"], e["start"][:10], prio, e.get("filed", ""))
                if field in IS_FIELDS and e.get("filed") and 80 <= days <= 100:   # 그 분기 숫자가 처음 공시된 날
                    k = e["end"][:10]
                    if k not in first or e["filed"] < first[k]:
                        first[k] = e["filed"]
    for field, tags in SEC_INST.items():
        for prio, (tax, tag) in enumerate(tags):
            for e in (((facts.get(tax) or {}).get(tag) or {}).get("units", {}).get(cur) or []):
                if e.get("val") is not None and not e.get("start"):
                    put(inst, field, e["end"][:10], e["val"], None, prio, e.get("filed", ""))

    shares = None
    sh = (((facts.get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}).get("units", {}).get("shares") or [])
    if sh:
        last_end = max(e["end"] for e in sh)
        accn = max((e for e in sh if e["end"] == last_end), key=lambda e: e.get("filed", ""))["accn"]
        shares = (last_end, sum(e["val"] for e in sh if e["end"] == last_end and e["accn"] == accn))

    # 10-K 에만 있는 4분기: 연간 − 같은 해 1~3분기
    for field in ("rev", "op", "ni"):
        qs, ann = q.setdefault(field, {}), a.get(field, {})
        for end, (val, start, _, _) in ann.items():
            e, s = _d(end), _d(start)
            if any(abs((_d(k) - e).days) <= 7 for k in qs):
                continue
            inside = [v[0] for k, v in qs.items() if s + timedelta(days=60) < _d(k) <= e - timedelta(days=60)]
            if len(inside) == 3:
                qs[end] = (val - sum(inside), None, 9, "")
                af = ann[end][3]
                if af and (end not in first or af < first[end]):
                    first[end] = af
    return {"cur": cur, "q": q, "a": a, "i": inst, "shares": shares, "ytd": ytd, "first": first}


def sec_ttm(entries):
    """{(시작, 끝): (값, …)} (한 항목의 연초부터 누적 사실들) → (TTM 값, 끝 날짜).
    TTM = 올해 누적 + 작년 연간 − 작년 같은 기간 누적. 가장 최근 끝 날짜가 연간이면 그 값."""
    if not entries:
        return None, None
    end = max(k[1] for k in entries)
    E = _d(end)
    ann = sorted((k for k in entries if 350 <= (_d(k[1]) - _d(k[0])).days <= 380), key=lambda k: k[1])
    for k in ann:
        if abs((_d(k[1]) - E).days) <= 7:
            return entries[k][0], end
    prior = [k for k in ann if _d(k[1]) < E]
    if not prior:
        return None, None
    A = prior[-1]
    fy_start = _d(A[1]) + timedelta(days=1)
    cur = [k for k in entries if k[1] == end and abs((_d(k[0]) - fy_start).days) <= 10]
    if not cur:
        return None, None
    c = cur[0]
    length = (E - _d(c[0])).days
    py = [k for k in entries if abs((_d(k[1]) - (E - timedelta(days=364))).days) <= 10
          and abs((_d(k[1]) - _d(k[0])).days - length) <= 10]
    if not py:
        return None, None
    return entries[c][0] + entries[A][0] - entries[py[0]][0], end


def cal_label(end):
    """기간 끝 날짜 → 그 기간 대부분이 들어간 달력 분기 이름 ('3Q26'). 끝 날짜에서 45일 앞을 본다."""
    d = _d(end) - timedelta(days=45)
    return "%dQ%02d" % ((d.month - 1) // 3 + 1, d.year % 100)


SEC_FORMS = {"10-K": "10-K 연차보고서", "10-Q": "10-Q 분기보고서", "8-K": "8-K 수시공시", "20-F": "20-F 연차보고서",
             "40-F": "40-F 연차보고서", "6-K": "6-K 수시보고", "DEF 14A": "주주총회 안건", "S-1": "증권신고서",
             "S-3": "증권신고서", "S-4": "합병 증권신고서", "SC 13D": "5% 이상 지분 보고",
             "10-K/A": "10-K 정정", "10-Q/A": "10-Q 정정", "8-K/A": "8-K 정정"}
ITEMS_8K = {"1.01": "중요 계약 체결", "1.02": "중요 계약 종료", "2.01": "자산 인수·처분 완료", "2.02": "실적 발표",
            "2.03": "채무 발생", "2.05": "구조조정 비용", "2.06": "자산 손상", "3.01": "상장 요건 통지",
            "3.02": "증권 발행", "4.01": "감사인 변경", "5.02": "임원·이사 변동", "5.03": "정관 변경",
            "5.07": "주주총회 결과", "7.01": "공정공시", "8.01": "기타 사건"}
KEY_8K = {"1.01", "1.02", "2.01", "2.02", "2.05", "2.06", "3.01", "4.01", "5.02"}


def sec_filings(subs, cik, today, limit=12):
    r = ((subs or {}).get("filings") or {}).get("recent") or {}
    out = []
    since = today - timedelta(days=90)
    for i, form in enumerate(r.get("form", [])):
        if form not in SEC_FORMS:
            continue
        fd = r["filingDate"][i]
        if _d(fd) < since:
            continue
        items = [x.strip() for x in str((r.get("items") or [""] * (i + 1))[i] or "").split(",") if x.strip()]
        names = [ITEMS_8K[x] for x in items if x in ITEMS_8K]
        title = SEC_FORMS[form] + (": " + ", ".join(names) if names else "")
        acc = r["accessionNumber"][i].replace("-", "")
        doc = (r.get("primaryDocument") or [""] * (i + 1))[i]
        out.append({"date": fd.replace("-", "."), "title": title,
                    "url": "https://www.sec.gov/Archives/edgar/data/%d/%s/%s" % (cik, acc, doc),
                    "key": form in ("10-K", "10-Q", "20-F", "40-F") or bool(KEY_8K & set(items))})
        if len(out) >= limit:
            break
    return out


def normalize_sec(ex, subs, cik, today):
    cur = ex["cur"]

    def mil(v):
        return None if v is None else round(v / 1e6, 1)

    ends = sorted(set(ex["q"].get("rev", {})) | set(ex["q"].get("op", {})))
    rows = []
    for end in ends:
        row = {"p": cal_label(end), "_end": end}
        for f in IS_FIELDS:
            v = ex["q"].get(f, {}).get(end)
            if v is not None:
                row[f] = mil(v[0])
        add_margin(row)
        rows.append(row)
    seen, uniq = set(), []
    for r in reversed(rows):            # 같은 달력 분기가 두 번이면 최근 것
        if r["p"] not in seen:
            seen.add(r["p"])
            uniq.append(r)
    allq = sorted(uniq, key=lambda r: r["_end"])
    first = ex.get("first") or {}
    qhist = []
    for r in allq[-QHIST:]:             # 성적표용 긴 기록 + 처음 공시된 날(f)
        h = {k: v for k, v in r.items() if k != "_end"}
        if first.get(r["_end"]):
            h["f"] = first[r["_end"]][:10]
        qhist.append(h)
    rows = [dict(r) for r in allq[-QUARTERS_SHOWN:]]
    for r in rows:
        r.pop("_end")

    annual = []
    for end in sorted(ex["a"].get("rev", {})):
        rev = ex["a"]["rev"][end][0]
        op = ex["a"].get("op", {}).get(end)
        if op is not None and rev and rev > 0:
            annual.append({"y": str((_d(end) - timedelta(days=7)).year), "m": round(op[0] / rev * 100, 2)})
    dedup = {r["y"]: r for r in annual}
    annual = [dedup[k] for k in sorted(dedup)][-10:]

    fin = {"src": "sec", "cur": cur, "fs_word": "연결", "quarters": rows, "qhist": qhist, "annual": annual,
           "filings": sec_filings(subs, cik, today)}
    ia = ex["i"].get("assets", {})
    if ia:
        bend = max(ia)
        bs = {f: mil((ex["i"].get(f, {}).get(bend) or (None,))[0]) for f in BS_FIELDS}
        if bs.get("liab") is None and bs.get("assets") is not None and bs.get("equity") is not None:
            bs["liab"] = round(bs["assets"] - bs["equity"], 1)
        fin["bs"] = bs
        fin["period_name"] = "%s 기준 SEC 공시" % bend.replace("-", ".")
    else:
        fin["bs"] = {}
        fin["period_name"] = "SEC 공시"
    cfo, capex = ex["a"].get("cfo", {}), ex["a"].get("capex", {})
    if cfo:
        cend = max(cfo)
        fin["cf"] = {"cfo": mil(cfo[cend][0]), "capex": mil(abs(capex[cend][0])) if cend in capex else None,
                     "label": "%s년 회계연도" % (_d(cend) - timedelta(days=7)).year}
    dps = ex["a"].get("dps", {})
    if dps:
        ks = sorted(dps)[-3:][::-1]
        fin["div"] = {"years": [(_d(k) - timedelta(days=7)).year for k in ks], "unit": "달러",
                      "rows": {"보통주": [dps[k][0] for k in ks]}}
    if ex.get("shares"):
        end, n = ex["shares"]
        fin["stock_rows"] = [["발행주식 수 (%s)" % end.replace("-", "."), format(int(n), ",") + "주"]]
        fin["shares"] = {"date": end.replace("-", ""), "common": int(n), "outstanding": True}   # SEC 값은 이미 자사주를 뺀 유통 주식 수
    # 재무 v2 재료: 최근 4분기 합(TTM)과 재무상태 추가 항목
    tt, tend = {}, None
    for f in SEC_TTM:
        v, e = sec_ttm((ex.get("ytd") or {}).get(f))
        if v is None:
            continue
        if tend is None or e > tend:
            tend = e
        tt[f] = (v, e)
    if tt:
        tt = {f: v for f, (v, e) in tt.items() if e == tend}          # 모두 같은 끝 날짜의 TTM 만
        fin["ttm"] = dict({("ni_parent" if f == "ni" else f): mil(abs(v) if f in CF_ABS else v) for f, v in tt.items()},
                          end=cal_label(tend))
    if ia:
        def iv(f):
            return (ex["i"].get(f, {}).get(bend) or (None,))[0]
        bx = {}
        lt = iv("debt_lt")
        if lt is None and (iv("debt_lt_nc") is not None or iv("debt_lt_c") is not None):
            lt = (iv("debt_lt_nc") or 0) + (iv("debt_lt_c") or 0)
        debt = None
        if lt is not None or iv("debt_st") is not None:
            debt = (lt or 0) + (iv("debt_st") or 0)
        elif iv("debt_ifrs") is not None:
            debt = iv("debt_ifrs")
        if debt is not None:
            bx["debt"] = mil(debt)
        ll = iv("lease_ifrs")
        if ll is None and (iv("oplease_liab") is not None or iv("finlease_liab") is not None):
            ll = (iv("oplease_liab") or 0) + (iv("finlease_liab") or 0)   # IFRS 16 과 맞추려고 운용리스 부채도 넣는다
        if ll is not None:
            bx["lease_liab"] = mil(ll)
        for f in ("contract_liab", "contract_asset", "equity_parent"):
            if iv(f) is not None:
                bx[f] = mil(iv(f))
        if bx:
            fin["bs_x"] = bx
    return fin


def collect_sec(s, m, ids, today, log=print, deadline=None):
    t0 = time.monotonic()
    try:
        tick = s.tickers()
    except FetchError as e:
        log("SEC 티커 목록 실패: %s" % e)
        return {}
    log("SEC 티커 목록 받음 (%.0f초)" % (time.monotonic() - t0))

    titles = getattr(s, "titles", {}) or {}

    def work(cid):
        t, trusted = sec_symbol(m, cid)
        if not t:
            return None
        key = t if t in tick else t.replace(".", "-")
        cik = tick.get(key)
        if not cik:
            return None
        title = titles.get(key, "")
        if not trusted and not same_company(eng_name(m, cid), title):
            log("  SEC %s: 티커 %s 는 다른 회사(%s) — 건너뜀" % (cid, t, title or "?"))
            return None
        ex = extract_sec(s.facts(cik))
        if not ex:
            return None
        fin = normalize_sec(ex, s.subs(cik), cik, today)
        fin["sec_name"] = title
        return fin

    out = run_parallel(ids, work, deadline, log, "SEC")
    log("SEC 호출 %d회, 숫자 채운 회사 %d곳 (%.0f초)" % (s.calls, len(out), time.monotonic() - t0))
    log_coverage(out, "SEC", log)
    return out


# ───────────────────────── 카드 만들기

def auto_flags(fin, cur):
    """숫자에서 바로 나오는 사실만 문장으로. 좋고 나쁨은 판단하지 않는다."""
    out = []
    src = fin["src"]
    an = fin.get("annual") or []
    if len(an) >= 5:
        lo = min(an, key=lambda r: r["m"])
        hi = max(an, key=lambda r: r["m"])
        out.append({"text": "연간 영업이익률은 %s~%s년 사이 가장 낮은 해 %.1f%%(%s), 가장 높은 해 %.1f%%(%s)였다."
                    % (an[0]["y"], an[-1]["y"], lo["m"], lo["y"], hi["m"], hi["y"]), "ev": "계산", "src": src})
    q = fin.get("quarters") or []
    lossq = [r["p"] for r in q if r.get("op") is not None and r["op"] < 0]
    if lossq:
        out.append({"text": "최근 %d개 분기 중 %d개 분기(%s)에 영업손실을 냈다." % (len(q), len(lossq), ", ".join(lossq)), "ev": "계산", "src": src})
    nloss = [r["p"] for r in q if r.get("ni") is not None and r["ni"] < 0]
    if nloss:
        out.append({"text": "최근 %d개 분기 중 %d개 분기(%s)에 순손실을 냈다." % (len(q), len(nloss), ", ".join(nloss)), "ev": "계산", "src": src})
    if q:
        last = q[-1]
        yago = next((x for x in q if x["p"] == last["p"][:2] + "%02d" % ((int(last["p"][2:]) - 1) % 100)), None)
        ch = pct_change(last.get("rev"), (yago or {}).get("rev"))
        if ch is not None and (ch <= -20 or ch >= 50):
            out.append({"text": "%s 매출이 1년 전 같은 분기보다 %s %s." % (last["p"], fmt_pct(abs(ch), False), "줄었다" if ch < 0 else "늘었다"),
                        "ev": "계산", "src": src})
    bs = fin.get("bs") or {}
    if bs.get("equity") is not None and bs["equity"] <= 0:
        out.append({"text": "자본총계가 0 이하다(%s)." % fmt_money(bs["equity"], cur), "ev": "계산", "src": src})
    elif bs.get("liab") is not None and bs.get("equity"):
        r = bs["liab"] / bs["equity"] * 100
        if r >= 200:
            out.append({"text": "부채비율(부채 ÷ 자본)이 %d%%다." % round(r), "ev": "계산", "src": src})
    if bs.get("cur_assets") is not None and bs.get("cur_liab"):
        r = bs["cur_assets"] / bs["cur_liab"] * 100
        if r < 100:
            out.append({"text": "유동비율이 %d%%로, 1년 안에 갚을 부채가 1년 안에 현금화할 자산보다 많다." % round(r), "ev": "계산", "src": src})
    return out


def auto_callout(q):
    if len(q) < 2:
        return None
    last, prev = q[-1], q[-2]
    oc, nc = pct_change(last.get("op"), prev.get("op")), pct_change(last.get("ni"), prev.get("ni"))
    if oc is None or nc is None:
        return None
    if abs(oc - nc) >= 15 or (oc >= 0) != (nc >= 0):
        return {"title": "영업이익과 순이익이 다르게 움직였다",
                "text": "%s 영업이익은 전분기보다 %s, 순이익은 %s 바뀌었다." % (last["p"], fmt_pct(oc), fmt_pct(nc)),
                "note": "차이는 금융손익·지분법손익·법인세 같은 영업 밖 항목에서 생긴다. 원문 손익계산서에서 확인한다."}
    return None


SRC_INFO = {
    "dart": lambda c, code: {"id": "dart", "title": "DART 정기보고서·공시 (자동 수집)", "publisher": "금융감독원 DART",
                             "url": "https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm=" + urllib.parse.quote(c[0])},
    "sec": lambda c, code: {"id": "sec", "title": "SEC EDGAR 공시·XBRL 재무 (자동 수집)", "publisher": "미국 증권거래위원회",
                            "url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=" + urllib.parse.quote(code or "")},
}


def auto_card(m, cid, fin=None, today=None):
    C = m["C"]
    c = C[cid]
    ds = m["DESC"].get(cid)
    titles = chain_titles(m, cid)
    codes, market = market_info(m, cid)
    card = {
        "v": 2,
        "id": cid,
        "name": c[0],
        "country": c[2],
        "codes": codes,
        "market": market,
        "eyebrow": " · ".join(titles[:3]) + (" 사슬" if titles else ""),
        "summary": (ds[1] if ds and len(ds) > 1 and ds[1] else c[4]),
        "role": c[3],
        "info": ds[0] if ds else "",
        "chain": map_chain(m, cid),
        "sources": [{"id": "map", "title": "공급망 지도 · 관계와 근거 표시", "publisher": "이 사이트", "url": "map.html#co-" + cid}],
    }
    if ds and len(ds) > 2 and ds[2]:
        card["business"] = [x.strip() for x in ds[2].split("|") if x.strip()]
    if not fin:
        return card

    cur, src = fin["cur"], fin["src"]
    card["sources"].insert(0, SRC_INFO[src](c, codes[0]["code"] if codes else ""))
    fs_word, period_name = fin.get("fs_word", "연결"), fin.get("period_name", "")
    q = fin.get("quarters") or []
    if q:
        card["quarters"] = {"cur": cur, "rows": q, "note": "%s 기준.%s" % (fs_word, " 분기 값은 누적 값의 차이로 계산했다." if src == "dart" else " 분기 이름은 기간이 끝난 달력 분기다."), "src": [src]}
        last = q[-1]
        prev = q[-2] if len(q) > 1 else None
        yago = next((x for x in q if x["p"] == last["p"][:2] + "%02d" % ((int(last["p"][2:]) - 1) % 100)), None)
        items = []
        if last.get("rev") is not None:
            subs = []
            if prev and pct_change(last["rev"], prev.get("rev")) is not None:
                subs.append("전분기 " + fmt_pct(pct_change(last["rev"], prev.get("rev"))))
            if yago and pct_change(last["rev"], yago.get("rev")) is not None:
                subs.append("전년 " + fmt_pct(pct_change(last["rev"], yago.get("rev"))))
            items.append({"label": "매출", "value": fmt_money(last["rev"], cur), "sub": " · ".join(subs)})
        if last.get("op") is not None:
            items.append({"label": "영업이익", "value": fmt_money(last["op"], cur),
                          "sub": ("이익률 %.1f%%" % last["margin"]) if last.get("margin") is not None else ""})
        if last.get("ni") is not None:
            items.append({"label": "순이익", "value": fmt_money(last["ni"], cur)})
        bs = fin.get("bs") or {}
        if bs.get("liab") is not None and bs.get("equity"):
            items.append({"label": "부채비율", "value": "%d%%" % round(bs["liab"] / bs["equity"] * 100), "sub": "부채 ÷ 자본"})
        card["highlights"] = {"title": "%s 한눈에" % last["p"], "items": items,
                              "caption": "%s (%s)." % (period_name, fs_word), "src": [src]}
        co = auto_callout(q)
        if co:
            card["callout"] = co

    if len(fin.get("annual") or []) >= 3:
        card["annual_margin"] = {"rows": fin["annual"], "src": [src]}

    bs = fin.get("bs") or {}
    tiles = []
    for f, label in (("assets", "자산총계"), ("equity", "자본총계")):
        if bs.get(f) is not None:
            tiles.append({"label": label, "value": fmt_money(bs[f], cur)})
    if bs.get("liab") is not None and bs.get("equity"):
        tiles.append({"label": "부채비율", "value": "%d%%" % round(bs["liab"] / bs["equity"] * 100), "sub": "부채 ÷ 자본"})
    if bs.get("cur_assets") is not None and bs.get("cur_liab"):
        tiles.append({"label": "유동비율", "value": "%d%%" % round(bs["cur_assets"] / bs["cur_liab"] * 100), "sub": "유동자산 ÷ 유동부채"})
    if bs.get("cash") is not None:
        tiles.append({"label": "현금및현금성자산", "value": fmt_money(bs["cash"], cur)})
    if tiles:
        fn = {"tiles": tiles, "note": "%s (%s)." % (period_name, fs_word), "src": [src]}
        cf = fin.get("cf") or {}
        rows = []
        if cf.get("cfo") is not None:
            rows.append(["영업활동 현금흐름", fmt_money(cf["cfo"], cur)])
        if cf.get("capex") is not None:
            rows.append(["유형자산 취득", fmt_money(cf["capex"], cur)])
        if rows:
            fn["table"] = {"head": ["현금흐름", cf.get("label", "")], "rows": rows}
        card["finance"] = fn

    dv = fin.get("div")
    if dv and dv.get("rows"):
        kinds = list(dv["rows"])
        head = ["연도"] + [k + " 주당 배당" for k in kinds]
        rows = []
        for i, yv in enumerate(dv["years"]):
            r = [str(yv)]
            for k in kinds:
                v = dv["rows"][k][i] if i < len(dv["rows"][k]) else None
                if v is None:
                    r.append("—")
                elif dv["unit"] == "원":
                    r.append("%s원" % format(int(v), ","))
                else:
                    r.append("%.2f%s" % (v, dv["unit"]))
            rows.append(r)
        card["returns"] = {"dividends": {"head": head, "rows": rows}, "src": [src]}

    if fin.get("stock_rows"):
        card["stock"] = {"rows": fin["stock_rows"], "src": [src]}
    items = [f for f in (fin.get("filings") or []) if not NOISE_FILING.search(f.get("title", ""))][:10]
    if items:
        card["filings"] = {"items": items, "note": "최근 90일 공시(임원 지분 신고처럼 매일 반복되는 공시는 뺌). '주요'는 실적·계약·배당·자사주·증자 같은 공시. 눌러서 원문을 본다."}
    flags = auto_flags(fin, cur)
    if flags:
        card["risks"] = flags
        card["risks_title"] = "숫자로 본 점검 항목"
        card["risks_lead"] = "공시 숫자에서 자동으로 계산한 사실이다. 좋고 나쁨을 판단하지 않는다."
    if fin.get("calendar"):
        card["calendar"] = fin["calendar"]
        card["calendar_src"] = [src]
    return card


def merge(auto, manual):
    """사람이 쓴 값이 이긴다. 분기 실적은 분기별로 합친다(같은 분기는 사람 값)."""
    if not manual:
        return auto
    out = dict(auto)
    for k, v in manual.items():
        if k.startswith("_") or k in ("reviewed", "ai_assisted"):
            continue
        if k == "quarters":
            mult = 10000 if v.get("unit") == "조" else 1
            mrows = [to_eok_row(r, mult) for r in v.get("rows", [])]
            base = {r["p"]: r for r in (auto.get("quarters") or {}).get("rows", [])}
            for r in mrows:
                base[r["p"]] = r
            ordered = sorted(base.values(), key=lambda r: (int(r["p"][2:]), int(r["p"][0])))
            srcs = _as_list((auto.get("quarters") or {}).get("src")) + _as_list(v.get("src"))
            nv = {kk: vv for kk, vv in v.items() if kk != "unit"}
            out[k] = dict(nv, cur="KRW", rows=ordered[-QUARTERS_SHOWN:], src=list(dict.fromkeys(srcs)))
        elif k == "risks":
            out[k] = v
            out.pop("risks_title", None)
            out.pop("risks_lead", None)
        elif k == "sources":
            ids = {s["id"] for s in v}
            out[k] = list(v) + [s for s in auto.get("sources", []) if s["id"] not in ids]
        else:
            out[k] = v
    return out


def to_eok_row(r, mult):
    o = dict(r)
    for f in IS_FIELDS:
        if o.get(f) is not None:
            o[f] = round(o[f] * mult, 1)
    return o


def finalize(card, manual, has_numbers, today):
    card["v"] = 2
    card["as_of"] = (manual or {}).get("as_of") or today.isoformat()
    card["generated"] = {
        "auto": bool(has_numbers),
        "manual": bool(manual),
        "reviewed": bool((manual or {}).get("reviewed")),
        "ai_assisted": bool((manual or {}).get("ai_assisted")),
        "built_at": datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00"),
    }
    card["disclaimer"] = DISCLAIMER
    return card


# ───────────────────────── 검사

SKIP_KEYS = {"url", "id", "disclaimer", "src", "ev", "codes", "p", "kind", "generated", "as_of", "short", "country", "cur", "_fin"}


def iter_text(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in SKIP_KEYS:
                continue
            yield from iter_text(v, path + "." + k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from iter_text(v, "%s[%d]" % (path, i))
    elif isinstance(o, str):
        yield path, o


def iter_src(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "_fin":
                continue
            if k in ("src", "calendar_src"):
                yield from _as_list(v)
            else:
                yield from iter_src(v)
    elif isinstance(o, list):
        for v in o:
            yield from iter_src(v)


def check(card, banned, today):
    errors, warnings = [], []
    allow = [re.compile(a) for a in banned.get("allow", [])]
    for path, text in iter_text(card):
        if path.startswith(".filings"):     # 공시 제목은 원문 그대로라 검사하지 않는다
            continue
        t = text
        for a in allow:
            t = a.sub(" ", t)
        for cat, pats in banned.get("error", {}).items():
            for p in pats:
                mm = re.search(p, t)
                if mm:
                    errors.append("%s: '%s' (%s) %s" % (cat, mm.group(0), path, text[:60]))
        for cat, pats in banned.get("warning", {}).items():
            for p in pats:
                mm = re.search(p, t)
                if mm:
                    warnings.append("%s: '%s' (%s)" % (cat, mm.group(0), path))
    ids = {s.get("id") for s in card.get("sources", [])}
    for s in set(iter_src(card)):
        if s not in ids:
            errors.append("출처 없음: '%s'" % s)
    if card.get("disclaimer") != DISCLAIMER:
        errors.append("면책 문구가 다름")
    try:
        age = (today - date.fromisoformat(card.get("as_of", ""))).days
        if age > STALE_DAYS:
            warnings.append("기준일이 %d일 지남" % age)
    except ValueError:
        errors.append("기준일 형식 오류")
    if not card.get("generated", {}).get("reviewed"):
        warnings.append("사람 검수 전")
    return errors, warnings


# ───────────────────────── 실행

def _qkey(p):
    m = re.fullmatch(r"(\d)Q(\d\d)", str(p or ""))
    return (int(m.group(2)), int(m.group(1))) if m else None


def merge_qhist(new_fin, old_fin, n=QHIST):
    """이번에 받은 분기 기록에 지난번 카드에만 있던 (더 오래된) 분기를 붙인다. 같은 분기는 이번 값이 이긴다.
    출처(DART·SEC)가 다르면 합치지 않는다."""
    if not new_fin or not old_fin or new_fin.get("src") != old_fin.get("src"):
        return new_fin
    old = old_fin.get("qhist")
    if not isinstance(old, list) or not old:
        return new_fin
    rows = {r["p"]: r for r in old if isinstance(r, dict) and _qkey(r.get("p"))}
    for r in new_fin.get("qhist") or []:
        if _qkey(r.get("p")):
            rows[r["p"]] = r
    new_fin["qhist"] = sorted(rows.values(), key=lambda r: _qkey(r["p"]))[-n:]
    return new_fin


def _same_except_time(a, b):
    def strip(c):
        c = json.loads(json.dumps(c))
        c.get("generated", {}).pop("built_at", None)
        return c
    return a is not None and strip(a) == strip(b)


def build(only=None, dry_run=False, online=True, today=None, log=print, m=None, dart_client=None, sec_client=None):
    today = today or today_kst()
    m = m or read_map()
    banned = load_json(CONFIG / "banned_terms.json", {})
    key = os.environ.get("DART_API_KEY", "").strip()

    targets = [t for t in companies(m) if not only or t in only]
    fins = {}
    if online:
        # 시간 예산(분): 미국을 먼저 받고(빠름), 남은 시간으로 한국을 받는다. 다 못 받으면 지난번 숫자를 쓴다.
        budget = float(os.environ.get("CARDS_BUDGET_MIN", "28")) * 60
        start = time.monotonic()
        us = [t for t in targets if sec_symbol(m, t)[0]]
        if us:
            s = sec_client or Sec(os.environ.get("SEC_USER_AGENT", "").strip() or None)
            fins.update(collect_sec(s, m, us, today, log, deadline=start + budget * 0.35))
        kr = [t for t in targets if stock_code(m, t)]
        if kr and (key or dart_client):
            try:
                prev_fins = [(load_json(OUT_DIR / (t + ".json")) or {}).get("_fin") for t in kr]
                hy = pick_hist_years(prev_fins, today, int(os.environ.get("CARDS_HIST_YEARS", HIST_YEARS)))
                have_sh = {t for t, f in zip(kr, prev_fins) if isinstance(f, dict) and f.get("shares")}
                fins.update(collect_dart(dart_client or Dart(key), m, kr, today, log, deadline=start + budget,
                                         hist_years=hy, have_shares=have_sh))
            except FetchError as e:
                log("DART 수집 중단: %s" % e)
        elif kr:
            log("DART_API_KEY 없음: 한국 상장사는 숫자 없이 기본 카드만 만든다")

    results, written = {}, 0
    for cid in targets:
        manual = load_json(MANUAL_DIR / (cid + ".json"))
        path = OUT_DIR / (cid + ".json")
        prev = load_json(path)
        fin = fins.get(cid)
        if fin is not None and prev:
            fin = merge_qhist(fin, prev.get("_fin"))
            pf = prev.get("_fin") or {}
            if not fin.get("shares") and pf.get("shares") and pf.get("src") == fin.get("src"):
                fin["shares"] = pf["shares"]              # 이번에 주식 수를 못 받았으면 지난번 값 (기준일 date 가 같이 남는다)
        if fin is None and prev:
            fin = prev.get("_fin")          # 이번에 못 받았으면 지난번 숫자를 그대로 쓴다
            if not prev_fin_ok(m, cid, fin):  # 상장폐지됐거나 다른 미국 회사 숫자였으면 버린다
                fin = None
        card = finalize(merge(auto_card(m, cid, fin, today), manual), manual, fin is not None, today)
        if fin:
            card["_fin"] = fin
        errors, warnings = check(card, banned, today)
        results[cid] = (card, errors, warnings)
        if errors:
            log("✗ %s %s — 저장 안 함" % (cid, card["name"]))
            for e in errors[:8]:
                log("    " + e)
        if dry_run or errors or _same_except_time(prev, card):
            continue
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(card, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        written += 1

    if not dry_run:
        write_index(results)
    ok = sum(1 for v in results.values() if not v[1])
    nums = sum(1 for v in results.values() if v[0].get("generated", {}).get("auto"))
    log("카드 %d개 통과(새로 쓴 파일 %d개), %d개 보류, 공시 숫자 있는 카드 %d개 (오늘 새로 받은 곳 %d)" % (ok, written, len(results) - ok, nums, len(fins)))
    return results


def write_index(results):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    old = (load_json(OUT_DIR / "index.json", {}) or {}).get("cards", {})
    cards = {}
    for p in sorted(OUT_DIR.glob("*.json")):
        if p.name == "index.json":
            continue
        c = load_json(p)
        if not c:
            continue
        w = results.get(c["id"], (None, [], None))[2]
        g = c.get("generated", {})
        cards[c["id"]] = {
            "name": c["name"], "code": (c.get("codes") or [{}])[0].get("code", ""), "market": c.get("market", ""),
            "country": c.get("country", ""), "as_of": c.get("as_of"), "auto": g.get("auto", False),
            "reviewed": g.get("reviewed", False), "manual": g.get("manual", False),
            "warnings": [x for x in (w if w is not None else old.get(c["id"], {}).get("warnings", [])) if x != "사람 검수 전"][:10],
        }
    body = {"cards": cards}
    prev = load_json(OUT_DIR / "index.json")
    if prev and prev.get("cards") == cards:
        return
    body = {"updated": datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00"), "cards": cards}
    (OUT_DIR / "index.json").write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="기업 카드 만들기")
    ap.add_argument("--only", help="쉼표로 구분한 회사 id (예: sec,skh)")
    ap.add_argument("--dry-run", action="store_true", help="저장하지 않고 검사 결과만")
    ap.add_argument("--offline", "--no-dart", action="store_true", help="DART·SEC 를 부르지 않는다")
    a = ap.parse_args()
    log = lambda *x: print(*x, flush=True)   # Actions 기록에 바로바로 보이게
    build(log=log, only=set(a.only.split(",")) if a.only else None, dry_run=a.dry_run, online=not a.offline)


if __name__ == "__main__":
    main()
