"""기업 카드 빌더.

하루 한 번 실행되어 상장 기업마다 '기업 카드' 데이터를 만든다.
  1. 지도(map.html)에서 회사 이름·설명·공급망 관계를 읽는다.
  2. DART 오픈API에서 분기 실적, 10년 영업이익률, 재무, 배당, 주식 수, 최근 공시를 받는다.
     (환경변수 DART_API_KEY 가 없으면 이 단계는 건너뛴다.)
  3. config/cards/<id>.json 에 사람이 쓴 내용이 있으면 그 값을 우선한다.
  4. 금지어(투자 권유·가치 판단)와 출처 표시를 검사하고 통과한 카드만
     data/cards/<id>.json 으로 저장한다. 목록은 data/cards/index.json.
파이썬 표준 라이브러리만 쓴다.

실행:  python build_cards.py              (DART_API_KEY 가 있으면 전체, 없으면 수동 카드만)
       python build_cards.py --only sec   (한 회사만)
       python build_cards.py --dry-run    (저장하지 않고 검사 결과만 출력)
"""

import argparse
import io
import json
import os
import re
import statistics
import sys
import time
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
UA = "Mozilla/5.0 (compatible; supply-news-cards/1.0)"

DISCLAIMER = ("이 카드는 공시와 공개 자료를 정리한 것이며 투자 권유가 아닙니다. "
              "가치평가·목표가·매수·매도 의견을 담지 않습니다.")
REPRT_Q = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}
REPRT_NAME = {"11013": "1분기보고서", "11012": "반기보고서", "11014": "3분기보고서", "11011": "사업보고서"}
STALE_DAYS = 120
QUARTERS_SHOWN = 5


# ───────────────────────── 공통

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def today_kst():
    return datetime.now(KST).date()


def fmt_eok(v):
    """억 원 단위 숫자를 화면 글자로. 1조 이상은 '12.3조', 그 아래는 '1,234억'."""
    if v is None:
        return "—"
    sign = "−" if v < 0 else ""
    a = abs(v)
    if a >= 10000:
        return "%s%.1f조" % (sign, a / 10000)
    return "%s%s억" % (sign, format(int(round(a)), ","))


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


# ───────────────────────── 지도 읽기

def _grab(src, name):
    m = re.search(r"(?:const|let|var)\s+" + name + r"\s*=\s*", src)
    if not m:
        return None
    obj, _ = json.JSONDecoder().raw_decode(src[m.end():])
    return obj


def read_map(path=ROOT / "map.html"):
    src = path.read_text(encoding="utf-8")
    m = {k: _grab(src, k) for k in ("C", "E", "ETAG", "PEERS", "CHAINS", "KOSDAQ", "DESC")}
    for k, empty in (("E", []), ("ETAG", {}), ("PEERS", []), ("CHAINS", []), ("KOSDAQ", []), ("DESC", {})):
        if m[k] is None:
            m[k] = empty
    return m


def stock_code(m, cid):
    code = str(m["C"][cid][1]).split("·")[0].strip()
    return code if re.fullmatch(r"\d{6}", code) else None


def listed_kr(m):
    return [k for k, v in m["C"].items() if v[2] == "KR" and stock_code(m, k)]


