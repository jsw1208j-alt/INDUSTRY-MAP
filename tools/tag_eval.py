"""종목 태그 정확도 → data/tag_eval.json

config/tag_gold.json(사람이 확인한 제목 200건)에 지금의 태그 규칙(collect.Tagger)을 돌려
  정밀도(precision): 붙인 태그 가운데 맞은 비율 — 낮으면 엉뚱한 회사에 기사가 붙는다
  재현율(recall)   : 붙어야 할 태그 가운데 붙인 비율 — 낮으면 기사가 회사 화면에서 빠진다
를 잰다. 틀린 것(잘못 붙음·놓침)을 같이 남겨 별칭(config/companies.json·overrides.json)을 고칠 때 본다.

  python tools/tag_eval.py            # 결과 저장 + 요약
  python tools/tag_eval.py -v         # 틀린 제목까지 출력
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import collect as CL  # noqa: E402


def evaluate(rows, tagger):
    tp = fp = fn = 0
    wrong, miss = [], []
    for r in rows:
        got, gold = set(tagger.tag(r["t"])), set(r.get("gold") or [])
        tp += len(got & gold)
        fp += len(got - gold)
        fn += len(gold - got)
        if got - gold:
            wrong.append({"t": r["t"], "ids": sorted(got - gold)})
        if gold - got:
            miss.append({"t": r["t"], "ids": sorted(gold - got)})
    p = tp / (tp + fp) if tp + fp else 1.0
    rc = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * p * rc / (p + rc) if p + rc else 0.0
    return {"n": len(rows), "tp": tp, "fp": fp, "fn": fn, "precision": round(p, 4), "recall": round(rc, 4), "f1": round(f1, 4),
            "wrong": wrong, "miss": miss}


def main(argv):
    gold = json.loads((ROOT / "config/tag_gold.json").read_text(encoding="utf-8"))
    companies = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
    res = evaluate(gold["rows"], CL.Tagger(companies))
    res["gold_version"] = gold.get("version")
    res["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (ROOT / "data/tag_eval.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("종목 태그: 제목 %d건 · 정밀도 %.1f%% · 재현율 %.1f%% · F1 %.3f (맞음 %d · 잘못 붙음 %d · 놓침 %d)"
          % (res["n"], res["precision"] * 100, res["recall"] * 100, res["f1"], res["tp"], res["fp"], res["fn"]))
    if "-v" in argv:
        for w in res["wrong"]:
            print("  잘못 붙음", w["ids"], w["t"])
        for m in res["miss"]:
            print("  놓침    ", m["ids"], m["t"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
