"""정기보고서 '주요 매출처·매입처' 비중 → data/customers.json

수주 공시(tools/weights.py)는 계약 한 건의 크기만 알려 준다. 사업·반기·분기보고서의
'주요 매출처' 문단과 표에는 '이 고객이 우리 매출의 몇 %' 가 적혀 있다. 그 숫자를 읽어
공급망 지도의 거래 짝에 비중을 붙인다.

  매출처(revenue): 보고서를 낸 회사 > 상대방.  ratio = 보고서 낸 회사 매출 중 그 상대방 비중(%)
  매입처(cost)   : 상대방 > 보고서를 낸 회사.  ratio = 보고서 낸 회사 매입 중 그 상대방 비중(%)

읽는 곳: '주요 매출처'·'주요 고객'·'주요 거래처'·'주요 매입처'가 나온 문단과 그 바로 뒤 표 두 개.
  문단: "한빛전자(38.2%)", "대한소재 41.0%" 처럼 이름 옆에 % 가 붙은 것
  표  : 머리줄에 비중·비율·% 칸이 있고, 이름 칸이 있는 표의 각 줄
버리는 것: 합계·기타·소계·내수·수출 같은 말, 100% 초과, 'A사'처럼 이름을 숨긴 상대방(따로 센다)
상대방 이름은 tools/weights.py 의 Resolver 로 지도 회사에 맞춘다. 못 맞춘 이름은 unmatched 에 남긴다.
숫자는 보고서에 적힌 값 그대로 쓰고 추정하지 않는다.

  DART_API_KEY=... python tools/customers.py [--max-docs 600] [--only skh,sec]
"""
import datetime as dt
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contracts_backfill as B  # noqa: E402
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/customers.json"
DOC = "https://opendart.fss.or.kr/api/document.xml"
LOOK_MONTHS = 15            # 이만큼 안의 가장 최근 정기보고서

KEY = re.compile(r"주요\s*(?:매출처|고객사?|거래처|판매처|매입처|공급처|공급업체)|(?:주요\s*)?원재료\s*매입처")
COST = re.compile(r"매입처|공급처|공급업체|원재료")
ANON = re.compile(r"^(?:고객사?|거래처|매출처|매입처|해외|국내)?\s*[A-Z](?:\s*사|社)?$|^[A-Z]\s*(?:고객|거래처)$")
BAD = re.compile(r"^(?:합\s*계|총\s*계|소\s*계|계|기\s*타|기타\s*매출처|내수|수출|국내|해외|전체|매출액?|비중|비율|구\s*분|"
                 r"제품|상품|용역|매출처|매입처|거래처|고객|주요\s*고객|당기|전기|전년)$")
NOTNAME = re.compile(r"매출|비중|증가|감소|전년|대비|이상|이하|차지|억원|백만원|천원")
PAIR = re.compile(r"(?P<name>[가-힣A-Za-z0-9&.\-·() ]{2,40}?)\s*[\(:：]?\s*(?:매출\s*비중\s*|약\s*)?"
                  r"(?P<pct>\d{1,3}(?:\.\d+)?)\s*%\s*\)?")
LEAD = re.compile(r"^(?:당사의?|회사의?|연결실체의?|(?:주요\s*)?(?:원재료\s*|제품\s*)?"
                  r"(?:매출처|고객사?|거래처|판매처|매입처|공급처|공급업체)(?:는|은|로는|으로는)?|및|그리고|와|과|등|각각)\s*")
TAIL = re.compile(r"\s*(?:등|이며|이고|로|으로|에|의|가|이|는|은|를|을|와|과|및)$")


