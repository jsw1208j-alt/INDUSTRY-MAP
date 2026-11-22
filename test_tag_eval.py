"""종목 태그 정확도가 정답지(config/tag_gold.json)에서 떨어지지 않는지 본다. 인터넷 없이 돈다.

별칭이나 태그 규칙(collect.Tagger)을 바꾼 뒤 python -m unittest test_tag_eval.py
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import collect as CL  # noqa: E402
import tag_eval as TE  # noqa: E402

FLOOR = 0.95     # 2026-11-22: 정밀도 98.8% · 재현율 98.8% (규칙을 이 정답지로 맞췄으니 새 제목에서는 이보다 낮을 수 있다)


class Gold(unittest.TestCase):
    def test_floor(self):
        gold = json.loads((ROOT / "config/tag_gold.json").read_text(encoding="utf-8"))
        cos = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
        r = TE.evaluate(gold["rows"], CL.Tagger(cos))
        self.assertGreaterEqual(r["precision"], FLOOR, r["wrong"][:5])
        self.assertGreaterEqual(r["recall"], FLOOR, r["miss"][:5])

    def test_gold_ids_exist(self):
        gold = json.loads((ROOT / "config/tag_gold.json").read_text(encoding="utf-8"))
        cos = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
        self.assertEqual([i for r in gold["rows"] for i in r["gold"] if i not in cos], [])


if __name__ == "__main__":
    unittest.main()
