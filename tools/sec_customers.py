"""SEC 연간보고서(10-K)의 '주요 고객' 비중 → data/customers_sec.json

미국 상장사는 10-K 에 매출의 10% 이상을 차지한 고객을 적는다. 이름을 밝힌 경우만 쓴다
("Apple accounted for 22% of net revenue"). 'Customer A' 같은 익명 고객은 쓰지 않는다.
여기서 얻은 비중은 정기보고서 주요 매출처(data/customers.json)와 같은 자격으로, 공급망 번짐에서
'확인된 거래'가 된다 (tools/spreadrules.py pair_fn, v2.html spPair).

대상: 지도에서 공급사 쪽으로 나오는 미국 회사(티커가 SEC 에 있는 곳). 같은 10-K 는 다시 읽지 않는다(seen).
비율은 원문 숫자 그대로. 상대방 이름은 지도 회사 이름·별칭·SEC 등록 이름으로 맞춘다.

  python tools/sec_customers.py [--only nvda,qcom] [--max 80]
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/customers_sec.json"
UA = os.environ.get("SEC_USER_AGENT", "").strip() or "supply-news-cards github.com/jsw1208j-alt/INDUSTRY-MAP"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
SUBS = "https://data.sec.gov/submissions/CIK%010d.json"
DOC = "https://www.sec.gov/Archives/edgar/data/%d/%s/%s"

# 영문 회사 이름 꼬리표
TAIL = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|llc|plc|holdings?|group|n\.?v|s\.?a|ag|se)\b\.?", re.I)
ANON = re.compile(r"^(customer|distributor|direct customer|indirect customer|one customer|a customer|two customers|our largest)\b", re.I)
# "X accounted for (approximately) N% of (our) (total|net) revenue|sales"
# 이름 = 대문자로 시작하는 낱말 1~6개 (사이에 and·&·of 허용). 동사·숫자 쪽만 대소문자를 가리지 않는다
NAME = r"(?P<name>[A-Z][A-Za-z0-9&.'’\-]*(?:\s+(?:[A-Z][A-Za-z0-9&.'’\-]*|&|of|and)){0,5})"
SENT = [
    re.compile(NAME + r"(?:,?\s+(?:and\s+its\s+(?:affiliates|subsidiaries)|Inc\.?|Corporation|Corp\.?),?)?,?\s+(?i:accounted\s+for|represented|comprised)\s+"
               r"(?i:approximately\s+|about\s+)?(?P<pct>\d{1,2}(?:\.\d)?)\s?%\s+(?i:of\s+(?:our\s+)?(?:total\s+|net\s+|consolidated\s+)*(?:revenue|revenues|sales|net\s+sales))"),
    re.compile(r"(?i:sales|revenue|revenues)\s+to\s+" + NAME + r",?\s+(?i:accounted\s+for|represented)\s+"
               r"(?i:approximately\s+|about\s+)?(?P<pct>\d{1,2}(?:\.\d)?)\s?%"),
]
NOT_NAME = re.compile(r"^(United\s+States|U\.S|North\s+America|South\s+America|Latin\s+America|Asia|Europe|EMEA|China|Japan|Korea|Taiwan|Middle\s+East|Silver|Gold|Copper|Customer|Customers|Distributor|Distributors|One|Two|Three|Our|We|The|This|These|Sales|Revenue|No|Each|Any|Direct|Indirect|Fiscal|In|During|For|As|Other|Total|Net|A)\b")


def norm(s):
    s = html.unescape(str(s or "")).lower()
    s = TAIL.sub(" ", s)
    s = re.sub(r"[^a-z0-9가-힣]+", "", s)
    return s


def text_of(raw):
    t = raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else raw
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    return re.sub(r"\s+", " ", t)


def find_customers(text):
    """10-K 본문 → [(이름, 비율, 인용)] (이름 밝힌 것만, 같은 이름은 가장 큰 비율 하나)"""
    best = {}
    for rx in SENT:
        for m in rx.finditer(text):
            name = m.group("name").strip(" ,.")
            name = re.sub(r"^(?:and|in|for|of|the|fiscal\s+\d{4},?|during\s+\w+(\s+\d{4})?,?|in\s+fiscal\s+\d{4},?)\s+", "", name, flags=re.I).strip(" ,")
            name = re.sub(r"^(?:the\s+)", "", name, flags=re.I)
            # 'Apple and Qualcomm' 처럼 두 회사를 합친 비율은 누구 몫인지 몰라 쓰지 않는다
            if not name or ANON.match(name) or NOT_NAME.match(name) or len(name) < 2 or re.search(r"\s(and|&)\s", name):
                continue
            pct = float(m.group("pct"))
            if pct <= 0 or pct > 100:
                continue
            q = text[max(0, m.start() - 20): m.end() + 10].strip()
            k = norm(name)
            if k and (k not in best or pct > best[k][1]):
                best[k] = (name, pct, q[:200])
    return list(best.values())


class Names:
    """영문 이름 → 지도 회사 id. 지도 이름·별칭·SEC 등록 이름(티커로 이은 것)을 쓴다."""

    def __init__(self, companies, graph_names, sec_titles, extra=None):
        idx = {}

        def add(n, cid):
            k = norm(n)
            if len(k) >= 3:
                idx.setdefault(k, set()).add(cid)
        for cid, c in companies.items():
            for n in [c.get("name")] + list(c.get("aliases") or []):
                add(n, cid)
            if c.get("code"):
                t = sec_titles.get(str(c["code"]).upper())
                if t:
                    add(t, cid)
        for cid, v in (graph_names or {}).items():
            if v:
                add(v[0], cid)
                t = sec_titles.get(str(v[1]).upper()) if len(v) > 1 else None
                if t:
                    add(t, cid)
        for n, cid in (extra or {}).items():
            add(n, cid)
        self.idx = {k: next(iter(v)) for k, v in idx.items() if len(v) == 1}

    def __call__(self, name):
        k = norm(name)
        if k in self.idx:
            return self.idx[k]
        # 'Apple Inc. and its affiliates' 처럼 앞부분이 맞으면
        for kk in sorted(self.idx, key=len, reverse=True):
            if len(kk) >= 4 and k.startswith(kk):
                return self.idx[kk]
        return None


# 10-K 에 자주 나오는 이름 가운데 지도 이름과 다른 것
EXTRA = {"Taiwan Semiconductor Manufacturing": "tsmc", "TSMC": "tsmc", "Samsung": "sec", "Samsung Electronics": "sec",
         "SK hynix": "skh", "SK Hynix": "skh", "Hon Hai": "foxconn", "Foxconn": "foxconn", "Microsoft": "msft", "Amazon": "amzn",
         "Alphabet": "googl", "Google": "googl", "Meta Platforms": "meta", "Apple": "aapl", "Dell": "dell", "Hewlett Packard Enterprise": "hpe",
         "Nvidia": "nvda", "NVIDIA": "nvda", "Oracle": "orcl", "OpenAI": "openai", "Tesla": "tsla", "Huawei": "huawei", "Lenovo": "lenovo"}


def build(scan, names, sup_ids, seen_prev, pairs_prev, today):
    """scan(cid) → (접수번호, 문서 이름, 보고 기간, 본문) 또는 None. 같은 접수번호는 다시 읽지 않는다."""
    pairs = {k: v for k, v in (pairs_prev or {}).items()}
    seen = dict(seen_prev or {})
    unmatched = []
    for cid in sup_ids:
        got = scan(cid, seen.get(cid))
        if not got:
            continue
        acc, url, period, text = got
        seen[cid] = acc
        for k in [k for k, v in pairs.items() if v.get("by") == cid]:
            del pairs[k]                      # 새 10-K 가 나오면 그 회사 짝은 새로
        for name, pct, quote in find_customers(text):
            tid = names(name)
            if not tid or tid == cid:
                unmatched.append([cid, name, pct])
                continue
            pairs[cid + ">" + tid] = {"ratio": pct, "of": "sup_rev", "by": cid, "name": name, "doc": "10-K (" + period + ")",
                                      "date": period, "url": url, "quote": quote, "show": True}
    return {"updated": today, "pairs": pairs, "seen": seen, "unmatched": unmatched[:80]}


def make_scan(sec_json, sec_get, ciks):
    def scan(cid, last_acc):
        cik = ciks.get(cid)
        if not cik:
            return None
        subs = sec_json(SUBS % cik) or {}
        rec = (subs.get("filings") or {}).get("recent") or {}
        for i, form in enumerate(rec.get("form") or []):
            if form not in ("10-K", "10-K/A"):
                continue
            acc = rec["accessionNumber"][i]
            if acc == last_acc:
                return None
            doc = rec["primaryDocument"][i]
            url = DOC % (cik, acc.replace("-", ""), doc)
            raw = sec_get(url)
            if not raw:
                return None
            return acc, url, rec.get("reportDate", [""] * (i + 1))[i] or rec["filingDate"][i], text_of(raw)
        return None
    return scan


def http(url, pause=[0.0]):
    wait = 0.15 - (time.time() - pause[0])
    if wait > 0:
        time.sleep(wait)
    pause[0] = time.time()
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=40).read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return d


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--max", type=int, default=400)
    a = ap.parse_args(argv)
    companies = load(ROOT / "config/companies.json", {}) or {}
    graph = load(ROOT / "data/graph.json", {}) or {}
    gnames = graph.get("names") or {}
    tick = json.loads(http(TICKERS))
    titles = {v["ticker"].upper(): v.get("title", "") for v in tick.values()}
    cik_of = {v["ticker"].upper(): int(v["cik_str"]) for v in tick.values()}
    ciks = {}
    for cid, v in gnames.items():
        code = str((companies.get(cid) or {}).get("code") or (v[1] if len(v) > 1 else "")).upper()
        if (v[2] if len(v) > 2 else "") == "US" and code in cik_of:
            ciks[cid] = cik_of[code]
    sups = sorted({e[0] for e in graph.get("edges") or [] if e[0] in ciks})
    if a.only:
        sups = [x for x in a.only.split(",") if x in ciks]
    sups = sups[:a.max]
    prev = load(OUT, {}) or {}
    names = Names(companies, gnames, titles, EXTRA)
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = build(make_scan(lambda u: json.loads(http(u) or b"{}"), http, ciks), names, sups, prev.get("seen"), prev.get("pairs"), today)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("SEC 주요 고객: 대상 %d곳 · 짝 %d개 · 못 맞춘 이름 %d개" % (len(sups), len(out["pairs"]), len(out["unmatched"])))
    for k, v in sorted(out["pairs"].items(), key=lambda kv: -kv[1]["ratio"])[:15]:
        print("  %s %s%% (%s)" % (k, v["ratio"], v["name"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