def _txt(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&cr;", " ").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"\s+", " ", s).strip()


def clean_name(raw):
    n = (raw or "").strip()
    for _ in range(4):
        m = LEAD.sub("", n).strip()
        if m == n:
            break
        n = m
    n = TAIL.sub("", n).strip(" ,、·-")
    return n.replace("㈜", "").replace("(주)", "").strip()


def ok_name(n):
    if not n or len(n) < 2 and not ANON.match(n):
        return False
    if BAD.match(n) or NOTNAME.search(n):
        return False
    return not re.fullmatch(r"[\d.,%\s]+", n)


def from_sentence(s, side):
    """문단 한 개에서 (이름, 비중, 쪽, 근거 문장)"""
    out = []
    for m in PAIR.finditer(s):
        name, pct = clean_name(m.group("name")), float(m.group("pct"))
        if not ok_name(name) or not (0 < pct <= 100):
            continue
        out.append((name, pct, side, s[:200]))
    return out


def _num(c):
    m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%?$", c.replace(",", "").strip())
    return float(m.group(1)) if m else None


def from_table(tbl, side):
    """표 하나에서 (이름, 비중, 쪽, 근거). 머리줄에 비중 칸과 이름 칸이 있어야 읽는다."""
    rows = []
    for tr in re.findall(r"<TR[^>]*>(.*?)</TR>", tbl, re.S | re.I):
        cells = [_txt(c[1]) for c in re.findall(r"<(TD|TH|TE|TU)[^>]*>(.*?)</\1>", tr, re.S | re.I)]
        if cells:
            rows.append(cells)
    if len(rows) < 2:
        return []
    head_i, pc, nc = None, None, None
    for i, r in enumerate(rows[:3]):
        p = [j for j, c in enumerate(r) if re.search(r"비\s*중|비\s*율|%", c)]
        n = [j for j, c in enumerate(r) if re.search(r"매출처|매입처|거래처|고객|회사|업체|구\s*분|상호", c)]
        if p and n:
            head_i, pc, nc = i, p[-1], n[0]
            break
    if head_i is None:
        return []
    out = []
    for r in rows[head_i + 1:]:
        if len(r) != len(rows[head_i]):          # 칸이 합쳐진 줄은 어느 칸인지 확신할 수 없어 건너뛴다
            continue
        name, pct = clean_name(r[nc]), _num(r[pc])
        if pct is None or not ok_name(name) or not (0 < pct <= 100):
            continue
        out.append((name, pct, side, ("표: " + " | ".join(r))[:200]))
    return out


def extract(xml):
    """정기보고서 원문(XML)에서 매출처·매입처 비중 후보를 순서대로 뽑는다"""
    blocks = re.findall(r"<(P|TABLE|TITLE)[^>]*>(.*?)</\1>", xml, re.S | re.I)
    out, armed, side = [], 0, "revenue"
    for tag, body in blocks:
        tag = tag.upper()
        if tag in ("P", "TITLE"):
            t = _txt(body)
            if KEY.search(t):
                side = "cost" if COST.search(t) else "revenue"
                out += from_sentence(t, side)
                armed = 2                          # 바로 뒤 표 두 개까지 읽는다
            elif tag == "TITLE":
                armed = 0
        elif armed:
            out += from_table(body, side)
            armed -= 1
    seen, uniq = set(), []
    for c in out:                                   # 같은 이름·쪽은 처음 것만
        k = (c[0], c[2])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def pairs_of(cid, cands, resolve, rcp, date, kind):
    """후보 → 지도 회사 짝. (짝 dict, 못 맞춘 이름, 익명 수)"""
    pairs, unmatched, anon = {}, [], 0
    for name, pct, side, quote in cands:
        if ANON.match(name):
            anon += 1
            continue
        pid, how = resolve(name)
        if not pid or pid == cid:
            if how in ("none", "unnamed"):
                unmatched.append(name)
            continue
        key = (cid + ">" + pid) if side == "revenue" else (pid + ">" + cid)
        if key in pairs and pairs[key]["ratio"] >= pct:
            continue
        pairs[key] = {"ratio": pct, "of": "sup_rev" if side == "revenue" else "cust_cost", "by": cid,
                      "name": name, "how": how, "rcp": rcp, "date": date, "doc": kind, "quote": quote}
    return pairs, unmatched, anon


def raw_doc(key, rcp):
    url = DOC + "?" + urllib.parse.urlencode({"crtfc_key": key, "rcept_no": rcp})
    req = urllib.request.Request(url, headers={"User-Agent": "industry-map/1.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        body = r.read()
    if not body.startswith(b"PK"):
        raise RuntimeError(body[:160].decode("utf-8", "ignore"))
    z = zipfile.ZipFile(io.BytesIO(body))
    names = sorted(z.namelist(), key=lambda n: -z.getinfo(n).file_size)
    if not names:
        return ""
    b = z.read(names[0])
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "ignore")


def latest_report(key, corp, today, fetch=B.get):
    """최근 LOOK_MONTHS 안의 가장 최근 사업·반기·분기보고서 (접수번호, 날짜, 이름)"""
    bgn = (dt.date.fromisoformat(today) - dt.timedelta(days=31 * LOOK_MONTHS)).strftime("%Y%m%d")
    j = json.loads(fetch("list.json", key, corp_code=corp, bgn_de=bgn, end_de=today.replace("-", ""),
                         pblntf_ty="A", page_count=100).decode("utf-8", "ignore"))
    if j.get("status") == "020":
        raise B.Limit(j.get("message"))
    for it in j.get("list") or []:                   # 최신순
        nm = it.get("report_nm") or ""
        if re.search(r"사업보고서|반기보고서|분기보고서", nm):
            d = it.get("rcept_dt") or ""
            return it.get("rcept_no"), "%s-%s-%s" % (d[:4], d[4:6], d[6:8]), re.sub(r"\s+", " ", nm).strip()
    return None


def run(key, companies, resolve, old, today, max_docs=600, only=None, fetch=B.get, fetch_doc=raw_doc,
        sleep=0.2, log=print):
    codes = B.corp_codes(key, fetch)
    pairs = {k: v for k, v in (old.get("pairs") or {}).items()}
    seen = dict(old.get("seen") or {})              # 회사 id → 마지막으로 읽은 접수번호
    unmatched, anon, st = {}, 0, {"companies": 0, "docs": 0, "found": 0, "stop": ""}
    kr = [(cid, c) for cid, c in companies.items() if c.get("country") == "KR" and re.fullmatch(r"\d{6}", str(c.get("code", "")))]
    for cid, c in kr:
        if only and cid not in only:
            continue
        corp = codes.get(c["code"])
        if not corp:
            continue
        st["companies"] += 1
        try:
            rep = latest_report(key, corp, today, fetch)
        except B.Limit as e:
            st["stop"] = "요청 한도: %s" % e
            break
        except Exception as e:  # noqa: BLE001
            log("목록 실패", cid, e)
            continue
        if not rep or seen.get(cid) == rep[0]:
            continue
        if st["docs"] >= max_docs:
            st["stop"] = "max-docs"
            break
        try:
            xml = fetch_doc(key, rep[0])
        except Exception as e:  # noqa: BLE001
            log("원문 실패", cid, rep[0], e)
            continue
        st["docs"] += 1
        found, um, an = pairs_of(cid, extract(xml), resolve, rep[0], rep[1], rep[2])
        for k in [k for k, v in pairs.items() if v.get("by") == cid]:
            del pairs[k]                             # 같은 회사의 지난 보고서 값은 새 보고서로 바꾼다
        pairs.update(found)
        st["found"] += len(found)
        anon += an
        for n in um:
            unmatched[n] = unmatched.get(n, 0) + 1
        seen[cid] = rep[0]
        time.sleep(sleep)
    return pairs, seen, unmatched, anon, st


def main(argv):
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        print("DART_API_KEY 가 없어 건너뜀")
        return 0
    max_docs, only = 600, None
    for i, a in enumerate(argv):
        if a == "--max-docs" and i + 1 < len(argv):
            max_docs = int(argv[i + 1])
        if a == "--only" and i + 1 < len(argv):
            only = set(argv[i + 1].split(","))
    companies = W.load(ROOT / "config/companies.json", {}) or {}
    graph = W.load(ROOT / "data/graph.json", {}) or {}
    resolve = W.Resolver(companies, graph.get("names") or {}, W.load(ROOT / "config/party_alias.json", {}) or {})
    old = W.load(OUT, {}) or {}
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    pairs, seen, unmatched, anon, st = run(key, companies, resolve, old, today, max_docs, only)
    edges = {(e[0], e[1]) for e in graph.get("edges") or []}
    for k, v in pairs.items():
        s, c = k.split(">")
        v["edge"] = 1 if (s, c) in edges else (-1 if (c, s) in edges else 0)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    um = sorted(unmatched.items(), key=lambda kv: -kv[1])[:200]
    W.save(OUT, {"updated": now, "pairs": pairs, "seen": seen, "unmatched": [n for n, _ in um], "anon": anon})
    print("정기보고서 매출처: 회사 %(companies)d곳 · 원문 %(docs)d건 · 새로 찾은 짝 %(found)d개" % st,
          "· 전체 짝 %d개 · 지도에 없던 짝 %d개 · 이름 숨긴 상대 %d · 못 맞춘 이름 %d"
          % (len(pairs), sum(1 for v in pairs.values() if v["edge"] == 0), anon, len(um)),
          "· 멈춤(%s)" % st["stop"] if st["stop"] else "")
    for k, v in list(pairs.items())[:8]:
        print("  ", k, v["ratio"], "%", v["of"], v["name"], v["doc"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
