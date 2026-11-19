"""기업 카드 사전·세 갈래 미래·기업별 만약에 검사.

예약 작업이 하루 다섯 번, 한 번에 두 회사씩 config/cards/<id>.json 에 이 세 칸을 채운다 (지시문: tools/card_prompt.md).
여기서 형식을 검사하고, 문구(투자 권유·가치 판단)와 출처는 build_cards.py 가 검사한다.

    python tools/card_check.py sec skh        # 두 회사 검사. 통과하면 0, 아니면 1
    python tools/card_check.py --next 2       # 줄(config/card_queue.json)에서 다음 두 회사 id 를 보여 준다
    python tools/card_check.py --done sec skh # 줄에 끝났다고 적는다

칸 (config/cards/<id>.json):
  dict      사전: define(한 줄 정의), products[{name, what, share?, src}], rivals{text, src}, owners{text, src}, terms[{t, d}], history[문장]
  futures   세 갈래 미래: asof, branch(이 회사의 미래를 가르는 갈림길), looked(살펴본 갈래 수), dropped[{name, why}](버린 갈래),
            items[3개 {id a|b|c, name, dir up|down|mixed, story, steps[{when, what}], signs[{t, kw[]}], breaks, impact{sup, cust, peer}, watch[], src[]}]
  whatif    기업별 만약에: [{k, t, d, sup, cust, peer, why, src}] 3~5개. 화면의 '만약에'와 묻기가 공급망으로 번지는 곳을 계산한다.
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARDS = ROOT / "config/cards"
QUEUE = ROOT / "config/card_queue.json"
DIRS = {"up", "down", "mixed"}
SIDE = DIRS | {""}


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _s(v, n=None):
    return isinstance(v, str) and v.strip() != "" and (n is None or len(v) <= n)


def check_card(cid, c, companies, only_whatif=False):
    """only_whatif: 사전·미래 없이 만약에(whatif)·출처만 검사한다 (만약에를 먼저 채운 카드)"""
    e = []
    if not c:
        return ["카드 파일이 없거나 JSON 이 아님"]
    srcs = {s.get("id") for s in c.get("sources") or []}
    if only_whatif:                         # 만약에만 먼저 채운 카드는 출처 모양도 본다
        ids = [s.get("id") for s in c.get("sources") or []]
        if len(ids) != len(set(ids)):
            e.append("sources: id 가 겹침")
        for i, s in enumerate(c.get("sources") or []):
            if not (s.get("id") and s.get("title") and str(s.get("url", "")).startswith("http")):
                e.append(f"sources[{i}]: id·title·url(http…) 필요")

    def src_ok(where, v, need=True):
        v = v or []
        if need and not v:
            e.append(f"{where}: src 가 비었음")
        for s in v:
            if s not in srcs:
                e.append(f"{where}: sources 에 없는 출처 '{s}'")

    d = c.get("dict")
    if only_whatif and d is None:
        pass
    elif not isinstance(d, dict):
        e.append("dict(사전) 없음")
    else:
        if not _s(d.get("define"), 80):
            e.append("dict.define: 80자 이하 한 줄 정의가 필요")
        ps = d.get("products") or []
        if not 2 <= len(ps) <= 8:
            e.append("dict.products: 2~8개")
        for i, p in enumerate(ps):
            if not (_s(p.get("name"), 40) and _s(p.get("what"), 120)):
                e.append(f"dict.products[{i}]: name(40자)·what(120자) 필요")
            src_ok(f"dict.products[{i}]", p.get("src"))
        for k in ("rivals", "owners"):
            x = d.get(k)
            if not (isinstance(x, dict) and _s(x.get("text"), 200)):
                e.append(f"dict.{k}: text(200자 이하) 필요")
            else:
                src_ok(f"dict.{k}", x.get("src"))
        for i, t in enumerate(d.get("terms") or []):
            if not (_s(t.get("t"), 30) and _s(t.get("d"), 150)):
                e.append(f"dict.terms[{i}]: t·d 필요")
    f = c.get("futures")
    if only_whatif and f is None:
        pass
    elif not isinstance(f, dict):
        e.append("futures(세 갈래 미래) 없음")
    else:
        try:
            dt.date.fromisoformat(f.get("asof") or "")
        except ValueError:
            e.append("futures.asof: YYYY-MM-DD")
        if not _s(f.get("branch"), 120):
            e.append("futures.branch: 이 회사의 미래를 가르는 갈림길 한 줄(120자)")
        if not isinstance(f.get("looked"), int) or f["looked"] < 6:
            e.append("futures.looked: 살펴본 갈래 수(6 이상 정수)")
        dr = f.get("dropped") or []
        if len(dr) < 2 or not all(_s(x.get("name"), 40) and _s(x.get("why"), 120) for x in dr):
            e.append("futures.dropped: 버린 갈래 2개 이상 {name, why}")
        items = f.get("items") or []
        if len(items) != 3:
            e.append("futures.items: 정확히 3개")
        names = set()
        for i, it in enumerate(items):
            w = f"futures.items[{i}]"
            if it.get("id") not in ("a", "b", "c"):
                e.append(f"{w}.id: a·b·c")
            if not _s(it.get("name"), 30):
                e.append(f"{w}.name: 30자 이하")
            names.add(it.get("name"))
            if it.get("dir") not in DIRS:
                e.append(f"{w}.dir: up·down·mixed")
            if not _s(it.get("story"), 300):
                e.append(f"{w}.story: 300자 이하")
            st = it.get("steps") or []
            if not 2 <= len(st) <= 4 or not all(_s(s.get("when"), 20) and _s(s.get("what"), 120) for s in st):
                e.append(f"{w}.steps: 2~4개 {{when, what}}")
            sg = it.get("signs") or []
            if not 2 <= len(sg) <= 4 or not all(_s(s.get("t"), 80) and s.get("kw") and all(_s(k, 20) for k in s["kw"]) for s in sg):
                e.append(f"{w}.signs: 2~4개 {{t, kw[낱말]}} — kw 는 사실 문장에서 찾을 낱말")
            if not _s(it.get("breaks"), 150):
                e.append(f"{w}.breaks: 이 미래가 깨지는 신호(150자)")
            im = it.get("impact") or {}
            if not all(im.get(k, "") in SIDE for k in ("sup", "cust", "peer")):
                e.append(f"{w}.impact: sup·cust·peer 는 up·down·mixed·빈칸")
            src_ok(w, it.get("src"))
        if len(names) != len(items):
            e.append("futures.items: 이름이 겹침")
        ds = {it.get("dir") for it in items}
        if items and not ("up" in ds and "down" in ds):
            e.append("futures.items: 좋은 쪽(up)과 나쁜 쪽(down) 미래가 하나씩은 있어야 함")
    wi = c.get("whatif")
    if not isinstance(wi, list) or not 3 <= len(wi) <= 5:
        e.append("whatif: 3~5개")
    else:
        ks = set()
        for i, x in enumerate(wi):
            w = f"whatif[{i}]"
            if not re.fullmatch(r"[a-z0-9-]{2,24}", x.get("k") or ""):
                e.append(f"{w}.k: 영문 소문자·숫자·- 2~24자")
            ks.add(x.get("k"))
            if not _s(x.get("t"), 40):
                e.append(f"{w}.t: 40자 이하 사건 이름")
            if x.get("d") not in DIRS:
                e.append(f"{w}.d: 이 회사에 up·down·mixed")
            if not all(x.get(k, "") in SIDE for k in ("sup", "cust", "peer")):
                e.append(f"{w}: sup·cust·peer 는 up·down·mixed·빈칸")
            if not any(x.get(k) for k in ("sup", "cust", "peer")):
                e.append(f"{w}: 공급사·고객사·경쟁사 중 하나는 방향이 있어야 번진다")
            if not _s(x.get("why"), 150):
                e.append(f"{w}.why: 150자 이하")
            src_ok(w, x.get("src"), need=False)
        if len(ks) != len(wi):
            e.append("whatif.k 가 겹침")
    if cid not in companies:
        e.append("config/companies.json 에 없는 회사")
    return e


def queue():
    return load(QUEUE, {"order": [], "done": []})


def main(argv):
    if argv[:1] == ["--next"]:
        n = int(argv[1]) if len(argv) > 1 else 2
        q = queue()
        done = set(q.get("done") or [])
        print(" ".join([c for c in q.get("order") or [] if c not in done][:n]))
        return 0
    if argv[:1] == ["--done"]:
        q = queue()
        for c in argv[1:]:
            if c not in q["done"]:
                q["done"].append(c)
        QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"끝난 회사 {len(q['done'])}곳 / 줄 {len(q['order'])}곳")
        return 0
    companies = load(ROOT / "config/companies.json", {})
    only = "--whatif" in argv                 # 만약에만 먼저 채운 카드: 사전·미래가 없어도 된다
    bad = 0
    for cid in [a for a in argv if a != "--whatif"]:
        errs = check_card(cid, load(CARDS / f"{cid}.json"), companies, only_whatif=only)
        print(("✓ " if not errs else "✗ ") + cid)
        for x in errs:
            print("   ", x)
        bad += bool(errs)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
