"""입력 판 맞추기 시험 (HEF-T01 F-006, T02 INT-007) — 인터넷 없이 돈다

  두 워크플로가 다른 순서로 끝나 contracts·weights 판이 섞이면 revcheck 가 찾아내고,
  같은 입력이면 통과한다. (--fix 의 다시 계산은 실제 스크립트라 여기서는 판정만 본다)

  python -m unittest test_revcheck.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import revcheck as RC  # noqa: E402


class RevCheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="rev_"))
        for _, ins, _ in RC.GROUPS:
            for r in ins:
                p = self.root / r
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.exists():
                    p.write_text(json.dumps({"rows": {"x": 1}, "f": r}), encoding="utf-8")
        self.stamp()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def stamp(self):
        """생산자 흉내: weights → edge_evidence 순서로 같은 입력 판을 기록"""
        for out, ins, _ in RC.GROUPS:
            (self.root / out).write_text(json.dumps({"inputs": RC.inputs_of(ins, self.root)}), encoding="utf-8")

    def test_consistent(self):
        self.assertEqual(RC.check(self.root), [])

    def test_mixed_contracts_revision_detected(self):
        # 다른 실행의 contracts.json 이 rebase 로 들어옴 (weights 는 이번 실행 것)
        (self.root / "data/contracts.json").write_text(json.dumps({"rows": {"y": 2}}), encoding="utf-8")
        bad = dict(RC.check(self.root))
        self.assertIn("data/weights.json", bad)
        self.assertEqual(bad["data/weights.json"], ["data/contracts.json"])

    def test_weights_newer_than_evidence_detected(self):
        (self.root / "data/weights.json").write_text(json.dumps({"inputs": RC.inputs_of(RC.GROUPS[0][1], self.root), "v": 2}),
                                                     encoding="utf-8")
        bad = dict(RC.check(self.root))
        self.assertEqual(list(bad), ["data/edge_evidence.json"])

    def test_missing_inputs_is_mismatch(self):
        (self.root / "data/weights.json").write_text("{}", encoding="utf-8")
        self.assertIn("data/weights.json", dict(RC.check(self.root)))

    def test_order_independent(self):
        # 두 실행이 어느 순서로 끝나든, 마지막에 다시 계산(=stamp)하면 같은 판 묶음
        (self.root / "data/deals.json").write_text("{\"rows\":[1]}", encoding="utf-8")
        self.assertTrue(RC.check(self.root))
        self.stamp()
        self.assertEqual(RC.check(self.root), [])


if __name__ == "__main__":
    unittest.main()
