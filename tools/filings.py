"""공시를 갈래별로 모아 쌓는다 → data/deals.json (수주·투자), data/holdings.json (지분·자사주·자금)

출처: 기업 카드의 최근 공시 목록(data/cards/*.json → filings)과 보조 공시(data/public_news.json).
같은 접수번호는 한 번만. 120일 지난 것은 지운다.
DART_API_KEY 가 있으면 수주·투자·자사주 공시 원문(OpenDART document.xml)을 한 번씩 받아
계약 금액, 매출액 대비 비율, 상대방, 기간, 취득 예정 금액을 읽어 둔다. 읽은 값은 다시 받지 않는다.
금액을 못 읽으면 빈칸으로 둔다 (추정하지 않는다).

  python tools/filings.py [--max-docs 200]
"""
import datetime as dt
import glob
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP_DAYS = 120
DOC = "https://opendart.fss.or.kr/api/document.xml"

# (갈래, 세부, 무늬) — 위에서부터 먼저 맞는 것
RULES = [
    ("deal", "수주 해지", r"^단일판매ㆍ공급계약해지|^단일판매·공급계약해지"),
    ("deal", "수주", r"^단일판매ㆍ공급계약체결|^단일판매·공급계약체결"),
    ("deal", "시설투자", r"신규시설투자"),
    ("deal", "지분 투자", r"타법인주식및출자증권(취득|양수)"),
    ("hold", "자사주 결과", r"자기주식취득결과|자기주식처분결과|신탁계약.*결과"),
    ("hold", "자사주 소각", r"주식소각|자기주식.*소각|소각결정"),
    ("hold", "자사주 신탁 해지", r"신탁계약해지"),
    ("hold", "자사주 신탁", r"신탁계약체결"),
    ("hold", "자사주 매입", r"자기주식취득결정|자기주식\s*취득\s*결정"),
    ("hold", "자사주 처분", r"자기주식처분"),
    ("hold", "주식 담보", r"주식담보제공"),
    ("hold", "최대주주 지분", r"최대주주등소유주식변동|최대주주변경"),
    ("hold", "5% 대량 보유", r"대량보유상황"),
    ("hold", "임원·주요주주 매매", r"임원ㆍ주요주주|임원·주요주주|특정증권등소유상황"),
    ("hold", "사채 조기 매입", r"만기전(사채)?취득"),
    ("hold", "전환사채", r"전환사채|교환사채|신주인수권부사채"),
    ("hold", "유상증자", r"유상증자결정"),
    ("hold", "무상증자", r"무상증자"),
    ("hold", "배당", r"현금ㆍ현물배당결정|현금·현물배당결정|분기배당|중간배당"),
    ("hold", "내부자 거래(미국)", r"^Form 4|^4 |내부자"),
    ("hold", "지분 보고(미국)", r"13D|13G|SC 13"),
    ("hold", "자사주(미국)", r"자사주|buyback|repurchase"),
]
SKIP = r"결과보고서\(자율|\[첨부정정\]"


def classify(title):
    t = re.sub(r"^\S.*? · ", "", title or "")
    t = re.sub(r"\[[^\]]*\]", "", t).strip()
    if re.search(SKIP, title or ""):
        return None, None, t
    for g, k, pat in RULES:
        if re.search(pat, t):
            return g, k, t
    return None, None, t


def rcp_of(url):
    m = re.search(r"rcpNo=(\d{14})", url or "")
    return m.group(1) if m else ""


def norm_date(s):
    s = (s or "").strip()[:10].replace(".", "-")
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def text_of(xml_bytes):
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            t = xml_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        t = xml_bytes.decode("utf-8", "ignore")
    t = re.sub(r"<[^>]+>", " ", t)
    t = t.replace("&nbsp;", " ").replace("&amp;", "&").replace("&cr;", " ")
    return re.sub(r"\s+", " ", t)


def num(s):
    s = (s or "").replace(",", "").strip()
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s)
    except ValueError:
        return None


DATE_VALUE = r"(\d{4}[-.]\d{2}[-.]\d{2})(?!\d)"


def document_date(text, label):
    found = set()
    for value in re.findall(label + r"\s*[:：]?\s*" + DATE_VALUE, text):
        try:
            found.add(dt.date.fromisoformat(value.replace(".", "-")).isoformat())
        except ValueError:
            continue
    return found.pop() if len(found) == 1 else None


