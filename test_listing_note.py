"""HEF-T01 PIT-LISTING-UNIVERSE: 성적표의 생존 편향 표시는 측정값(한국·미국 퇴출률, 영향 상한)을 담아야 한다"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import screen_eval as E  # noqa: E402


class ListingNote(unittest.TestCase):
    def test_measured_numbers(self):
        m = E.LISTING_MEASURED
        for part in ("한국 44/1,447", "미국 14/472", "±0.06%p", "부실 9곳", "인수합병"):
            self.assertIn(part, m)

    def test_both_scorecards_use_it(self):
        for f in ("tools/screen_eval.py", "tools/screen_eval_v2.py"):
            self.assertIn("LISTING_MEASURED", (Path(__file__).parent / f).read_text(encoding="utf-8"))
        self.assertNotIn("원천 확보 전)\",", (Path(__file__).parent / "tools/screen_eval.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
