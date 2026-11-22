"""실적 성적표(data/earnings.json)·핵심 숫자(data/metrics.json) 검사.
값에 나오는 숫자는 같은 산업(성적표는 전체)의 검증된 사실 문장이나, 그 행에 붙인 근거(ev)에 있어야 한다.
--build 를 주면 work/insights_src.py 로 두 파일을 만든 뒤 검사한다.
"""
import datetime as dt, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from digest import nums as _nums  # noqa
def nums(s): return set(_nums(s))

def pools():
    by = {}
    for n in ("data/digest.json", "data/digest_month.json"):
        p = ROOT / n
        if p.exists():
            for ch, fs in json.loads(p.read_text(encoding="utf-8"))["chains"].items():
                by.setdefault(ch, []).extend(f["text"] for f in fs)
    return by

def main():
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    if "--build" in sys.argv:
        ns = {}; exec((ROOT / "work/insights_src.py").read_text(encoding="utf-8"), ns)
        (ROOT / "data/earnings.json").write_text(json.dumps({"updated": now, "quarter": "2026년 3분기", "rows": ns["E"],
            "calendar": [dict(date=a, what=b, id=c, chain=d) for a, b, c, d in ns["CAL"]], "calendar_ev": ns["CAL_EV"]}, ensure_ascii=False, indent=1), encoding="utf-8")
        sys.path.insert(0, str(ROOT / "tools"))
        import metric_parse  # noqa: E402  (값 글자를 숫자·단위·기간 칸으로 나눠 x 에 붙인다)
        mstore = {"updated": now, "chains": ns["M"]}
        metric_parse.stamp(mstore)
        (ROOT / "data/metrics.json").write_text(json.dumps(mstore, ensure_ascii=False, indent=1), encoding="utf-8")
    by = pools(); allnums = nums(" ".join(t for l in by.values() for t in l))
    bad = 0
    ea = json.loads((ROOT / "data/earnings.json").read_text(encoding="utf-8"))
    for r in ea["rows"]:
        have = allnums | nums(r.get("ev", ""))
        for k in ("rev", "op", "chg", "est", "surprise", "note"):
            miss = [n for n in nums(r.get(k, "")) if n not in have]
            if miss: bad += 1; print("✗ 성적표", r["name"], k, miss)
    have_cal = allnums | nums(ea.get("calendar_ev", ""))
    for c in ea["calendar"]:
        miss = [n for n in nums(c["what"]) if n not in have_cal]
        if miss: bad += 1; print("✗ 일정", c["what"], miss)
    me = json.loads((ROOT / "data/metrics.json").read_text(encoding="utf-8"))
    for ch, tiles in me["chains"].items():
        have = nums(" ".join(by.get(ch, [])))
        for t in tiles:
            if not isinstance(t.get("x"), dict) or not t["x"].get("kind"):
                bad += 1; print("✗ 칸 안 나눔(python tools/metric_parse.py)", ch, t["k"])
            vals = [t["v"], t.get("d", "")] + [x[1] for x in t.get("series", [])]
            for v in vals:
                miss = [n for n in nums(v) if n not in have]
                if miss: bad += 1; print("✗ 숫자", ch, t["k"], miss)
    if bad: sys.exit(1)
    print("통과: 성적표", len(ea["rows"]), "· 일정", len(ea["calendar"]), "· 핵심 숫자", sum(len(v) for v in me["chains"].values()))

if __name__ == "__main__":
    main()
