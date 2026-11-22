"""회사별 정리본 (data/kb) — '한다리에게 묻기'와 나중의 학습 재료.

흩어진 자료를 회사 하나당 다섯 칸으로 모은다. 원본 파일은 그대로 두고, 매시간 수집과 요약 올릴 때 다시 만든다.
    who   정체: 뭐 하는 회사, 사업 구조, 시장·본사·설립, 별명, 들어 있는 산업 지도·테마
    rel   관계: 공급사·고객 (품목, 공시로 확인된 거래 비중), 경쟁 묶음, 지분·기술·자금 관계
    num   숫자: 최근 실적 요약, 분기 실적, 최근 1년 수주·투자 공시 합계 (주가는 매일 바뀌어 화면이 따로 읽는다)
    ev    사건: 이 회사가 나온 사실(종류·방향 포함, 최근 12건), 최근 공시, 다가오는 일정
    view  해석: 리스크, 계획, 속한 산업의 2027 전망 한 줄, 세 갈래 미래(기업 카드의 futures)
    whatif 기업별 만약에 (기업 카드의 whatif)
data/kb/index.json 에는 이름·별명 → 종목 id, 산업 낱말, 사실 종류를 묻는 낱말을 모은다 (config/ask_words.json).

    python tools/kb.py
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import kinds as KD  # noqa: E402
import lead as L  # noqa: E402  (거래 구분이 spread.js 와 같다)

OUT = ROOT / "data/kb"
FACTS_PER_CO = 12


def load(p, default=None):
    p = ROOT / p
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return default


def norm(s):
    s = str(s or "").lower()
    for a, b in (("엘지", "lg"), ("에스케이", "sk"), ("씨제이", "cj"), ("케이티", "kt")):
        s = s.replace(a, b)
    return re.sub(r"\s+", "", s)


def fkey(f):
    return f.get("date") or (f.get("window_to") or "")[:10]


def all_facts(*docs):
    seen, out = set(), []
    for d in docs:
        for ch, facts in ((d or {}).get("chains") or {}).items():
            for f in facts:
                if f["id"] in seen:
                    continue
                seen.add(f["id"])
                out.append(dict(f, chain=ch))
    return sorted(out, key=fkey, reverse=True)


def build(cos, chains, graph, weights, facts, deals, holds, earnings, cal, themes, outlook, words, card_of, today):
    names = graph.get("names") or {}
    edges = graph.get("edges") or []
    peers = graph.get("peers") or []
    pairs = (weights or {}).get("pairs") or {}
    ch_title = {c["id"]: c["title"] for c in chains}
    out_ch = (outlook or {}).get("out") or {}
    year_ago = (dt.date.fromisoformat(today) - dt.timedelta(days=365)).isoformat()

    by_co_edges = {}
    for e in edges:
        for i in (0, 1):
            by_co_edges.setdefault(e[i], []).append(e)
    by_co_facts = {}
    for f in facts:
        for c in f.get("companies") or []:
            by_co_facts.setdefault(c, []).append(f)
    th_of = {}
    for t in (themes or {}).get("themes") or []:
        for role, ids in t.get("roles") or []:
            for c in ids:
                th_of.setdefault(c, []).append({"id": t["id"], "name": t["name"], "role": role})

    def nm(i):
        return (cos.get(i) or {}).get("name") or (names.get(i) or [i])[0]

    def wmark(sup, cust):
        p = pairs.get(f"{sup}>{cust}")
        return {"n": p.get("n"), "ratio": p.get("ratio")} if p and p.get("n") else None

    kb = {}
    for cid, c in cos.items():
        card = card_of(cid) or {}
        es = by_co_edges.get(cid, [])
        trade = [e for e in es if L.is_trade(e[2], e[4] if len(e) > 4 else None)]
        other = [e for e in es if not L.is_trade(e[2], e[4] if len(e) > 4 else None)]
        sup, cust, seen = [], [], set()
        for e in trade:
            if e[1] == cid and ("s", e[0]) not in seen:
                seen.add(("s", e[0]))
                sup.append({"id": e[0], "name": nm(e[0]), "item": e[2], "w": wmark(e[0], cid)})
            if e[0] == cid and ("c", e[1]) not in seen:
                seen.add(("c", e[1]))
                cust.append({"id": e[1], "name": nm(e[1]), "item": e[2], "w": wmark(cid, e[1])})
        key = lambda x: -(x["w"]["ratio"] or 0.001) if x["w"] else 0  # noqa: E731
        sup.sort(key=key)
        cust.sort(key=key)
        chs = sorted({ch for e in es for ch in (e[3] or [])}, key=lambda x: [c["id"] for c in chains].index(x) if x in ch_title else 99)
        pg = [{"name": p.get("t"), "chain": p.get("ch"), "ids": [m for m in p.get("m") or [] if m != cid]} for p in peers if cid in (p.get("m") or [])]
        fs = by_co_facts.get(cid, [])
        my_deals = sorted([r for r in (deals or {}).get("rows") or [] if r.get("co") == cid], key=lambda r: r.get("date") or "", reverse=True)
        yr = [r for r in my_deals if (r.get("date") or "") >= year_ago and r.get("kind") == "수주" and not r.get("fix")]
        my_hold = sorted([r for r in (holds or {}).get("rows") or [] if r.get("co") == cid], key=lambda r: r.get("date") or "", reverse=True)
        ea = [r for r in (earnings or {}).get("rows") or [] if r.get("id") == cid]
        ea = max(ea, key=lambda r: r.get("date") or "") if ea else None
        evs = [e for e in (cal or {}).get("events") or [] if cid in (e.get("companies") or []) and (e.get("date") or "") >= today]
        evs += [e for e in (earnings or {}).get("calendar") or [] if e.get("id") == cid and (e.get("date") or "") >= today]
        main_chs = sorted(chs, key=lambda ch: -sum(1 for e in es if ch in (e[3] or [])))   # 거래가 가장 많은 산업 먼저
        ol = next((dict(chain=ch, title=ch_title.get(ch), tone=out_ch[ch].get("toneText"), line=out_ch[ch].get("line")) for ch in main_chs if ch in out_ch), None)
        hl = (card.get("highlights") or {})
        q = (card.get("quarters") or {})
        kb[cid] = {
            "id": cid,
            "name": c.get("name"),
            "who": {
                "summary": card.get("summary") or "",
                "role": card.get("role") or ((names.get(cid) or [])[3:4] or [""])[0],
                "market": card.get("market") or "",
                "info": card.get("info") or "",
                "code": c.get("code"),
                "country": c.get("country"),
                "aliases": c.get("aliases") or [],
                "business": card.get("business") or [],
                "define": (card.get("dict") or {}).get("define") or "",
                "products": [{k: p.get(k) for k in ("name", "what", "share") if p.get(k)} for p in (card.get("dict") or {}).get("products") or []],
                "rivals": ((card.get("dict") or {}).get("rivals") or {}).get("text") or "",
                "owners": ((card.get("dict") or {}).get("owners") or {}).get("text") or "",
                "terms": (card.get("dict") or {}).get("terms") or [],
                "history": (card.get("dict") or {}).get("history") or [],
                "chains": [{"id": ch, "title": ch_title.get(ch, ch)} for ch in chs],
                "themes": th_of.get(cid, []),
            },
            "rel": {
                "sup": sup[:40],
                "cust": cust[:40],
                "peers": pg,
                "other": [{"id": e[1] if e[0] == cid else e[0], "name": nm(e[1] if e[0] == cid else e[0]), "item": e[2], "side": "out" if e[0] == cid else "in"} for e in other][:20],
            },
            "num": {
                "highlights": {"title": hl.get("title"), "caption": hl.get("caption"), "items": [{k: t.get(k) for k in ("label", "value", "sub") if t.get(k)} for t in hl.get("items") or []]} if hl.get("items") else None,
                "quarters": {"cur": q.get("cur") or "KRW", "rows": (q.get("rows") or [])[-6:]} if q.get("rows") else None,
                "season": {"q": (earnings or {}).get("quarter"), "chg": ea.get("chg"), "date": ea.get("date")} if ea and ea.get("chg") else None,
                "orders_1y": {"n": len(yr), "amt": sum((r.get("x") or {}).get("amt") or 0 for r in yr)} if yr else None,
            },
            "ev": {
                "facts": [{"id": f["id"], "date": fkey(f), "chain": f["chain"], "kind": f.get("kind") or KD.guess(f.get("text")),
                           "dir": next((m.get("dir") for m in f.get("impact") or [] if m.get("co") == cid), ""), "text": f["text"]} for f in fs[:FACTS_PER_CO]],
                "filings": [{"date": r.get("date"), "kind": r.get("kind"), "what": (r.get("x") or {}).get("what"), "amt": (r.get("x") or {}).get("amt"), "url": r.get("url")} for r in (my_deals + my_hold)[:8]],
                "calendar": [{"date": e.get("date"), "what": e.get("what")} for e in sorted(evs, key=lambda e: e.get("date") or "")[:6]],
            },
            "view": {
                "risks": [r.get("text") if isinstance(r, dict) else r for r in card.get("risks") or []][:6],
                "plans": ((card.get("plans") or {}).get("items") or [])[:6],
                "outlook": ol,
                "futures": {k: (card.get("futures") or {}).get(k) for k in ("asof", "branch", "looked", "dropped", "items")} if card.get("futures") else None,
            },
            "whatif": card.get("whatif") or [],
        }

    idx_names = {}
    for cid, c in cos.items():
        for n in [c.get("name")] + list(c.get("aliases") or []):
            n = norm(n)
            if len(n) >= 2 and not (re.fullmatch(r"[a-z0-9.&-]+", n) and len(n) < 3):
                idx_names.setdefault(n, cid)
    for n, cid in (words.get("nick") or {}).items():
        if cid in cos:
            idx_names[norm(n)] = cid
    index = {
        "kinds": KD.KINDS,
        "names": sorted(([n, i] for n, i in idx_names.items()), key=lambda x: -len(x[0])),
        "chain_words": sorted(([norm(w), ch] for w, ch in (words.get("chain") or {}).items() if ch in ch_title), key=lambda x: -len(x[0])),
        "kind_words": words.get("kind") or {},
        "n": len(kb),
    }
    return kb, index


def write_if_changed(p, obj):
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    if p.exists() and p.read_text(encoding="utf-8") == s:
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8")
    return True


def main(argv):
    now = dt.datetime.now(dt.timezone.utc)
    today = (now + dt.timedelta(hours=9)).date().isoformat()
    cos = load("config/companies.json", {})
    chains = (load("config/chains.json", {}) or {}).get("chains") or []
    facts = all_facts(load("data/digest.json", {}), load("data/digest_month.json", {}))
    kb, index = build(cos, chains, load("data/graph.json", {}), load("data/weights.json", {}), facts,
                      load("data/deals.json", {}), load("data/holdings.json", {}), load("data/earnings.json", {}),
                      load("data/catalysts.json", {}), load("data/themes.json", {}), load("data/outlook.json", {}),
                      load("config/ask_words.json", {}), lambda i: load(f"data/cards/{i}.json"), today)
    changed = sum(write_if_changed(OUT / "co" / f"{cid}.json", v) for cid, v in kb.items())
    keep = {f"{cid}.json" for cid in kb}
    for p in (OUT / "co").glob("*.json"):
        if p.name not in keep:
            p.unlink()
    write_if_changed(OUT / "index.json", index)
    print(f"회사별 정리본: {len(kb)}곳 (바뀐 곳 {changed}) · 이름·별명 {len(index['names'])}개")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
