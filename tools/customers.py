"""정기보고서 '주요 매출처·매입처' 비중 → data/customers.json

수주 공시(tools/weights.py)는 계약 한 건의 크기만 알려 준다. 사업·반기·분기보고서의
'주요 매출처' 문단과 표에는 '이 고객이 우리 매출의 몇 %' 가 적혀 있다. 그 숫자를 읽어
공급망 지도의 거래 짝에 비중을 붙인다.

  매출처(revenue): 보고서를 낸 회사 > 상대방.  ratio = 보고서 낸 회사 매출 중 그 상대방 비중(%)
  매입처(cost)   : 상대방 > 보고서를 낸 회사.  ratio = 보고서 낸 회사 매입 중 그 상대방 비중(%)

읽는 곳: '주요 매출처'·'주요 고객'·'주요 거래처'·'주요 매입처'가 나온 문단과 그 바로 뒤 표 두 개.
  문단: "한빛전자(38.2%)", "대한소재 41.0%" 처럼 이름 옆에 % 가 붙은 것
  표  : 머리줄에 비중·비율·% 칸이 있고, 이름 칸이 있는 표의 각 줄
버리는 것: 합계·기타·소계·내수·수출 같은 말, 100% 초과, 'A사'처럼 이름을 숨긴 상대방(따로 센다),
          한 칸에 여러 회사가 적힌 줄(예: '현대제철, 동국제강, …')
상대방 이름은 tools/weights.py 의 Resolver 로 지도 회사에 맞추되, 이름·별칭이 정확히 같을 때만 쓴다
(앞부분만 같은 '자회사 추정'은 쓰지 않는다). 못 맞춘 이름은 unmatched 에 남긴다.
숫자는 보고서에 적힌 값 그대로 쓰고 추정하지 않는다.

화면에 보이는 짝(show)은 아래를 모두 지킨 것만이다. 나머지는 사람이 볼 검토 목록으로 남는다.
  - 공급망 지도에 같은 방향의 '거래' 관계가 이미 있다 (지분·기술·자금 관계는 아님)
  - 보고서를 낸 회사가 지주회사가 아니다 (지주회사 보고서의 표는 자회사 것이다)
  - 두 회사가 같은 그룹 이름(SK·LG·현대·삼성 등)으로 시작하지 않는다 (계열사 거래는 따로 표시)

읽기 규칙 2판 (2026-11-25, 설계서 F3 노출도 · 3주차) — 559개 보고서에서 짝이 25개뿐이던 원인 정리
  - 이름 끝 '이'·'가' 를 조사로 보고 잘라 '삼성디스플레'·'카카오페' 가 되던 것: 자르지 않은 이름부터 맞춰 본다
  - 'Lockheed Martin사' 처럼 영문 이름 뒤 '사', '주식회사·(유)' 같은 꼬리표, 한글로 풀어 쓴 영문
    ('삼성에스디아이' → 삼성SDI) 를 맞춰 본다
  - 시장 전망·가동률·성장률처럼 매출처와 상관없는 % 를 이름으로 잡던 것: % 가 '주요 매출처·매입처' 말에서
    200자 안에 있을 때만 읽고, 문장 조각·숫자가 섞인 이름은 버린다
  - 'A 계열'·'기업 B'·'A사(社)' 도 이름을 숨긴 상대방으로 센다
  - 규칙이 바뀌면(PARSER_V) 지난번에 읽은 보고서도 다시 읽는다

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
PARSER_V = 2                # 읽기 규칙이 바뀌면 올린다 → 다음 실행에서 모든 보고서를 다시 읽는다
NEAR = 200                  # % 는 '주요 매출처·매입처' 말에서 이만큼(글자) 안에 있어야 읽는다

KEY = re.compile(r"주요\s*(?:매출처|고객사?|거래처|판매처|매입처|공급처|공급업체)|(?:주요\s*)?원재료\s*매입처")
COST = re.compile(r"매입처|공급처|공급업체|원재료")
ANON = re.compile(r"^(?:고객사?|거래처|매출처|매입처|해외|국내|기업|회사)?\s*[A-Z](?:\s*사|社|\s*사\s*\(社\))?$|^[A-Z]\s*(?:고객|거래처|계열|업체)$")
BAD = re.compile(r"^(?:합\s*계|총\s*계|소\s*계|계|기\s*타|기타\s*(?:매출처|거래처|고객사?|매입처|업체)|내수|수출|국내|해외|전체|매출액?|비중|비율|구\s*분|"
                 r"제품|상품|용역|매출처|매입처|거래처|고객|주요\s*고객|당기|전기|전년)$")
NOTNAME = re.compile(r"매출|비중|증가|감소|전년|대비|이상|이하|차지|억원|백만원|천원|억\s*원|"
                     r"연평균|시장|가동률|점유|성장|생산량|수익|비율|매입액|기준|공시|대금|결제|계약금액|기록|판매|원가|"
                     r"세율|적립금|교환|배출량|규모|전망|평가|분기|누계|누적|합니다|습니다|하였|하고|되어|있으며|이며|됨|"
                     r"\d+\s*(?:년|억|만|대|개사|곳)")
PAIR = re.compile(r"(?P<name>[가-힣A-Za-z0-9&.\-·() 社]{2,40}?)\s*[\(:：]?\s*(?:매출\s*비중\s*|약\s*)?"
                  r"(?P<pct>\d{1,3}(?:\.\d+)?)\s*%\s*\)?")
LEAD = re.compile(r"^(?:당사의?|회사의?|연결실체의?|(?:주요\s*)?(?:원재료\s*|제품\s*)?"
                  r"(?:매출처|고객사?|거래처|판매처|매입처|공급처|공급업체)(?:는|은|로는|으로는)?|및|그리고|와|과|등|각각)\s*")
TAIL = re.compile(r"\s*(?:등|이며|이고|로|으로|에|의|는|은|를|을|와|과|및)$")      # '이'·'가'는 회사 이름 끝일 수 있어 맞출 때 따로 본다
PARTICLE_END = "이가"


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


MULTI = re.compile(r"[,、/]|\s및\s")
GROUPS = ("sk", "lg", "ls", "gs", "cj", "hd", "kt", "hl", "dl", "db", "포스코", "posco", "현대", "삼성", "한화", "롯데",
          "두산", "효성", "코오롱", "금호", "한진", "신세계", "한국타이어", "한솔", "태광", "대상", "농심", "오리온")
HOLDING = re.compile(r"순수\s*지주회사|사업\s*지주회사|지주회사로서|지주회사인\s*당사|당사는\s*(?:[^.]{0,40})지주회사")


def ok_name(n):
    if not n or len(n) < 2 and not ANON.match(n):
        return False
    if len(n) > 40 or n[0] in "(（[" or len(re.findall(r"\s", n)) > 5:
        return False
    if re.search(r"[가-힣]", n) and len(re.findall(r"\s", n)) > 2:     # 한글 이름에 띄어쓰기가 많으면 문장 조각이다
        return False
    if MULTI.search(n):
        return False
    if BAD.match(n) or NOTNAME.search(n):
        return False
    return not re.fullmatch(r"[\d.,%\s]+", n)


GROUP_SHARE = re.compile(r"(?:^|\s)등\s*$|외\s*\d*\s*(?:개\s*)?(?:사|곳)?\s*$")


def from_sentence(s, side):
    """문단 한 개에서 (이름, 비중, 쪽, 근거 문장)
    - 쪽(매출처/매입처)은 문단 전체가 아니라 그 숫자 바로 앞에 나온 마지막 '주요 매출처·매입처' 말로 정한다
      (한 문단에 '주요 매출처'와 '원재료'가 같이 나오면 방향이 뒤집히던 것을 막는다)
    - 'SK온 등 53.7%'·'포스코 외 2개사 30%' 처럼 여러 회사를 합친 비중은 한 회사 비중이 아니므로 버린다
    - 근거는 문단 앞 200자가 아니라 그 숫자 주변 글이다 (화면에서 이름과 숫자가 같이 보이게)"""
    out = []
    for m in PAIR.finditer(s):
        raw = re.split(r"[.。]\s|(?:는|은|로는|으로는|:)\s", m.group("name"))[-1].strip()   # 앞 문장·'매입처는' 같은 말은 이름이 아니다
        name, pct = clean_name(raw), float(m.group("pct"))
        if not ok_name(name) or not (0 < pct <= 100):
            continue
        if GROUP_SHARE.search(raw):
            continue
        keys = list(KEY.finditer(s, 0, m.start("pct")))
        if not keys or m.start("pct") - keys[-1].end() > NEAR:       # 매출처 말에서 먼 % 는 시장·가동률 같은 다른 숫자다
            continue
        sd = "cost" if COST.search(keys[-1].group(0)) else "revenue"
        a = max(0, m.start() - 80)
        out.append((name, pct, sd, ("…" if a else "") + s[a:m.end() + 20]))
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
        n = ([j for j, c in enumerate(r) if re.search(r"매출처|매입처|거래처|고객|판매처|공급처", c)] or
             [j for j, c in enumerate(r) if re.search(r"회사|업체|구\s*분|상호", c)])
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
        if GROUP_SHARE.search(r[nc].strip()):        # '풍산 등' 처럼 여러 회사를 합친 줄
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


def is_holding(xml):
    return bool(HOLDING.search(_txt(xml[:400000])))


def group_of(name):
    k = W.norm(name)
    return next((g for g in GROUPS if k.startswith(g)), None)


def judge(pairs, companies, graph, holding_by):
    """짝마다 지도 관계(edge)·계열 여부(aff)·화면 표시(show)를 붙인다.
    edge: 1 = 지도에 같은 방향 거래, 2 = 같은 방향이지만 지분·기술·자금 관계, -1 = 반대 방향만, 0 = 지도에 없음"""
    import lead as L
    lab = {}
    for e in graph.get("edges") or []:
        lab.setdefault((e[0], e[1]), []).append((e[2], e[4] if len(e) > 4 else None))
    names = graph.get("names") or {}

    def nm(i):
        return (companies.get(i) or {}).get("name") or (names.get(i) or [i])[0]
    for k, v in pairs.items():
        s, c = k.split(">")
        ls = lab.get((s, c))
        v["edge"] = (1 if any(L.is_trade(w, m) for w, m in ls) else 2) if ls else (-1 if (c, s) in lab else 0)
        gs, gc = group_of(nm(s)), group_of(nm(c))
        v["aff"] = 1 if gs and gs == gc else 0
        v["hold"] = 1 if holding_by.get(v.get("by")) else 0
        v["show"] = v["edge"] == 1 and not v["aff"] and not v["hold"]
    return pairs


SPELL = [("에스디아이", "SDI"), ("에스케이", "SK"), ("엘지", "LG"), ("케이티", "KT"), ("씨제이", "CJ"), ("지에스", "GS"),
         ("에이치디", "HD"), ("엘에스", "LS"), ("에이치엘", "HL"), ("디엘", "DL"), ("디비", "DB"), ("케이씨씨", "KCC")]
LEGAL = re.compile(r"^\s*(?:주식회사|\(주\)|㈜)\s*|\s*(?:\(주\)|㈜|\(유\)|주식회사|유한회사)\s*$")


def variants(name):
    """맞춰 볼 이름들 (앞에 있을수록 먼저). 원래 이름 → 끝 조사 뗀 것 → 영문 뒤 '사' 뗀 것 → 꼬리표 뗀 것 → 영문 풀어쓰기"""
    out = [name]
    if name and name[-1] in PARTICLE_END and len(name) > 2:
        out.append(name[:-1])
    out += [re.sub(r"(?<=[A-Za-z.])\s*사$", "", v) for v in list(out)]
    out += [LEGAL.sub("", v).strip() for v in list(out)]
    for v in list(out):
        w = v
        for ko, en in SPELL:
            w = w.replace(ko, en)
        out.append(w)
    seen, uniq = set(), []
    for v in out:
        if v and v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


def resolve_name(resolve, name):
    """정확히 같거나 별칭일 때만 (앞부분만 같은 자회사 추정은 쓰지 않는다). 못 맞추면 (None, 마지막 how)"""
    how = "none"
    for v in variants(name):
        pid, how = resolve(v)
        if pid and how in ("exact", "alias"):
            return pid, how
    return None, how if how in ("none", "unnamed") else "none"


def pairs_of(cid, cands, resolve, rcp, date, kind):
    """후보 → 지도 회사 짝. (짝 dict, 못 맞춘 이름, 익명 수)"""
    pairs, unmatched, anon = {}, [], 0
    for name, pct, side, quote in cands:
        if ANON.match(name):
            anon += 1
            continue
        pid, how = resolve_name(resolve, name)        # 앞부분만 같은 이름·묶음은 쓰지 않는다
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
    holding = dict(old.get("holding") or {})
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
        holding[cid] = 1 if is_holding(xml) else 0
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
    st["holding"] = holding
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
    resolve = W.Resolver(companies, graph.get("names") or {}, W.load(ROOT / "config/party_alias.json", {}) or {}, graph.get("en"))
    old = W.load(OUT, {}) or {}
    if old.get("v") != PARSER_V:                      # 읽기 규칙이 바뀌었으면 지난 보고서도 다시 읽는다
        old = dict(old, seen={})
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    pairs, seen, unmatched, anon, st = run(key, companies, resolve, old, today, max_docs, only)
    holding = st.pop("holding")
    judge(pairs, companies, graph, holding)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    um = sorted(unmatched.items(), key=lambda kv: -kv[1])[:200]
    W.save(OUT, {"updated": now, "v": PARSER_V, "pairs": pairs, "seen": seen, "holding": holding,
                 "unmatched": [n for n, _ in um], "anon": anon})
    shown = [k for k, v in pairs.items() if v["show"]]
    print("정기보고서 매출처: 회사 %(companies)d곳 · 원문 %(docs)d건 · 새로 찾은 짝 %(found)d개" % st,
          "· 전체 짝 %d개 · 화면에 보일 짝 %d개 · 지도에 없던 짝 %d개 · 계열 %d · 지주회사 보고서 %d · 이름 숨긴 상대 %d · 못 맞춘 이름 %d"
          % (len(pairs), len(shown), sum(1 for v in pairs.values() if v["edge"] == 0), sum(v["aff"] for v in pairs.values()),
             sum(v["hold"] for v in pairs.values()), anon, len(um)),
          "· 멈춤(%s)" % st["stop"] if st["stop"] else "")
    for k in shown[:15]:
        v = pairs[k]
        print("   보임", k, v["ratio"], "%", v["of"], v["name"], v["doc"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
