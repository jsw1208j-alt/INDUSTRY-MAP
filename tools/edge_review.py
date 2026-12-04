"""관계선 검수 기록 (설계서 F1 · 2주차) — config/edge_review.json

사람(또는 8팀 검수 세션)이 지도 선 하나를 원문과 맞춰 보고 남긴 판정이다. 손으로 쓰거나 review.html 이 만든다.

  {"ok":  [{"sup": 공급사 id, "cust": 고객사 id, "kind": "공시|보고서|IR|보도",
            "src": 원문 링크, "src2": 두 번째 언론 링크(보도일 때 필수), "quote": 원문에서 옮긴 짧은 구절,
            "ratio": 비중 %(있으면), "of": "sup_rev|cust_cost", "by": 검수자, "at": "YYYY-MM-DD"}],
   "rej": [{"sup", "cust", "why": 기각 까닭, "by", "at"}]}

등급 (tools/edge_evidence.py 가 읽는다)
  A : kind 가 공시·보고서이고 src 가 DART·SEC·정부 원문 (trust.is_official)
  B : 회사 IR 자료, 또는 서로 다른 언론 두 곳(src·src2)이 품목까지 적은 보도
  기각(rej) : 원문과 맞지 않는 선. edge_evidence.json 에 g="X" 로 남고, data/graph.json 거래 정보에 rej=1 이 붙어
              공급망 번짐(spread.js · tools/spreadrules.py)에서 빠진다. 지도에서 지우지는 않는다(되돌릴 수 있게).

  python tools/edge_review.py --check     # 형식 검사 (틀린 줄을 보여 주고 1 을 돌려준다)
"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import trust  # noqa: E402

PATH = ROOT / "config" / "edge_review.json"
KINDS = ("공시", "보고서", "IR", "보도")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BrokenReview(ValueError):
    """검수 기록 파일이 깨졌다. 빈 기록으로 바꿔 계속하면 승인이 사라지고 기각 표시(rej=1)가 지워지므로 멈춘다."""


def load(path=PATH):
    """검수 기록을 읽는다. 파일이 없거나, 깨졌거나, ok·rej 칸이 없으면 BrokenReview 로 멈춘다.

    예전에는 깨진 파일도 빈 기록으로 바꿔 계속했다. 그래서 2026-11-26 에 review.html 내보내기를
    기존 내용 아래에 이어 붙여 JSON 이 두 덩어리가 됐을 때, 승인 41줄이 통째로 무시됐는데도
    --check 는 '오류 0' 으로 통과했다 (실사 보고서 F-01)."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        # HEF-T01 F-009 보완(재감사 v1.2): 파일이 없어지면 승인이 통째로 사라지는데 예전엔 빈 기록으로 조용히 계속했다.
        # 저장소에는 늘 있는 파일이라(2026-11-25 부터) 없으면 멈춘다. 새로 시작할 땐 {"ok": [], "rej": []} 파일을 만든다
        raise BrokenReview("%s 가 없음 — 지워졌다면 되살리고, 처음이면 {\"ok\": [], \"rej\": []} 로 만드세요" % p.name) from e
    except OSError as e:
        raise BrokenReview("%s 를 읽지 못함: %s" % (p.name, e)) from e
    try:
        d = json.loads(text)
    except ValueError as e:
        raise BrokenReview("%s 가 JSON 형식이 아님 (%s). review.html 내보내기를 붙여 넣을 때 "
                           "기존 내용을 전부 지우고 붙였는지 확인하세요." % (p.name, e)) from e
    # HEF-T01 F-009 보완: ok·rej 두 칸이 모두 '있어야' 한다. {} 나 한쪽만 있는 파일은 승인·기각이 사라진 것과 구별할 수 없다
    if not isinstance(d, dict) or not isinstance(d.get("ok"), list) or not isinstance(d.get("rej"), list):
        raise BrokenReview("%s 맨 바깥은 {\"ok\": [...], \"rej\": [...]} 모양이어야 함 (두 칸 모두 필요)" % p.name)
    return {"ok": d.get("ok") or [], "rej": d.get("rej") or []}


def key(r):
    return "%s>%s" % (r.get("sup"), r.get("cust"))


def host(u):
    try:
        return urlparse(u or "").netloc.lower().removeprefix("www.")
    except ValueError:
        return ""


