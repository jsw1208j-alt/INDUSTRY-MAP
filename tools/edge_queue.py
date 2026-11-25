"""관계선 검수 대기열 (설계서 F1 · 2주차) → data/edge_queue.json

근거 없는(C) 선을 '많이 쓰이는 순서'로 줄 세우고, 이미 가진 자료에서 찾은 근거 후보와 검색 링크를 붙인다.
review.html 이 이 파일을 읽어 한 줄씩 승인·기각하게 한다.

쓰임(u): 최근 사실(data/digest_month.json)에 양 끝 회사가 나온 횟수. 호재·악재 표시가 붙은 사실은 2배.
         번짐 계산은 사실에 나온 회사에서 출발하므로, 이 숫자가 클수록 화면에 자주 쓰이는 선이다.
근거 후보(cand) — 사람이 원문을 열어 확인만 하면 되는 것
  보고서 : data/customers.json·customers_sec.json 의 매출처 짝 (화면에 안 쓰는 계열사 짝 포함)
  공시   : data/contracts_old.json 3년 공급계약 공시 중 계약 상대방 이름이 고객사 이름·별칭·영문명과 맞는 것
검색 링크(q): 네이버 뉴스 · 구글 · DART 회사 공시 목록

  python tools/edge_queue.py [--top 300]
"""
import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import edge_review  # noqa: E402

OUT = ROOT / "data" / "edge_queue.json"
TOP = 300


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def dart(rcp):
    return "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + rcp


def usage(facts):
    """회사 id → 쓰임 점수"""
    u = Counter()
    for f in facts:
        w = 2 if (f.get("tone") or f.get("impact")) else 1
        for c in set(f.get("companies") or []):
            u[c] += w
    return u


def name_keys(cid, companies, graph_names, en):
    """계약 상대방 이름과 맞출 이름들 (2글자 이하는 오탐이 많아 뺀다)."""
    c = companies.get(cid) or {}
    names = {c.get("name") or "", (graph_names.get(cid) or [""])[0], en.get(cid) or c.get("en") or ""}
    names |= set(c.get("aliases") or [])
    out = set()
    for n in names:
        n = (n or "").strip()
        if len(n) >= 3:
            out.add(n.lower())
    return out


def report_cands(key, cus, sec):
    out = []
    for src, label in ((cus, "정기보고서"), (sec, "10-K")):
        c = (src.get("pairs") or {}).get(key)
        if not c:
            continue
        u = c.get("url") or (dart(c["rcp"]) if c.get("rcp") else "")
        out.append({"kind": "보고서", "src": u, "quote": (c.get("quote") or "")[:160], "ratio": c.get("ratio"),
                    "of": c.get("of"), "d": c.get("date") or "", "t": (c.get("doc") or label) + (" · 계열사" if c.get("aff") else "")})
    return out


def contract_cands(sup, cust_names, old, limit=3):
    out = []
    for rcp, r in sorted((old.get("rows") or {}).items(), key=lambda kv: kv[1].get("date") or "", reverse=True):
        if r.get("co") != sup or not r.get("party"):
            continue
        p = r["party"].lower()
        if any(n in p for n in cust_names):
            out.append({"kind": "공시", "src": dart(rcp), "quote": ("%s · 상대방 %s" % (r.get("what") or r.get("kind") or "", r["party"]))[:160],
                        "d": r.get("date") or "", "t": "DART 공급계약 (%s)" % (r.get("date") or "")})
            if len(out) >= limit:
                break
    return out


def links(sn, cn, item):
    q = " ".join(x for x in (sn, cn, item) if x)
    return {"naver": "https://search.naver.com/search.naver?where=news&query=" + quote(q),
            "google": "https://www.google.com/search?q=" + quote(q),
            "dart": "https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm=" + quote(sn or "")}


def build(graph, evidence, facts, companies, cus, sec, old, review, top=TOP):
    names = graph.get("names") or {}
    en = graph.get("en") or {}
    u = usage(facts)
    ev = evidence.get("edges") or {}
    done = set(edge_review.approved(review)) | set(edge_review.rejected(review))
    rows = []
    for e in graph.get("edges") or []:
        sup, cust = e[0], e[1]
        k = sup + ">" + cust
        g = (ev.get(k) or {}).get("g", "C")
        m = e[4] if len(e) > 4 and isinstance(e[4], dict) else {}
        if g != "C" or k in done or m.get("t", "trade") != "trade":
            continue
        sn = (names.get(sup) or [sup])[0]
        cn = (names.get(cust) or [cust])[0]
        cand, seen = [], set()
        for c in report_cands(k, cus, sec) + contract_cands(sup, name_keys(cust, companies, names, en), old):
            if c["quote"] not in seen:          # 같은 계약의 정정·재공시는 한 번만
                seen.add(c["quote"])
                cand.append(c)
        rows.append({"k": k, "s": sup, "c": cust, "sn": sn, "cn": cn, "it": e[2] if len(e) > 2 else "",
                     "u": u[sup] + u[cust], "cand": cand, "q": links(sn, cn, e[2] if len(e) > 2 else "")})
    rows.sort(key=lambda r: (-r["u"], r["k"]))
    head = rows[:top]
    extra = [r for r in rows[top:] if r["cand"]]          # 후보가 있는 선은 순위 밖이어도 싣는다 (바로 승인할 수 있음)
    pick = sorted(head + extra, key=lambda r: (0 if r["cand"] else 1, -r["u"], r["k"]))
    # 진행판: 쓰임 상위 top 개 선(등급 무관) 중 A·B 비율
    allr = []
    for e in graph.get("edges") or []:
        k = e[0] + ">" + e[1]
        m = e[4] if len(e) > 4 and isinstance(e[4], dict) else {}
        if m.get("t", "trade") != "trade":
            continue
        allr.append((u[e[0]] + u[e[1]], k, (ev.get(k) or {}).get("g", "C")))
    allr.sort(key=lambda x: (-x[0], x[1]))
    topg = Counter(g for _, _, g in allr[:top])
    return {"top": top, "progress": {"A": topg["A"], "B": topg["B"], "C": topg["C"], "X": topg["X"]},
            "reviewed": {"ok": len(edge_review.approved(review)), "rej": len(edge_review.rejected(review))},
            "rows": pick}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=TOP)
    a = ap.parse_args(argv)
    month = load(ROOT / "data/digest_month.json")
    facts = [f for v in (month.get("chains") or {}).values() for f in v]
    out = build(load(ROOT / "data/graph.json"), load(ROOT / "data/edge_evidence.json"), facts,
                load(ROOT / "config/companies.json"), load(ROOT / "data/customers.json"), load(ROOT / "data/customers_sec.json"),
                load(ROOT / "data/contracts_old.json") and {"rows": load(ROOT / "data/contracts_old.json").get("rows") or {}},
                edge_review.load(), a.top)
    out["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    p = out["progress"]
    print("검수 대기 %d줄 (근거 후보 있음 %d) · 쓰임 상위 %d개 선: A %d · B %d · C %d · 기각 %d"
          % (len(out["rows"]), sum(1 for r in out["rows"] if r["cand"]), a.top, p["A"], p["B"], p["C"], p["X"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
