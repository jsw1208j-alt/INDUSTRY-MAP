"""거래 관계(지도 선)의 종류·표준 품목을 한 곳에서 정한다 → map.html 의 ETYPE, data/graph.json 거래 정보(t, it, since, until, cc)

전에는 관계 종류(거래·지분·기술·돈)를 화면·파이썬 다섯 곳이 각자 품목 글의 낱말로 짐작했다.
그래서 '식각 장비용 실리콘 부품'이 '비용'이 들어 있다고 돈 관계가 되고, '모듈·전동화 부품 + 지분 약 21%'가
지분 관계가 되어 번짐 계산에서 빠졌다. 이제 여기 한 곳에서 정하고, 나머지는 결과(t)만 읽는다.

판정 순서
  1) config/edge_meta.json 에 사람이 적은 t
  2) 품목 글이 'A + B' 꼴이면 앞(A)으로 판정 (앞이 물건이면 거래: '양극재 + 지분 약 80%' → 거래)
  3) 낱말 규칙 (RX_*): 정책 → 돈 → 지분 → 기술 → 나머지는 거래.  '장비용'의 '비용'은 돈이 아니다
     정책(policy) = 정부·규제가 회사에 미치는 줄 (관세·세액공제·약가 협상·인허가). 물건이 오가지 않으니 번짐에 쓰지 않는다
표준 품목(it): config/items.json 에서 위부터 처음 맞는 품목 (품목 글로만, 없으면 설명까지)

  python tools/edge_types.py          # map.html ETYPE 다시 쓰기 + 요약
  python tools/export_graph.py        # 그 다음 graph.json 다시 만들기 (export 가 이 파일의 함수를 쓴다)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RX_POLICY = re.compile(r"세액공제|관세|규제|정책|승인\s*심사|쿼터|무비자|명령|의무\s*비율|약가\s*협상|약값|보험\s*급여|대책|개정|요금\s*결정|발전\s*입찰")
RX_MONEY = re.compile(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|(?<!장)비용|결정|배당")
RX_STAKE = re.compile(r"최대주주|주주|지분|자회사|계열|투자|인수")
RX_TECH = re.compile(r"라이선스|기술|옵션|IP|협력|공동|합작|협약|컨소시엄|의향서")
TYPES = ("trade", "stake", "tech", "money", "policy")


def word_type(w):
    w = w or ""
    if RX_POLICY.search(w):
        return "policy"
    if RX_MONEY.search(w):
        return "money"
    if RX_STAKE.search(w):
        return "stake"
    if RX_TECH.search(w):
        return "tech"
    return "trade"


def auto_type(label):
    label = label or ""
    if " + " in label:
        return word_type(label.split(" + ")[0])
    return word_type(label)


def load_meta(path=ROOT / "config/edge_meta.json"):
    """{(sup, cust, item 또는 None): {...}}"""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for r in d.get("edges") or []:
        if r.get("sup") and r.get("cust"):
            out[(r["sup"], r["cust"], r.get("item"))] = r
    return out


def meta_of(M, e):
    """한 선에 붙은 사람 정보: 품목까지 같은 줄이 먼저, 없으면 짝 전체 줄"""
    return M.get((e[0], e[1], e[2])) or M.get((e[0], e[1], None)) or {}


def load_items(path=ROOT / "config/items.json"):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [(r["id"], r.get("fam", ""), re.compile(r["rx"])) for r in d.get("items") or []]


def item_of(items, label, desc=""):
    for txt in (label or "", desc or ""):
        if not txt:
            continue
        for iid, _, rx in items:
            if rx.search(txt):
                return iid
    return ""


def classify(edges, M=None, items=None):
    """edges: map.html E 줄 [sup, cust, 품목, 설명, 산업]. 줄마다 {t, it, ...사람 정보} 를 돌려준다"""
    M = load_meta() if M is None else M
    items = load_items() if items is None else items
    out = []
    for e in edges:
        m = meta_of(M, e)
        t = m.get("t") if m.get("t") in TYPES else auto_type(e[2])
        it = m.get("it") or (item_of(items, e[2], e[3] if len(e) > 3 else "") if t == "trade" else "")
        r = {"t": t}
        if it:
            r["it"] = it
        for k in ("since", "until", "cc"):
            if m.get(k) not in (None, ""):
                r[k] = m[k]
        out.append(r)
    return out


def key(e):
    return e[0] + ">" + e[1] + ">" + e[2]


def main():
    s = (ROOT / "map.html").read_text(encoding="utf-8")
    E = json.loads(re.search(r"^const E = (\[.*?\]);$", s, re.M).group(1))
    info = classify(E)
    etype = {key(e): r["t"] for e, r in zip(E, info)}
    js = "const ETYPE = " + json.dumps(etype, ensure_ascii=False, separators=(",", ":")) + ";"
    if re.search(r"^const ETYPE = .*;$", s, re.M):
        s = re.sub(r"^const ETYPE = .*;$", lambda m: js, s, count=1, flags=re.M)
    else:
        s = re.sub(r"^(const ETAG = .*;)$", lambda m: m.group(1) + "\n" + js, s, count=1, flags=re.M)
    (ROOT / "map.html").write_text(s, encoding="utf-8")
    from collections import Counter
    tc = Counter(r["t"] for r in info)
    changed = [(e, word_type_legacy(e[2]), r["t"]) for e, r in zip(E, info) if word_type_legacy(e[2]) != r["t"]]
    trade = [r for r in info if r["t"] == "trade"]
    print("관계 %d개 · 종류 %s · 예전 규칙과 다른 선 %d개 · 거래 중 표준 품목 있음 %d/%d"
          % (len(E), dict(tc), len(changed), sum(1 for r in trade if r.get("it")), len(trade)))
    for e, a, b in (changed[:60] if "-v" in sys.argv else []):
        print("   %s→%s  %s > %s  %s" % (a, b, e[0], e[1], e[2]))
    miss = [e[2] for e, r in zip(E, info) if r["t"] == "trade" and not r.get("it")]
    if miss and "--miss" in sys.argv:
        print("품목 코드 없음:", " / ".join(sorted(set(miss))))
    return 0


def word_type_legacy(w):
    """2026-11-22 전 규칙 (비교 출력용)"""
    w = w or ""
    if re.search(r"대금|요금|수수료|회사채|채권|자금|구독|광고비|약가|이자|비용|결정|배당", w):
        return "money"
    if RX_STAKE.search(w):
        return "stake"
    if RX_TECH.search(w):
        return "tech"
    return "trade"


if __name__ == "__main__":
    sys.exit(main())