def original_filing_date(text):
    """해지 공시 원문 → 원래 계약 공시일. 실제 원문(2026-12-01, 해지 공시 12건 확인)은 두 가지로 적는다:
      '관련공시 2022-06-27 단일판매ㆍ공급계약체결'  (본문 끝 관련공시 목록)
      '2025년 7월 8일에 최초 공시한 '단일판매 공급계약 체결''
    '2024년 6월 28일 최초 공사도급계약 체결' · '계약 체결일(2024년 10월 14일)' 은 계약일이지 공시일이 아니라 쓰지 않는다.
    서로 다른 날짜가 둘 이상이면 못 정한다(None)."""
    found = set()
    labeled = document_date(text, r"(?:최초\s*공시(?:일자|일)|원공시(?:일자|일))")
    if labeled:
        found.add(labeled)
    for m in re.finditer(r"관련\s*공시", text):
        # 목록 전체: '2024-04-01 단일판매ㆍ공급계약체결 2024-12-20 채무인수결정 …'. 정정 공시([기재정정] …)는 원공시가 아니라 뺀다
        for d, tag in re.findall(r"(\d{4}[-.]\d{2}[-.]\d{2})\s*(\[[^\]]{0,12}\])?\s*단일\s*판매\s*[ㆍ·.]?\s*공급\s*계약\s*체결",
                                 text[m.end():m.end() + 600]):
            if not tag:
                found.add(d.replace(".", "-"))
    for y, m, dd in re.findall(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*(?:에\s*)?최초\s*(?:로\s*)?공시", text):
        found.add("%s-%02d-%02d" % (y, int(m), int(dd)))
    ok = set()
    for d in found:
        try:
            ok.add(dt.date.fromisoformat(d).isoformat())
        except ValueError:
            continue
    return ok.pop() if len(ok) == 1 else None


def parse_doc(text, kind):
    """공시 본문 글 → 읽은 값 dict (못 읽은 항목은 넣지 않는다)"""
    out = {}

    def grab(pat, conv=num):
        m = re.search(pat, text)
        if m:
            v = conv(m.group(1))
            if v not in (None, "", 0):
                return v
        return None
    if kind == "수주":
        amt = grab(r"계약금액\s*(?:총액)?\s*\(원\)\s*([\d,]{5,})") or grab(r"확정\s*계약금액\s*([\d,]{5,})")
        sales = grab(r"최근\s*매출액\s*\(원\)\s*([\d,]{5,})")
        ratio = grab(r"매출액\s*대비\s*\(%\)\s*([\d.,]+)")
        party = grab(r"계약상대(?:방)?\s*(?:명)?\s*([^\d\-][^-]{1,40}?)\s+(?:-\s*)?(?:최근|회사와의|매출액|주요사업|4\.|5\.)", lambda s: s.strip(" :-"))
        what = grab(r"(?:판매ㆍ공급계약\s*내용|체결계약명)\s*([^\d][^|]{2,60}?)\s+(?:2\.|조건부|계약내역|-\s*체결)", lambda s: s.strip(" :-"))
        start = grab(r"시작일\s*(\d{4}-\d{2}-\d{2})", str)
        end = grab(r"종료일\s*(\d{4}-\d{2}-\d{2})", str)
        out.update({k: v for k, v in (("amt", amt), ("sales", sales), ("ratio", ratio), ("party", party), ("what", what),
                                      ("start", start), ("end", end)) if v is not None})
    elif kind == "수주 해지":
        original = original_filing_date(text)
        # 통보일과 계약 종료일은 해지 효력일과 다를 수 있다.
        effective_label = r"(?:해지\s*발효(?:일자|일)|해지\s*효력\s*발생(?:일자|일))"
        cut_on = document_date(text, effective_label)
        if not cut_on and not re.search(r"해지\s*(?:발효|효력|통보)", text):
            cut_on = document_date(text, r"해지\s*(?:일자|일)")
        party = grab(r"계약상대(?:방)?\s*(?:명)?\s*[:：]?\s*([^\d\s-].{0,99}?)\s+(?:-\s*)?"
                     r"(?:회사와의\s*관계|최근\s*매출액|\d+\.\s*계약기간)", lambda s: s.strip(" :-"))
        out.update({k: v for k, v in (("original_date", original), ("cut_on", cut_on), ("party", party)) if v})
    elif kind == "시설투자":
        amt = grab(r"투자금액\s*\(원\)\s*([\d,]{5,})")
        eq = grab(r"자기자본\s*\(원\)\s*([\d,]{5,})")
        ratio = grab(r"자기자본\s*대비\s*\(%\)\s*([\d.,]+)")
        what = grab(r"투자구분\s*([^\d][^|]{1,40}?)\s+(?:2\.|투자내역)", lambda s: s.strip(" :-")) \
            or grab(r"투자대상\s*([^\d][^|]{1,40}?)\s+(?:투자목적|2\.)", lambda s: s.strip(" :-"))
        why = grab(r"투자목적\s*([^|]{2,60}?)\s+(?:4\.|5\.|투자기간)", lambda s: s.strip(" :-"))
        start = grab(r"시작일\s*(\d{4}-\d{2}-\d{2})", str)
        end = grab(r"종료일\s*(\d{4}-\d{2}-\d{2})", str)
        out.update({k: v for k, v in (("amt", amt), ("eq", eq), ("ratio", ratio), ("what", what), ("why", why),
                                      ("start", start), ("end", end)) if v is not None})
    elif kind == "지분 투자":
        amt = grab(r"취득금액\s*\(원\)\s*([\d,]{5,})")
        ratio = grab(r"자기자본\s*대비\s*\(%\)\s*([\d.,]+)")
        party = grab(r"회사명\s*([^\d][^|]{1,40}?)\s+(?:국적|대표자)", lambda s: s.strip(" :-"))
        out.update({k: v for k, v in (("amt", amt), ("ratio", ratio), ("party", party)) if v is not None})
    elif kind in ("자사주 매입", "자사주 신탁", "자사주 처분"):
        amt = grab(r"(?:취득|처분|계약)\s*(?:예정)?\s*금액\s*\(원\)\s*(?:보통주식\s*)?([\d,]{5,})")
        shares = grab(r"(?:취득|처분)\s*예정\s*주식\(주\)\s*(?:보통주식\s*)?([\d,]{2,})")
        why = grab(r"(?:취득|처분|계약)\s*목적\s*([^\d|]{2,40}?)\s+(?:\d\.|취득방법|처분방법|계약기간)", lambda s: s.strip(" :-"))
        out.update({k: v for k, v in (("amt", amt), ("shares", shares), ("why", why)) if v is not None})
    elif kind == "자사주 소각":
        shares = grab(r"소각할\s*주식의\s*종류와\s*수\s*보통주식\s*\(주\)\s*([\d,]{2,})")
        amt = grab(r"소각\s*예정\s*금액\s*\(원\)\s*([\d,]{5,})")
        out.update({k: v for k, v in (("amt", amt), ("shares", shares)) if v is not None})
    return out


TREASURY = ("자사주 매입", "자사주 신탁", "자사주 처분", "자사주 소각")


def clean_x(kind, x):
    """원문에서 읽은 값 다듬기: 엉뚱한 칸을 읽은 값은 버린다 (이미 받은 원문도 다시 받지 않고 고칠 수 있게 따로 둔다)"""
    x = dict(x or {})
    if x.get("amt") and x.get("sales"):              # 매출 대비 비율은 금액÷매출로 다시 계산해 맞춘다
        x["ratio"] = round(x["amt"] / x["sales"] * 100, 2)
    if x.get("ratio") is not None and not (0 < x["ratio"] < 100000):
        del x["ratio"]
    if kind in TREASURY and x.get("amt") and x["amt"] < 10000000:   # 1천만 원 미만은 1주 가격 같은 다른 칸
        del x["amt"]
    for k in ("party", "what", "why"):
        if x.get(k):
            v = re.split(r"\s+\d+\.\s", x[k])[0].strip(" :-")
            h = len(v) // 2                          # "가 가" 처럼 같은 말이 두 번이면 하나로
            if len(v) > 5 and v[:h].strip() == v[h:].strip():
                v = v[:h].strip()
            if v:
                x[k] = v[:60]
            else:
                del x[k]
    return x


def fetch_doc(key, rcp):
    url = DOC + "?" + urllib.parse.urlencode({"crtfc_key": key, "rcept_no": rcp})
    req = urllib.request.Request(url, headers={"User-Agent": "industry-map/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
    if not body.startswith(b"PK"):
        raise RuntimeError(body[:160].decode("utf-8", "ignore"))
    z = zipfile.ZipFile(io.BytesIO(body))
    names = sorted(z.namelist(), key=lambda n: -z.getinfo(n).file_size)
    return text_of(z.read(names[0])) if names else ""


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def gather(root=ROOT):
    """(접수번호 또는 링크, 회사 id, 날짜, 제목, 링크, 출처) 모으기"""
    rows = {}
    for p in glob.glob(str(root / "data/cards/*.json")):
        c = load(p, {}) or {}
        cid = c.get("id") or Path(p).stem
        for it in (c.get("filings") or {}).get("items") or []:
            key = rcp_of(it.get("url")) or it.get("url")
            if key:
                rows.setdefault(key, (key, cid, norm_date(it.get("date")), it.get("title") or "", it.get("url") or "", "card"))
    pub = load(root / "data/public_news.json", {}) or {}
    for v in (pub.get("chains") or {}).values():
        for it in v:
            if it.get("kind") != "공시" or not it.get("companies"):
                continue
            key = rcp_of(it.get("link")) or it.get("link")
            t = it.get("title") or ""
            if key and key not in rows:
                rows[key] = (key, it["companies"][0], norm_date((it.get("published") or "")[:10]), t.split(" · ", 1)[-1],
                             it.get("link") or "", "pub")
    return rows.values()


def build(old_deals, old_hold, raw, today, key=None, max_docs=200, sleep=0.25, fetch=fetch_doc):
    cut = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP_DAYS)).isoformat()
    prev = {r["id"]: r for r in (old_deals.get("rows") or []) + (old_hold.get("rows") or [])}
    deals, hold, fetched, errs = [], [], 0, []
    for k, cid, d, title, url, src in raw:
        if not d or d < cut:
            continue
        g, kind, clean = classify(title)
        if not g:
            continue
        r = prev.get(k) or {"id": k, "co": cid, "date": d, "kind": kind, "title": clean[:80], "url": url}
        r["kind"] = kind
        if "정정" in title:
            r["fix"] = 1
        if re.search(r"자회사|종속회사", clean):
            r["sub"] = 1
        need = kind in ("수주", "수주 해지", "시설투자", "지분 투자", "자사주 매입", "자사주 신탁", "자사주 처분", "자사주 소각")
        missing = "x" not in r or (kind == "수주 해지" and r["x"] is None)
        if need and missing and key and re.fullmatch(r"\d{14}", k) and fetched < max_docs:
            try:
                txt = fetch(key, k)
                r["x"] = parse_doc(txt, kind)
                fetched += 1
                time.sleep(sleep)
            except Exception as e:  # noqa: BLE001
                errs.append("%s %s" % (k, str(e)[:80]))
                if "020" in str(e) or "한도" in str(e):
                    key = None   # 하루 요청 한도 초과: 이번엔 그만
        if "x" in r:
            r["x"] = clean_x(kind, r["x"])
        (deals if g == "deal" else hold).append(r)
    for L in (deals, hold):
        L.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return deals, hold, fetched, errs


def main(argv):
    max_docs = 200
    for i, a in enumerate(argv):
        if a == "--max-docs" and i + 1 < len(argv):
            max_docs = int(argv[i + 1])
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    od = load(ROOT / "data/deals.json", {}) or {}
    oh = load(ROOT / "data/holdings.json", {}) or {}
    key = os.environ.get("DART_API_KEY", "").strip() or None
    deals, hold, fetched, errs = build(od, oh, list(gather()), today, key, max_docs)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save(ROOT / "data/deals.json", {"updated": now, "keep_days": KEEP_DAYS, "rows": deals})
    save(ROOT / "data/holdings.json", {"updated": now, "keep_days": KEEP_DAYS, "rows": hold})
    withamt = sum(1 for r in deals if (r.get("x") or {}).get("amt"))
    print("공시 갈래: 수주·투자 %d건 (금액 읽음 %d) · 지분·자사주·자금 %d건 · 원문 %d건 받음%s"
          % (len(deals), withamt, len(hold), fetched, "" if key else " (DART 키 없음: 원문은 건너뜀)"))
    for e in errs[:5]:
        print("  원문 실패", e)
    for r in [r for r in deals if r.get("x")][:4]:
        print("  예:", r["co"], r["date"], r["kind"], json.dumps(r["x"], ensure_ascii=False)[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