def grade_of(r):
    """승인 한 줄의 등급. 조건을 못 채우면 None (그 줄은 등급을 올리지 못한다)."""
    k, src = r.get("kind"), r.get("src") or ""
    if not src.startswith("http"):
        return None
    if k in ("공시", "보고서") and trust.is_official(src):
        return "A"
    if k == "IR":
        return "B"
    if k == "보도":
        s2 = r.get("src2") or ""
        if s2.startswith("http") and host(s2) and host(s2) != host(src):
            return "B"
        return None
    if trust.is_official(src):          # 종류를 잘못 적었어도 공식 원문이면 A
        return "A"
    return None


def problems(review, known_ids=None):
    """형식 오류 목록. known_ids 가 있으면 지도에 없는 회사 id 도 잡는다."""
    out = []
    seen = {}
    for i, r in enumerate(review.get("ok") or []):
        w = "ok[%d] %s" % (i, key(r))
        if not r.get("sup") or not r.get("cust"):
            out.append(w + ": sup·cust 없음")
        if r.get("kind") not in KINDS:
            out.append(w + ": kind 는 " + "·".join(KINDS))
        if not (r.get("quote") or "").strip():
            out.append(w + ": quote(원문 구절) 없음")
        elif len(r["quote"]) > 200:
            out.append(w + ": quote 는 200자 이하")
        if not DAY.match(r.get("at") or ""):
            out.append(w + ": at 은 YYYY-MM-DD")
        if grade_of(r) is None:
            out.append(w + ": 등급 조건 미달 (공시·보고서는 DART·SEC·정부 원문, 보도는 서로 다른 언론 두 곳)")
        seen.setdefault(key(r), []).append("ok")
    for i, r in enumerate(review.get("rej") or []):
        w = "rej[%d] %s" % (i, key(r))
        if not r.get("sup") or not r.get("cust"):
            out.append(w + ": sup·cust 없음")
        if not (r.get("why") or "").strip():
            out.append(w + ": why(기각 까닭) 없음")
        if not DAY.match(r.get("at") or ""):
            out.append(w + ": at 은 YYYY-MM-DD")
        seen.setdefault(key(r), []).append("rej")
    for k, v in seen.items():
        if "ok" in v and "rej" in v:
            out.append(k + ": 승인과 기각이 함께 있음 (하나만 남긴다)")
    if known_ids is not None:
        for r in (review.get("ok") or []) + (review.get("rej") or []):
            for side in ("sup", "cust"):
                if r.get(side) and r[side] not in known_ids:
                    out.append(key(r) + ": 모르는 회사 id " + r[side])
    return out


def approved(review):
    """{선: 승인 한 줄} — 등급 조건을 채운 줄만. 같은 선이 여럿이면 최근 것."""
    out = {}
    for r in sorted(review.get("ok") or [], key=lambda r: r.get("at") or ""):
        if grade_of(r):
            out[key(r)] = r
    return out


def rejected(review):
    return {key(r): r for r in review.get("rej") or [] if r.get("sup") and r.get("cust")}


def flag_graph(graph, review):
    """data/graph.json 거래 정보(e[4])에 기각 표시 rej=1 을 붙이거나 뗀다. 바뀐 선 수를 돌려준다."""
    rej = rejected(review)
    n = 0
    for e in graph.get("edges") or []:
        if len(e) < 5 or not isinstance(e[4], dict):
            while len(e) < 4:
                e.append([])
            if len(e) < 5:
                e.append({})
            elif not isinstance(e[4], dict):
                e[4] = {}
        k = e[0] + ">" + e[1]
        mark = str(rej[k].get("at") or "")[:10] or 1 if k in rej else None   # HEF-T01 F-011: 기각 결정일 (과거 기준 그래프는 그 다음 날부터만 뺌)
        if k in rej and e[4].get("rej") != mark:
            e[4]["rej"] = mark
            n += 1
        elif k not in rej and e[4].get("rej"):
            del e[4]["rej"]
            n += 1
    return n


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    try:
        review = load(PATH)
    except BrokenReview as e:
        print("✗", e)
        print("승인 ?줄 · 기각 ?줄 · 오류 1 (파일을 읽지 못함)")
        return 1
    if "--check" in argv:
        try:
            ids = set(json.loads((ROOT / "config" / "companies.json").read_text(encoding="utf-8")))
            g = json.loads((ROOT / "data" / "graph.json").read_text(encoding="utf-8"))
            ids |= set(g.get("names") or {})
        except (OSError, ValueError):
            ids = None
        bad = problems(review, ids)
        for b in bad:
            print("✗", b)
        print("승인 %d줄 · 기각 %d줄 · 오류 %d" % (len(review["ok"]), len(review["rej"]), len(bad)))
        return 1 if bad else 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
