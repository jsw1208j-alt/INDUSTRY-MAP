"""단독 보도 자동 승격 → data/confirm.json

한 곳만 보도한 사실(status single)은 공급망으로 번지지 않는다. 나중에 확인되면 그때 번지게 한다.
  dart    : 같은 회사·같은 금액(기사 반올림 자리 또는 ±1.5%)의 DART 공급계약이 사실 날짜 2일 전 ~ 7일 뒤에 나왔다
  outlets : 7일 안에 같은 회사·같은 일(문장 비슷하거나 같은 큰 숫자)을 다른 언론 출처로 쓴 사실이 또 실렸다
결과는 data/confirm.json 에만 쓴다 (요약 파일은 Claude 요약 작업만 고친다. 두 작업이 같은 파일을 고치면 충돌한다).
화면(v2.html)과 레이더·조용한 종목·공시보다 먼저(tools/spreadrules.apply_confirms)가 읽어 그 사실을 확인된 것으로 본다.
한 번 승격한 것은 내리지 않는다 (사실이 보관 기간을 넘겨 사라지면 함께 지운다).

  python tools/promote.py
"""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factcheck as F  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/confirm.json"
AFTER_DAYS = 7


def facts_of(*stores):
    seen, out = set(), []
    for st in stores:
        for ch, fs in ((st or {}).get("chains") or {}).items():
            for f in fs:
                if f.get("id") and f["id"] not in seen:
                    seen.add(f["id"])
                    out.append(dict(f, chain=ch))
    return out


def dart_after(f, contracts, tol=0.015, before=2, after=AFTER_DAYS):
    """사실 날짜 before 일 전 ~ after 일 뒤에 나온 같은 회사·같은 금액 공급계약 → (공시일, 접수번호)"""
    day = F.day_of(f)
    amts = F.money_units(f.get("text"))
    if not day or not amts or not F.ORDER_WORDS.search(f.get("text") or ""):
        return None
    cos = set(f.get("companies") or [])
    best = None
    for rcp, r in (contracts or {}).items():
        if r.get("co") not in cos or r.get("kind") != "수주" or not r.get("amt") or not r.get("date"):
            continue
        a = float(r["amt"])
        if not any(abs(a - x) <= max(tol * max(a, x), u) for x, u in amts):
            continue
        gap = (F._d(r["date"]) - F._d(day)).days
        if -before <= gap <= after and (best is None or abs(gap) < abs((F._d(best[0]) - F._d(day)).days)):
            best = (r["date"], rcp)
    return best


def outlets(f):
    return {(s.get("name") or "").strip() for s in f.get("sources") or []} - {""}


def run(facts, contracts, prev, now):
    rows = dict((prev or {}).get("rows") or {})
    live = {f["id"] for f in facts}
    rows = {k: v for k, v in rows.items() if k in live}          # 사라진 사실은 지운다
    singles = [f for f in facts if f.get("status") != "confirmed" and not f.get("dart") and f["id"] not in rows]
    for f in singles:
        m = dart_after(f, contracts)
        if m:
            rows[f["id"]] = {"by": "dart", "rcp": m[1], "date": m[0], "at": now}
            continue
        day = F.day_of(f)
        if not day:
            continue
        mine = outlets(f)
        for g in facts:
            if g["id"] == f["id"] or not (set(f.get("companies") or []) & set(g.get("companies") or [])):
                continue
            gd = F.day_of(g)
            if not gd or abs((F._d(gd) - F._d(day)).days) > AFTER_DAYS:
                continue
            if outlets(g) - mine and F.similar(f.get("text"), g.get("text")):
                rows[f["id"]] = {"by": "outlets", "with": g["id"], "at": now}
                break
    return {"updated": now, "rows": rows}


def main(argv):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    load = lambda p: F.load_json(str(ROOT / p), {}) or {}  # noqa: E731
    facts = facts_of(load("data/digest.json"), load("data/digest_month.json"))
    contracts = dict(load("data/contracts_old.json").get("rows") or {})
    contracts.update(load("data/contracts.json").get("rows") or {})
    out = run(facts, contracts, load("data/confirm.json"), now)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    by = {}
    for v in out["rows"].values():
        by[v["by"]] = by.get(v["by"], 0) + 1
    print("단독 보도 승격: %d건 %s" % (len(out["rows"]), json.dumps(by, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
