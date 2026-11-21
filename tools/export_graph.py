"""map.html 의 회사(C)·거래 관계(E)·경쟁 묶음(PEERS)을 data/graph.json 으로 뽑는다 (개인판 2의 공급망 파급·기업 화면용).
E 한 줄 = [공급하는 쪽, 받는 쪽, 품목, 설명, 산업]. PEERS 한 줄 = {ch: 산업, t: 묶음 이름, m: [같은 일을 하는 회사들]}.
map.html 을 고치면 다시 실행한다."""
import json, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
s = (ROOT / "map.html").read_text(encoding="utf-8")
C = json.loads(re.search(r"^const C = (\{.*?\});$", s, re.M).group(1))
E = json.loads(re.search(r"^const E = (\[.*?\]);$", s, re.M).group(1))
INV = json.loads(re.search(r"^const INV = (\{.*?\});$", s, re.M).group(1))
PEERS = json.loads(re.search(r"^const PEERS = (\[.*?\]);$", s, re.M).group(1))
names = {k: [v[0], v[1], v[2], v[3]] for k, v in C.items()}
# 설명(e[3])에 근거가 적힌 독점(대체 공급자가 없다 등)은 병목 계산이 '근거 있는 독점'으로 쓰게 표시한다
SOLE = re.compile(r"(?<!비)독점\s*(공급|생산|기술|업체)|대체\s*공급(자|사)가\s*없|대체\s*불가|유일한\s*(공급|업체|회사)|단독\s*공급|하나뿐")
ENDED = re.compile(r"공급\s*(종료|중단)|계약\s*(종료|해지)|거래\s*끊")


def meta(e):
    m = {}
    d = e[3] if len(e) > 3 else ""
    if SOLE.search(d or ""):
        m["sole"] = 1
    if ENDED.search(d or ""):
        m["ended"] = 1
    return m


# 사람이 출처를 붙여 지정한 핵심 거래 (config/core_edges.json): 출처·확인한 날이 있는 줄만, 지도에 있는 거래에만 붙인다
CORE = {}
for c in (json.loads((ROOT / "config/core_edges.json").read_text(encoding="utf-8")).get("edges") if (ROOT / "config/core_edges.json").exists() else []):
    if c.get("sup") and c.get("cust") and str(c.get("src", "")).startswith("http") and c.get("checked"):
        CORE[(c["sup"], c["cust"])] = c["src"]


def meta2(e):
    m = meta(e)
    if (e[0], e[1]) in CORE:
        m["core"] = CORE[(e[0], e[1])]
    return m


edges = [[e[0], e[1], e[2], e[4] if isinstance(e[4], list) else [e[4]]] + ([meta2(e)] if meta2(e) else []) for e in E]
missing = [k for k in CORE if not any((e[0], e[1]) == k for e in E)]
if missing:
    print("핵심 거래 가운데 지도에 없는 짝:", missing)
peers = [{"ch": p["ch"], "t": p["t"], "m": [x for x in p["m"] if x in names]} for p in PEERS]
(ROOT / "data/graph.json").write_text(json.dumps({"names": names, "edges": edges, "inv": INV, "peers": peers}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("graph", len(names), "회사", len(edges), "관계", len(peers), "경쟁 묶음")
