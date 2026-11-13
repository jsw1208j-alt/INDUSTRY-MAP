"""한 다리 알림 재료 → data/radar.json

최근 사실마다 '어느 회사에 닿았나'를 미리 계산해 둔다. 안드로이드 앱(한다리)은 이 파일만 받아
폰에 저장된 내 종목과 겹치는 새 사실이 있으면 알림을 띄운다. 계정·서버 없이 돈다.

닿는 방식은 spread.js 의 0·1단계와 같다.
  0단계: 사실에 이름이 나온 회사 (impact 의 방향, 없으면 산업 tone)
  1단계: 이름이 나온 회사의 공급사·고객사·경쟁사로 번진 회사 (impact 의 sup·cust·peer)
         방향이 엇갈리게 두 번 닿으면 mixed. 이름이 나온 회사는 직접 표시를 따른다.
2단계(한 다리 더)는 알림에 쓰지 않는다: 너무 많고 약하다.

  python tools/radar.py
"""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead as L  # noqa: E402  (spread.js 와 같은 거래 구분·경쟁 묶음)
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KEEP_HOURS = 72
MAX_ITEMS = 300


def hits(G, f, chain):
    """사실 하나가 닿는 회사 → [단계, 방향, 거쳐 온 회사, 관계]"""
    out = {}
    marks = {e.get("co"): e for e in f.get("impact") or [] if e.get("co")}
    named = [c for c in f.get("companies") or [] if c]
    for c in named:
        e = marks.get(c)
        out[c] = [0, (e or {}).get("dir") or ("" if e else (f.get("tone") or "")), "", ""]

    def put(i, d, via, rel):
        r = out.get(i)
        if r and r[0] == 0:
            return
        if not r:
            out[i] = [1, d, via, rel]
        elif r[1] != d:
            r[1] = "mixed"

    for e in f.get("impact") or []:
        co = e.get("co")
        if co not in out or out[co][0] != 0:
            continue
        if e.get("sup"):
            for i in G.sup(co, chain):
                put(i, e["sup"], co, "sup")
        if e.get("cust"):
            for i in G.cust(co, chain):
                put(i, e["cust"], co, "cust")
        if e.get("peer"):
            for i in G.rivals(co, chain):
                put(i, e["peer"], co, "peer")
    return out


def shown_at(f):
    return f.get("window_to") or ((f.get("date") or "") + "T00:00:00Z")


def build(digest, graph, now):
    G = L.Graph(graph)
    names = graph.get("names") or {}
    cut = (now - dt.timedelta(hours=KEEP_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items, used = [], set()
    for ch, facts in (digest.get("chains") or {}).items():
        for f in facts:
            t = shown_at(f)
            if not f.get("id") or t < cut or f.get("_repeat"):
                continue
            h = hits(G, f, ch)
            if not h:
                continue
            items.append({"id": f["id"], "t": t, "chain": ch, "text": (f.get("text") or "")[:120], "hits": h})
            for k, v in h.items():
                used.add(k)
                if v[2]:
                    used.add(v[2])
    items.sort(key=lambda x: (x["t"], x["id"]), reverse=True)
    items = items[:MAX_ITEMS]
    nm = {i: names[i][0] for i in sorted(used) if i in names and names[i]}
    return {"keep_hours": KEEP_HOURS, "items": items, "names": nm}


def main(argv):
    now = dt.datetime.now(dt.timezone.utc)
    digest = W.load(ROOT / "data/digest.json", {}) or {}
    graph = W.load(ROOT / "data/graph.json", {}) or {}
    out = build(digest, graph, now)
    W.save(ROOT / "data/radar.json", dict(updated=now.strftime("%Y-%m-%dT%H:%M:%SZ"), **out))
    n1 = sum(1 for it in out["items"] for v in it["hits"].values() if v[0] == 1)
    print("한 다리 알림 재료: 사실 %d건 · 닿는 회사 %d곳(번져 온 것 %d)" % (len(out["items"]), len(out["names"]), n1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
