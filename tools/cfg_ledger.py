"""구성 판본 원장 → data/pit/cfg_versions.json   — HEF-T01 F-011 (HEF-T01-PLN-001 §3.3)

관계선·관계선 속성·묶음 구성원·별칭·산업 소속은 지금 파일 하나뿐이라, 과거 날짜 분석이 '지금 구성'을 쓰면 미래 정보가 된다.
이 원장은 저장소 git 이력에서 항목마다 처음 나타난 날(first_seen)과 사라진 날을 기록한다 (커밋 날짜 = 우리가 그것을 안 날).
항목을 모르면(원장에 없으면) '지금 처음 안 것'으로 본다 → 과거 날짜에는 쓰지 않는다.

모드 (CEO 조건 4):
  strict   (STRICT_OPERATIONAL, 기본): 우리가 그 구성을 실제로 갖고 있던 날부터 (first_seen < 기준일)
  evidence (PUBLIC_EVIDENCE): 관계선은 공시 근거의 최초 공개일(edge_evidence first)부터. 역사 복원 연구 전용이며
           운영 백테스트로 인증하지 않는다. 관계를 고른 시점(2026-11)의 선별 편향이 남는다. 속성·묶음·별칭·산업은 strict 와 같다.

  {"schema":1, "built_from": {파일: 마지막 커밋}, "edges": {"공급>고객": {"spans": [[처음, 사라짐|null]], "evidence_at"}},
   "attrs": {"공급>고객": {속성: [[값, 설정일]]}}, "groups": {묶음: {회사: [[처음, 사라짐|null]]}},
   "alias": {이름: [[회사, 처음]]}, "industry": {회사: {산업: [[처음, 사라짐|null]]}}}

  python tools/cfg_ledger.py --rebuild   # git 이력 전체로 다시 만들기 (전체 이력이 있는 사본에서 한 번. 결정적)
  python tools/cfg_ledger.py             # 지금 파일을 오늘 날짜로 덧붙이기 (cards.yml 매 회차)
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "cfg_versions.json"
SCHEMA = 2                                   # 2: 관계선 키에 품목 포함
ATTRS = ("until", "ended", "rej", "core", "sole", "avail")
MODES = ("strict", "evidence")


def _git(root, *a):
    return subprocess.run(["git", "-C", str(root)] + list(a), capture_output=True, text=True, check=True).stdout


FILES = ("map.html", "data/graph.json", "config/party_alias.json", "config/chains.json")


def ekey(e):
    """관계선 키 = 공급>고객|품목 (같은 두 회사 사이 새 품목은 새 관계선 — 쌍만으로 키를 잡으면 나중 품목이 예전 날짜를 얻는다)"""
    return "%s>%s|%s" % (e[0], e[1], e[2] if len(e) > 2 else "")


def snapshot(read):
    """read(경로) → 내용|None.  → {"edges": {키: 속성}, "groups": {...}, "alias": {...}, "industry": {(회사, 산업)}}
    관계선은 data/graph.json(속성 포함)이 있으면 그것, 없던 시기는 map.html 의 E"""
    snap = {"edges": {}, "groups": {}, "alias": {}, "industry": set()}
    g = None
    try:
        g = json.loads(read("data/graph.json") or "null")
    except ValueError:
        g = None
    if isinstance(g, dict) and g.get("edges"):
        for e in g["edges"]:
            snap["edges"][ekey(e)] = e[4] if len(e) > 4 and isinstance(e[4], dict) else {}
        snap["groups"] = g.get("groups") or {}
    else:
        m = re.search(r"^const E = (\[.*?\]);$", read("map.html") or "", re.M)
        if m:
            snap["edges"] = {ekey(e): {} for e in json.loads(m.group(1))}
    try:
        snap["alias"] = (json.loads(read("config/party_alias.json") or "{}") or {}).get("names") or {}
    except ValueError:
        pass
    try:
        chains = (json.loads(read("config/chains.json") or "{}") or {}).get("chains") or []
        snap["industry"] = {(co, c.get("id")) for c in chains for co in (c.get("companies") or [])}
    except ValueError:
        pass
    return snap


def _open_span(spans, day, here):
    """구간 목록에 그날 상태를 반영 (변화 있을 때만)"""
    opened = bool(spans) and spans[-1][1] is None
    if here and not opened:
        spans.append([day, None])
    elif not here and opened:
        spans[-1][1] = day


def update(book, snap, day):
    """구성 스냅숏 하나를 원장에 반영 (추가 전용: 열린 구간을 닫거나 새 구간·새 값만 덧붙인다)"""
    day = str(day)
    if not snap["edges"]:
        return book                                     # 읽지 못한 판은 '전부 사라짐'으로 보지 않는다
    E = book["edges"]
    for k in set(E) | set(snap["edges"]):
        _open_span(E.setdefault(k, {"spans": []})["spans"], day, k in snap["edges"])
    for k, meta in snap["edges"].items():
        for a in ATTRS:
            v = meta.get(a)
            h = book["attrs"].setdefault(k, {}).setdefault(a, [])
            if (not h and v is not None) or (h and h[-1][0] != v):
                h.append([v, day])
            if not h:
                del book["attrs"][k][a]
        if not book["attrs"].get(k):
            book["attrs"].pop(k, None)
    G = book["groups"]
    for gname in set(G) | set(snap["groups"]):
        cur = set(snap["groups"].get(gname) or [])
        ms = G.setdefault(gname, {})
        for m in set(ms) | cur:
            _open_span(ms.setdefault(m, []), day, m in cur)
    A = book["alias"]
    for nm, cid in snap["alias"].items():
        h = A.setdefault(nm, [])
        if not h or h[-1][0] != cid:
            h.append([cid, day])
    I = book["industry"]
    known = {(co, ch) for co, d in I.items() for ch in d}
    for co, ch in known | snap["industry"]:
        _open_span(I.setdefault(co, {}).setdefault(ch, []), day, (co, ch) in snap["industry"])
    return book


def empty():
    return {"schema": SCHEMA, "built_from": {}, "edges": {}, "attrs": {}, "groups": {}, "alias": {}, "industry": {}}


def build(root=ROOT, evidence=None):
    """git 이력 전체를 커밋 순서대로 다시 반영 (한 번 · 전체 이력이 있는 작업 사본에서만)"""
    book = empty()
    lines = [ln.split() for ln in _git(root, "log", "--reverse", "--format=%H %cs", "--", *FILES).splitlines() if ln.strip()]
    for sha, day in lines:
        def read(rel, sha=sha):
            try:
                return _git(root, "show", "%s:%s" % (sha, rel))
            except subprocess.CalledProcessError:
                return None
        update(book, snapshot(read), day)
        book["built_from"]["git"] = sha[:9]
    add_evidence(book, evidence)
    return book


def add_evidence(book, evidence):
    """edge_evidence 는 회사 쌍 단위 → 그 쌍의 모든 품목 선에 근거 최초일 (PUBLIC_EVIDENCE 연구 모드 전용)"""
    by_pair = {}
    for k in book["edges"]:
        by_pair.setdefault(k.split("|", 1)[0], []).append(k)
    for pair, info in (evidence or {}).items():
        if info.get("first") and info.get("g") in ("A", "B"):
            for k in by_pair.get(pair, []):
                book["edges"][k]["evidence_at"] = str(info["first"])[:10]


def load(path=None):
    path = path or PATH
    try:
        b = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        b = None
    if not isinstance(b, dict) or b.get("schema") != SCHEMA:
        b = {"schema": SCHEMA}
    for k in ("edges", "attrs", "groups", "alias", "industry"):
        b.setdefault(k, {})
    return b


def save(book, path=None):
    path = path or PATH
    book["about"] = ("HEF-T01 F-011 구성 판본 원장 (git 이력에서 다시 만듦). 관계선·속성·묶음·별칭·산업 소속이 처음 나타난 날. "
                     "원장에 없는 항목은 '지금 처음 안 것' → 과거 날짜에 쓰지 않는다. evidence_at 은 PUBLIC_EVIDENCE 연구 전용")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def _in(spans, day):
    return any(a < day and (b is None or b >= day) for a, b in spans or [])


def edge_ok(book, key, day, mode="strict"):
    """그날 쓸 수 있는 관계선인가. 모르는 관계선은 False"""
    if mode not in MODES:
        raise ValueError(mode)
    info = (book.get("edges") or {}).get(key)
    if not info:
        return False
    if mode == "evidence":
        ev = info.get("evidence_at")
        return bool(ev) and ev < day
    return _in(info.get("spans"), day)


def attr_at(book, key, attr, day):
    """그날 효력이 있던 속성 값 (그날 전에 설정된 마지막 값). 설정일을 모르면 '지금 안 것' → None"""
    h = ((book.get("attrs") or {}).get(key) or {}).get(attr) or []
    v = None
    for val, since in h:
        if since < day:
            v = val
    return v


def members_at(book, group, day):
    return {m for m, sp in ((book.get("groups") or {}).get(group) or {}).items() if _in(sp, day)}


def industry_at(book, cid, day):
    return {ch for ch, sp in ((book.get("industry") or {}).get(cid) or {}).items() if _in(sp, day)}


def alias_at(book, name, day):
    v = None
    for cid, since in (book.get("alias") or {}).get(name) or []:
        if since < day:
            v = cid
    return v


def ledger_for(graph, since):
    """시험·연구용: graph 의 모든 구성이 since 부터 있었다고 보는 원장 (실데이터 원장 대신 합성 그래프에 쓴다)"""
    book = empty()
    snap = {"edges": {ekey(e): (e[4] if len(e) > 4 and isinstance(e[4], dict) else {}) for e in graph.get("edges") or []},
            "groups": graph.get("groups") or {}, "alias": {}, "industry": set()}
    return update(book, snap, since)


_BOOK = {}


def book_cached(path=None):
    p = str(path or PATH)
    if p not in _BOOK:
        _BOOK[p] = load(path)
    return _BOOK[p]


def main(argv=None):
    a = argv if argv is not None else sys.argv[1:]
    try:
        ev = (json.loads((ROOT / "data" / "edge_evidence.json").read_text(encoding="utf-8")) or {}).get("edges") or {}
    except (OSError, ValueError):
        ev = {}
    if "--rebuild" in a:                                # 전체 git 이력이 있을 때만 (얕은 복제에서는 이력이 잘려 틀린다)
        if _git(ROOT, "rev-parse", "--is-shallow-repository").strip() == "true":
            print("얕은 복제라 이력으로 다시 만들 수 없음 — --rebuild 중단")
            return 1
        b = build(ROOT, ev)
    else:                                               # 매 회차: 지금 파일을 오늘 날짜로 덧붙임 (cards.yml)
        import datetime as dt
        b = load()
        if not b["edges"]:
            print("원장 없음 — 먼저 --rebuild")
            return 1
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
        update(b, snapshot(lambda rel: (ROOT / rel).read_text(encoding="utf-8") if (ROOT / rel).exists() else None), today)
        add_evidence(b, ev)
    save(b)
    first = sorted(sp[0][0] for v in b["edges"].values() for sp in [v["spans"]] if sp)
    print("구성 원장: 관계선 %d (처음 %s ~ %s, 공시 근거일 %d) · 속성 %d · 묶음 %d · 별칭 %d · 산업 소속 %d"
          % (len(b["edges"]), first[0] if first else "-", first[-1] if first else "-",
             sum(1 for v in b["edges"].values() if v.get("evidence_at")), len(b["attrs"]), len(b["groups"]),
             len(b["alias"]), sum(len(v) for v in b["industry"].values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
