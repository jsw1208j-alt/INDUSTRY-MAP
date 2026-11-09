"""data/brief.json(산업별 핵심 흐름) 검사.

한 줄 요약(line)과 요점(points)에 나오는 숫자는 모두 같은 산업의 검증된 사실
(data/digest.json + data/digest_month.json)에 있어야 한다. 통과하면 updated 를 지금으로 바꾼다.
사용: python tools/brief_check.py [--touch]
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from digest import nums  # noqa: E402


def main():
    brief = json.loads((ROOT / "data/brief.json").read_text(encoding="utf-8"))
    pools = {}
    for name in ("data/digest.json", "data/digest_month.json"):
        p = ROOT / name
        if p.exists():
            for ch, facts in json.loads(p.read_text(encoding="utf-8")).get("chains", {}).items():
                pools.setdefault(ch, []).extend(f["text"] for f in facts)
    bad = 0
    for ch, v in brief["chains"].items():
        have = nums(" ".join(pools.get(ch, [])))
        if not have and (v.get("points") or v.get("line")):
            print("✗", ch, "사실이 하나도 없는데 요약이 있음"); bad += 1; continue
        for t in [v.get("line", "")] + v.get("points", []):
            miss = [n for n in nums(t) if n not in have]
            if miss:
                bad += 1
                print("✗", ch, "사실에 없는 숫자", miss, "|", t[:60])
    if bad:
        sys.exit(1)
    if "--touch" in sys.argv:
        brief["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        (ROOT / "data/brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=1), encoding="utf-8")
    print("통과", len(brief["chains"]), "개 산업")


if __name__ == "__main__":
    main()
