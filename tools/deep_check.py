"""Claude가 채우는 개인판 2 자료 검사: data/outlook_track.json, data/themes.json

  outlook_track: 산업이 전망(outlook.json)에 있는지, 사실 id가 저장소에 있고 그 산업 사실인지, 한 사실이 양쪽에 동시에 있지 않은지
  themes:        id가 겹치지 않는지, 회사 id가 회사 목록에 있는지, 낱말·단계가 비어 있지 않은지

  python tools/deep_check.py [--drop]   --drop: 저장소에서 빠진 사실 id를 지운다 (보관 기간이 지난 것)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(n):
    return json.loads((ROOT / n).read_text(encoding="utf-8"))


def fact_chains():
    m = {}
    for n in ("data/digest_month.json", "data/digest.json"):
        try:
            for ch, v in load(n)["chains"].items():
                for f in v:
                    m[f["id"]] = ch
        except FileNotFoundError:
            pass
    return m


def check(track, themes, outlook, facts, cos, drop=False):
    errs, gone = [], 0
    for ch, sides in (track.get("chains") or {}).items():
        if ch not in (outlook.get("out") or {}):
            errs.append("전망에 없는 산업: %s" % ch)
        both = set(sides.get("bull") or []) & set(sides.get("bear") or [])
        if both:
            errs.append("%s: 양쪽에 동시에 있는 사실 %s" % (ch, sorted(both)))
        for k in ("bull", "bear"):
            keep = []
            for i in sides.get(k) or []:
                if i not in facts:
                    gone += 1
                    if not drop:
                        errs.append("%s.%s: 저장소에 없는 사실 %s (보관 기간이 지났으면 --drop)" % (ch, k, i))
                    continue
                if facts[i] != ch:
                    errs.append("%s.%s: %s 는 %s 산업 사실" % (ch, k, i, facts[i]))
                keep.append(i)
            sides[k] = keep
    seen = set()
    for t in themes.get("themes") or []:
        tid = t.get("id")
        if not tid or tid in seen:
            errs.append("테마 id 비었거나 겹침: %s" % tid)
        seen.add(tid)
        if not t.get("name") or not t.get("why") or not t.get("kw") or not t.get("roles"):
            errs.append("테마 %s: 이름·설명·낱말·단계 중 빈 것" % tid)
        for r in t.get("roles") or []:
            if len(r) != 2 or not r[1]:
                errs.append("테마 %s: 단계 형식 [이름, [회사]]" % tid)
                continue
            for c in r[1]:
                if c not in cos:
                    errs.append("테마 %s: 회사 목록에 없는 id %s" % (tid, c))
    return errs, gone


def main(argv):
    drop = "--drop" in argv
    track, themes = load("data/outlook_track.json"), load("data/themes.json")
    errs, gone = check(track, themes, load("data/outlook.json"), fact_chains(), load("config/companies.json"), drop)
    if drop and gone:
        (ROOT / "data/outlook_track.json").write_text(json.dumps(track, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("빠진 사실 id %d개를 지움" % gone)
    for e in errs:
        print("✗", e)
    n = sum(len(v.get("bull", [])) + len(v.get("bear", [])) for v in track["chains"].values())
    print("전망 근거 %d건 · 테마 %d개 · 문제 %d" % (n, len(themes.get("themes") or []), len(errs)))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