def rel_type(label):
    """map.html 의 relType 과 같은 규칙."""
    if re.search(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|비용|결정", label):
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

    def row(other, e, item=None):
        return {"name": C[other][0], "id": other, "item": item if item is not None else e[2],
                "note": e[3] if len(e) > 3 else "", "ev": ev(e)}

    cust, sup, other = [], [], []
    for e in m["E"]:
        if cid not in (e[0], e[1]) or e[0] not in C or e[1] not in C:
            continue
        t = rel_type(e[2])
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


# ───────────────────────── DART

class DartError(Exception):
    pass


class Dart:
    """DART 오픈API. 분당 1,000회를 넘지 않게 호출 사이를 띄운다."""

    def __init__(self, key, pause=0.12, opener=None):
        self.key = key
        self.pause = pause
        self.open = opener or (lambda url: urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": UA}), timeout=40).read())
        self.calls = 0

    def raw(self, endpoint, **params):
        params["crtfc_key"] = self.key
        url = DART_BASE + endpoint + "?" + urllib.parse.urlencode(params)
        last = None
        for attempt in range(3):
            try:
                self.calls += 1
                body = self.open(url)
                time.sleep(self.pause)
                return body
            except Exception as e:  # 네트워크 오류는 잠깐 쉬고 다시
                last = e
                time.sleep(2 + attempt * 3)
        raise DartError("%s 연결 실패: %s" % (endpoint, last))

    def get(self, endpoint, **params):
        for attempt in range(3):
            d = json.loads(self.raw(endpoint, **params).decode("utf-8"))
            st = d.get("status")
            if st == "000":
                return d
            if st == "013":            # 조회된 데이터 없음
                return {"status": "013", "list": []}
            if st in ("020", "800"):   # 요청 제한·점검: 쉬었다가 다시
                time.sleep(20 * (attempt + 1))
                continue
            raise DartError("%s %s %s" % (endpoint, st, d.get("message", "")))
        raise DartError("%s 요청 제한이 풀리지 않음" % endpoint)

    def corp_codes(self):
        """{종목코드: 고유번호}"""
        body = self.raw("corpCode.xml")
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            xml = z.read(z.namelist()[0])
        return parse_corp_codes(xml)


def parse_corp_codes(xml_bytes):
    out = {}
    for el in ET.fromstring(xml_bytes).iter("list"):
        sc = (el.findtext("stock_code") or "").strip()
        cc = (el.findtext("corp_code") or "").strip()
        if re.fullmatch(r"\d{6}", sc) and cc:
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
    out["_rcept"] = use[0].get("rcept_no", "") if use else ""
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


def quarters_from(periods, n=QUARTERS_SHOWN):
    """periods: {(연도, 보고서코드): extract_main 결과} → 분기 단독 실적 목록(억 원).
    분기 값은 누적 값의 차이로 만든다: 2Q = 반기누적 − 1Q누적, 4Q = 연간 − 3Q누적."""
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
            for f in IS_FIELDS:
                cum = (p.get(f) or {}).get("cum")
                if cum is not None and prev_ok[f]:
                    row[f] = round((cum - prev_cum[f]) / 1e8, 1)
                if cum is not None:
                    prev_cum[f], prev_ok[f] = cum, True
                else:
                    prev_ok[f] = False
            if row.get("rev") and row.get("op") is not None and row["rev"] > 0:
                row["margin"] = round(row["op"] / row["rev"] * 100, 1)
            if "rev" in row or "op" in row:
                rows.append(row)
    rows.sort(key=lambda x: (x["_y"], x["_q"]))
    out = rows[-n:]
    for x in out:
        x.pop("_y"), x.pop("_q")
    return out


def annual_margins(annual):
    """{연도: extract_main(사업보고서)} → [{"y", "m"}]"""
    rows = []
    for y in sorted(annual, key=int):
        p = annual[y]
        rev, op = (p.get("rev") or {}).get("cum"), (p.get("op") or {}).get("cum")
        if rev and op is not None and rev > 0:
            rows.append({"y": str(y), "m": round(op / rev * 100, 2)})
    return rows


def extract_all(rows):
    """전체 재무제표 → 현금, 영업활동 현금흐름(누적), 유형자산 취득(누적). 원 단위."""
    want = {
        "cash": ("BS", "ifrs-full_CashAndCashEquivalents"),
        "cfo": ("CF", "ifrs-full_CashFlowsFromUsedInOperatingActivities"),
        "capex": ("CF", "ifrs-full_PurchaseOfPropertyPlantAndEquipment"),
    }
    out = {}
    for k, (sj, aid) in want.items():
        for r in rows:
            if r.get("sj_div") == sj and r.get("account_id") == aid:
                v = amt(r.get("thstrm_amount"))
                if v is not None:
                    out[k] = v
                    break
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


def stock_from(rows):
    out = {}
    for r in rows:
        se = (r.get("se") or "").strip()
        if se in ("보통주", "우선주", "합계"):
            out[se] = {"issued": amt(r.get("istc_totqy")), "treasury": amt(r.get("tesstk_co")),
                       "float": amt(r.get("distb_stock_co"))}
    if out and rows and rows[0].get("stlm_dt"):
        out["_date"] = str(rows[0]["stlm_dt"])
    return out or None


def filings_from(rows, limit=12):
    out = []
    for r in rows[:limit]:
        d = str(r.get("rcept_dt", ""))
        out.append({"date": "%s.%s.%s" % (d[:4], d[4:6], d[6:8]) if len(d) == 8 else d,
                    "title": re.sub(r"\s+", " ", r.get("report_nm", "")).strip(),
                    "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + r.get("rcept_no", "")})
    return out


def collect_dart(d, m, ids, today, log=print):
    """DART 에서 ids 회사들의 자료를 모은다. 실패한 회사는 빠진다."""
    codes = {cid: stock_code(m, cid) for cid in ids}
    cc = d.corp_codes()
    corp = {cid: cc[c] for cid, c in codes.items() if c in cc}
    stock_to_id = {c: cid for cid, c in codes.items()}
    corp_to_id = {v: k for k, v in corp.items()}
    ids = [cid for cid in ids if cid in corp]
    log("DART 고유번호 찾음: %d / %d" % (len(ids), len(codes)))

    periods = {cid: {} for cid in ids}
    y = today.year
    wanted = [(str(yy), r) for yy in (y - 1, y) for r in ("11013", "11012", "11014", "11011")]
    wanted += [(str(yy), "11011") for yy in range(y - 11, y - 1)]
    batches = [ids[i:i + 100] for i in range(0, len(ids), 100)]
    for yy, r in wanted:
        for b in batches:
            try:
                res = d.get("fnlttMultiAcnt.json", corp_code=",".join(corp[c] for c in b), bsns_year=yy, reprt_code=r)
            except DartError as e:
                log("  주요계정 %s %s 실패: %s" % (yy, r, e))
                continue
            for cid, rows in group_rows(res.get("list", []), stock_to_id, corp_to_id).items():
                ex = extract_main(rows)
                if ex.get("rev") or ex.get("op") or ex.get("assets"):
                    periods[cid][(yy, r)] = ex

    since = (today - timedelta(days=90)).strftime("%Y%m%d")
    out = {}
    for cid in ids:
        ps = periods[cid]
        if not ps:
            continue
        latest = max(ps, key=lambda k: (int(k[0]), REPRT_Q[k[1]]))
        annual = {k[0]: v for k, v in ps.items() if k[1] == "11011"}
        rec = {"periods": ps, "latest": latest, "annual": annual, "corp_code": corp[cid]}
        try:
            fs = d.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=latest[0], reprt_code=latest[1], fs_div="CFS")
            if not fs.get("list"):
                fs = d.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=latest[0], reprt_code=latest[1], fs_div="OFS")
            rec["all"] = extract_all(fs.get("list", []))
            st = d.get("stockTotqySttus.json", corp_code=corp[cid], bsns_year=latest[0], reprt_code=latest[1])
            rec["stock"] = stock_from(st.get("list", []))
            if annual:
                ay = max(annual, key=int)
                al = d.get("alotMatter.json", corp_code=corp[cid], bsns_year=ay, reprt_code="11011")
                rec["div"] = dividends_from(al.get("list", []))
            ls = d.get("list.json", corp_code=corp[cid], bgn_de=since, end_de=today.strftime("%Y%m%d"), page_count=100)
            rec["filings"] = filings_from(ls.get("list", []))
        except DartError as e:
            log("  %s 상세 실패: %s" % (cid, e))
        out[cid] = rec
    log("DART 호출 %d회" % d.calls)
    return out


# ───────────────────────── 카드 만들기

def auto_card(m, cid, dart=None, today=None):
    C = m["C"]
    c = C[cid]
    ds = m["DESC"].get(cid)
    titles = chain_titles(m, cid)
    code = stock_code(m, cid)
    card = {
        "v": 2,
        "id": cid,
        "name": c[0],
        "codes": [{"code": code, "label": "보통주"}] if code else [],
        "market": "코스닥" if cid in m["KOSDAQ"] else ("코스피" if code else ""),
        "eyebrow": " · ".join(titles[:3]) + (" 사슬" if titles else ""),
        "summary": (ds[1] if ds and len(ds) > 1 and ds[1] else c[4]),
        "role": c[3],
        "info": ds[0] if ds else "",
        "chain": map_chain(m, cid),
        "sources": [{"id": "map", "title": "공급망 지도 · 관계와 근거 표시", "publisher": "이 사이트",
                     "url": "map.html#co-" + cid}],
    }
    if not dart:
        return card

    src = {"id": "dart", "title": "DART 정기보고서·공시 (자동 수집)", "publisher": "금융감독원 DART",
           "url": "https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm=" + urllib.parse.quote(c[0])}
    card["sources"].insert(0, src)
    ly, lr = dart["latest"]
    latest = dart["periods"][dart["latest"]]
    fs_word = latest.get("_fs", "연결")
    period_name = "%s년 %s" % (ly, REPRT_NAME[lr])

    q = quarters_from(dart["periods"])
    if q:
        card["quarters"] = {"unit": "억", "rows": q, "note": "%s 기준. 분기 값은 누적 값의 차이로 계산했다." % fs_word, "src": ["dart"]}
        last = q[-1]
        prev = q[-2] if len(q) > 1 else None
        yago = next((x for x in q if x["p"] == last["p"][:2] + "%02d" % ((int(last["p"][2:]) - 1) % 100)), None)
        items = []
        if last.get("rev") is not None:
            subs = [s for s in (
                ("전분기 " + fmt_pct(pct_change(last["rev"], prev.get("rev")))) if prev and pct_change(last["rev"], prev.get("rev")) is not None else None,
                ("전년 " + fmt_pct(pct_change(last["rev"], yago.get("rev")))) if yago and pct_change(last["rev"], yago.get("rev")) is not None else None) if s]
            items.append({"label": "매출", "value": fmt_eok(last["rev"]), "sub": " · ".join(subs)})
        if last.get("op") is not None:
            items.append({"label": "영업이익", "value": fmt_eok(last["op"]),
                          "sub": ("이익률 %.1f%%" % last["margin"]) if last.get("margin") is not None else ""})
        if last.get("ni") is not None:
            items.append({"label": "순이익", "value": fmt_eok(last["ni"])})
        liab, eq = (latest.get("liab") or {}).get("amt"), (latest.get("equity") or {}).get("amt")
        if liab is not None and eq:
            items.append({"label": "부채비율", "value": "%d%%" % round(liab / eq * 100), "sub": "부채 ÷ 자본"})
        card["highlights"] = {"title": "%s 한눈에" % last["p"], "items": items,
                              "caption": "%s 기준 (%s)." % (period_name, fs_word), "src": ["dart"]}

    am = annual_margins(dart["annual"])
    if len(am) >= 3:
        card["annual_margin"] = {"rows": am[-10:], "src": ["dart"]}

    tiles = []
    for f, label in (("assets", "자산총계"), ("equity", "자본총계")):
        v = (latest.get(f) or {}).get("amt")
        if v is not None:
            tiles.append({"label": label, "value": fmt_eok(v / 1e8)})
    liab, eq = (latest.get("liab") or {}).get("amt"), (latest.get("equity") or {}).get("amt")
    if liab is not None and eq:
        tiles.append({"label": "부채비율", "value": "%d%%" % round(liab / eq * 100), "sub": "부채 ÷ 자본"})
    ca, cl = (latest.get("cur_assets") or {}).get("amt"), (latest.get("cur_liab") or {}).get("amt")
    if ca is not None and cl:
        tiles.append({"label": "유동비율", "value": "%d%%" % round(ca / cl * 100), "sub": "유동자산 ÷ 유동부채"})
    al = dart.get("all") or {}
    if al.get("cash") is not None:
        tiles.append({"label": "현금및현금성자산", "value": fmt_eok(al["cash"] / 1e8)})
    fin = {"tiles": tiles, "note": "%s 기준 (%s)." % (period_name, fs_word), "src": ["dart"]}
    if al.get("cfo") is not None or al.get("capex") is not None:
        rows = []
        if al.get("cfo") is not None:
            rows.append(["영업활동 현금흐름", fmt_eok(al["cfo"] / 1e8)])
        if al.get("capex") is not None:
            rows.append(["유형자산 취득", fmt_eok(abs(al["capex"]) / 1e8)])
        fin["table"] = {"head": ["현금흐름 (연초부터 누적)", period_name], "rows": rows}
    if tiles:
        card["finance"] = fin

    dv = dart.get("div")
    if dv:
        head = ["연도"] + [k + " 주당 배당" for k in ("보통주", "우선주") if k in dv]
        rows = []
        for i, yv in enumerate(dv["years"]):
            r = [str(yv)]
            for k in ("보통주", "우선주"):
                if k in dv:
                    v = dv[k][i]
                    r.append(("%s원" % format(v, ",")) if v is not None else "—")
            rows.append(r)
        card["returns"] = {"dividends": {"head": head, "rows": rows}, "src": ["dart"]}

    st = dart.get("stock")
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
        if rows:
            card["stock"] = {"rows": rows, "src": ["dart"]}

    if dart.get("filings"):
        card["filings"] = {"items": dart["filings"], "note": "최근 90일 DART 공시 제목. 눌러서 원문을 본다."}
    return card


def merge(auto, manual):
    """사람이 쓴 값이 이긴다. 분기 실적은 분기별로 합친다(같은 분기는 사람 값)."""
    if not manual:
        return auto
    out = dict(auto)
    for k, v in manual.items():
        if k.startswith("_") or k in ("reviewed", "ai_assisted"):
            continue
        if k == "quarters" and auto.get("quarters"):
            mult = 10000 if v.get("unit") == "조" else 1
            rows = {r["p"]: r for r in auto["quarters"]["rows"]}
            for r in v.get("rows", []):
                rows[r["p"]] = to_eok_row(r, mult)
            ordered = sorted(rows.values(), key=lambda r: (int(r["p"][2:]), int(r["p"][0])))
            out[k] = dict(v, unit="억", rows=ordered[-QUARTERS_SHOWN:],
                          src=list(dict.fromkeys(_as_list(auto["quarters"].get("src")) + _as_list(v.get("src")))))
        elif k == "quarters":
            mult = 10000 if v.get("unit") == "조" else 1
            out[k] = dict(v, unit="억", rows=[to_eok_row(r, mult) for r in v.get("rows", [])])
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


def _as_list(v):
    if v is None:
        return []
    return list(v) if isinstance(v, list) else [v]


def finalize(card, manual, has_dart, today):
    card["v"] = 2
    card["as_of"] = (manual or {}).get("as_of") or today.isoformat()
    card["generated"] = {
        "auto": bool(has_dart),
        "manual": bool(manual),
        "reviewed": bool((manual or {}).get("reviewed")),
        "ai_assisted": bool((manual or {}).get("ai_assisted")),
        "built_at": datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00"),
    }
    card["disclaimer"] = DISCLAIMER
    return card


# ───────────────────────── 검사

SKIP_KEYS = {"url", "id", "disclaimer", "src", "ev", "codes", "p", "kind", "generated", "as_of", "short"}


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

def build(only=None, dry_run=False, use_dart=True, today=None, log=print, m=None, dart_client=None):
    today = today or today_kst()
    m = m or read_map()
    banned = load_json(CONFIG / "banned_terms.json", {})
    manual_ids = sorted(p.stem for p in MANUAL_DIR.glob("*.json")) if MANUAL_DIR.exists() else []
    key = os.environ.get("DART_API_KEY", "").strip()

    dart = {}
    if use_dart and (key or dart_client):
        ids = listed_kr(m)
        if only:
            ids = [i for i in ids if i in only]
        try:
            dart = collect_dart(dart_client or Dart(key), m, ids, today, log)
        except DartError as e:
            log("DART 수집 중단: %s (수동 카드만 만든다)" % e)
            dart = {}
    elif use_dart:
        log("DART_API_KEY 없음: 수동 카드만 만든다")

    targets = sorted(set(manual_ids) | set(dart))
    if only:
        targets = [t for t in targets if t in only]
    targets = [t for t in targets if t in m["C"]]

    results = {}
    for cid in targets:
        manual = load_json(MANUAL_DIR / (cid + ".json"))
        card = finalize(merge(auto_card(m, cid, dart.get(cid), today), manual), manual, cid in dart, today)
        errors, warnings = check(card, banned, today)
        results[cid] = (card, errors, warnings)
        if errors:
            log("✗ %s %s — 저장 안 함" % (cid, card["name"]))
            for e in errors[:8]:
                log("    " + e)
        if dry_run or errors:
            continue
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / (cid + ".json")).write_text(json.dumps(card, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if not dry_run:
        write_index(results, today)
    ok = sum(1 for v in results.values() if not v[1])
    log("카드 %d개 저장, %d개 보류" % (ok, len(results) - ok))
    return results


def write_index(results, today):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    idx = load_json(OUT_DIR / "index.json", {}) or {}
    cards = idx.get("cards", {})
    for p in OUT_DIR.glob("*.json"):
        if p.name == "index.json":
            continue
        c = load_json(p)
        if not c:
            continue
        w = results.get(c["id"], (None, [], None))[2]
        cards[c["id"]] = {
            "name": c["name"], "code": (c.get("codes") or [{}])[0].get("code", ""), "as_of": c.get("as_of"),
            "reviewed": c.get("generated", {}).get("reviewed", False), "manual": c.get("generated", {}).get("manual", False),
            "warnings": [x for x in (w if w is not None else cards.get(c["id"], {}).get("warnings", [])) if x != "사람 검수 전"][:10],
        }
    (OUT_DIR / "index.json").write_text(json.dumps(
        {"updated": datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00"), "cards": dict(sorted(cards.items()))},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="기업 카드 만들기")
    ap.add_argument("--only", help="쉼표로 구분한 회사 id (예: sec,skh)")
    ap.add_argument("--dry-run", action="store_true", help="저장하지 않고 검사 결과만")
    ap.add_argument("--no-dart", action="store_true", help="DART 를 부르지 않는다")
    a = ap.parse_args()
    res = build(only=set(a.only.split(",")) if a.only else None, dry_run=a.dry_run, use_dart=not a.no_dart)
    sys.exit(0 if res is not None else 1)


if __name__ == "__main__":
    main()
