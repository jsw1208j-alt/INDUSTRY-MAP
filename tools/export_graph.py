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
edges = [[e[0], e[1], e[2], e[4] if isinstance(e[4], list) else [e[4]]] for e in E]
peers = [{"ch": p["ch"], "t": p["t"], "m": [x for x in p["m"] if x in names]} for p in PEERS]
(ROOT / "data/graph.json").write_text(json.dumps({"names": names, "edges": edges, "inv": INV, "peers": peers}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("graph", len(names), "회사", len(edges), "관계", len(peers), "경쟁 묶음")
