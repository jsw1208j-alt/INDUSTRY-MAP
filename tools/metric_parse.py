"""핵심 숫자(data/metrics.json)의 값 글자를 칸으로 나눈다 — 숫자·단위·기간·범위·비교를 따로 저장

'501억4000만달러' 같은 글자 하나로는 크기 비교·기준값 알림이 안 된다. 타일마다 x 를 붙인다 (보이는 글자 v 는 그대로).
  x = {"kind": amount(금액) | pct(%·%p) | count(척·대·명·곳·GWh·MW 등) | level(지수·선) | range(~) | pair(A vs B)
                | date | text(나눌 수 없음 — 억지로 나누지 않는다),
       "n": 숫자(조·억·만은 곱해서 원·달러 그대로), "u": 단위, "lo"/"hi": 범위, "n2"·"u2": 비교의 두 번째,
       "per": 기간(제목의 괄호: '(10월)', '(2027)'), "approx": '약', "plus": '이상·돌파', "rate": '연 3.00%' 의 '연'}
  알림은 kind 가 amount·pct·count·level 인 타일만 걸 수 있다 (v2.html 지표 보드).

  python tools/metric_parse.py           # data/metrics.json 에 x 를 붙여 저장
  python -m unittest test_metric_parse.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "metrics.json"

BIG = {"조": 1e12, "억": 1e8, "만": 1e4}
SMALL = {"천": 1e3, "백": 1e2}
TOK = re.compile(r"(\d+(?:\.\d+)?)?(조|억|만|천|백)?")
NUMPART = r"[+\-−]?\d[\d,]*(?:\.\d+)?(?:\s*(?:조|억|만|천|백)\s*\d*[\d,]*(?:\.\d+)?)*(?:\s*(?:조|억|만|천|백))?"
UNITS = [("%p", "%p", "pct"), ("%", "%", "pct"), ("원", "원", "amount"), ("달러", "달러", "amount"), ("위안", "위안", "amount"), ("엔", "엔", "amount"),
         ("유로", "유로", "amount"), ("GWh", "GWh", "count"), ("MW", "MW", "count"), ("GW", "GW", "count"), ("척", "척", "count"), ("대", "대", "count"),
         ("명", "명", "count"), ("곳", "곳", "count"), ("건", "건", "count"), ("개", "개", "count"), ("톤", "톤", "count"), ("t", "t", "count"),
         ("배", "배", "count"), ("선", "선", "level"), ("포인트", "포인트", "level"), ("p", "포인트", "level")]


def kor_num(s):
    """'1조2천500억' → 1.25e12, '1조2천억' → 1.2e12, '15만3460' → 153460, '501억4000만' → 50140000000. 못 읽으면 None"""
    s = (s or "").replace(",", "").replace(" ", "")
    if not s or not re.fullmatch(r"\d+(?:\.\d+)?(?:(?:\d+(?:\.\d+)?)?(?:조|억|만|천|백)|\d+(?:\.\d+)?)*", s):
        return None
    total, section = 0.0, 0.0
    for n, u in TOK.findall(s):
        if n == "" and u == "":
            continue
        if u in BIG:
            total += (section + (float(n) if n else 0.0)) * BIG[u]      # '2천억': 앞에 쌓인 2천에 억을 곱한다
            section = 0.0
        elif u in SMALL:
            section += (float(n) if n else 1.0) * SMALL[u]
        else:
            section += float(n)
    return total + section


def one(s):
    """'+27.7%' · '501억4000만달러' · '5,375선' → (숫자, 단위, 갈래) 또는 None"""
    s = s.strip()
    m = re.fullmatch(r"([+\-−]?)(" + NUMPART[7:] + r")\s*(.*)", s)
    if not m:
        return None
    sign = -1 if m.group(1) in ("-", "−") else 1
    n = kor_num(m.group(2))
    if n is None:
        return None
    rest = m.group(3).strip()
    for suf, u, kind in UNITS:
        if rest == suf:
            return sign * n, u, kind
    if rest == "":
        return sign * n, "", "count"
    return None


def per_of(k):
    m = re.search(r"\(([^)]*(?:\d{4}|\d+월|분기|상반기|하반기|연간|올해|내년)[^)]*)\)", k or "")
    return m.group(1).strip() if m else ""


def parse(v, k=""):
    s = str(v or "").strip()
    x = {}
    if re.match(r"^약\s*", s):
        x["approx"] = True
        s = re.sub(r"^약\s*", "", s)
    if re.search(r"\s*(이상|돌파|넘게|초과)$", s):
        x["plus"] = True
        s = re.sub(r"\s*(이상|돌파|넘게|초과)$", "", s)
    if re.match(r"^연\s*", s):
        x["rate"] = True
        s = re.sub(r"^연\s*", "", s)
    per = per_of(k)
    if per:
        x["per"] = per
    m = re.fullmatch(r"(\d{4})년\s*(\d{1,2})월(?:\s*(\d{1,2})일)?", s)
    if m:
        x.update(kind="date", d="%s-%02d" % (m.group(1), int(m.group(2))) + ("-%02d" % int(m.group(3)) if m.group(3) else ""))
        return x
    if re.search(r"\s+vs\.?\s+", s):
        a, b = re.split(r"\s+vs\.?\s+", s, maxsplit=1)
        pa, pb = one(a), one(b)
        if pa and pb:
            x.update(kind="pair", n=pa[0], u=pa[1], n2=pb[0], u2=pb[1])
            return x
        x["kind"] = "text"
        return x
    if "~" in s:
        a, b = s.split("~", 1)
        pb = one(b)
        pa = one(a)
        if pb and (not pa or (pa[1] == "" and pb[1])):
            pa = one(a.strip() + pb[1]) or pa
        if pa and pb and pa[1] == pb[1]:
            # '1조2천500억~1조7천500억달러': 앞쪽에 단위가 없으면 뒤쪽 단위를 따른다
            x.update(kind="range", lo=pa[0], hi=pb[0], u=pb[1])
            return x
        x["kind"] = "text"
        return x
    p = one(s)
    if p:
        x.update(kind=p[2], n=p[0], u=p[1])
        return x
    x["kind"] = "text"
    return x


def stamp(store):
    n = 0
    for tiles in (store.get("chains") or {}).values():
        for t in tiles:
            t["x"] = parse(t.get("v"), t.get("k"))
            n += 1
    return n


def main():
    store = json.loads(OUT.read_text(encoding="utf-8"))
    n = stamp(store)
    OUT.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds = {}
    for tiles in store["chains"].values():
        for t in tiles:
            kinds[t["x"]["kind"]] = kinds.get(t["x"]["kind"], 0) + 1
    print("핵심 숫자 %d개 칸 나눔: %s" % (n, " ".join("%s %d" % kv for kv in sorted(kinds.items()))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
