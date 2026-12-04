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
                p = self.root / r.partition("#")[0]
                p.parent.mkdir(parents=True, exist_ok=True)
                if not p.exists():
                    body = {"names": {"a": ["A"]}, "edges": [["a", "b", "x", [], {}]]} if "graph" in r else {"rows": {"x": 1}, "f": r}
                    p.write_text(json.dumps(body), encoding="utf-8")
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



class RevCheckGraph(RevCheck):
    """HEF-T01 F-006 보완: 그래프·회사·별칭도 입력, 기각 표시는 순환이 생기지 않게 제외, 게시 직전 검사"""

    def edit_graph(self, fn):
        p = self.root / "data/graph.json"
        g = json.loads(p.read_text(encoding="utf-8"))
        fn(g)
        p.write_text(json.dumps(g), encoding="utf-8")

    def test_rejection_flag_does_not_invalidate(self):
        """edge_evidence 가 그래프에 기각 표시를 써도 weights 판은 그대로 (순환 없음)"""
        self.edit_graph(lambda g: g["edges"][0][4].update(rej="2026-12-04"))
        self.assertEqual(RC.check(self.root), [])

    def test_graph_relation_change_detected(self):
        self.edit_graph(lambda g: g["edges"].append(["a", "c", "y", [], {}]))
        bad = dict(RC.check(self.root))
        self.assertIn("data/graph.json#base", bad["data/weights.json"])
        self.assertIn("data/graph.json#base", bad["data/edge_evidence.json"])

    def test_companies_and_alias_change_detected(self):
        for rel in ("config/companies.json", "config/party_alias.json"):
            self.setUp()
            (self.root / rel).write_text(json.dumps({"changed": rel}), encoding="utf-8")
            self.assertIn(rel, dict(RC.check(self.root)).get("data/weights.json", []), rel)

    def test_acyclic(self):
        self.assertTrue(RC.acyclic())
        full = [(o, [i.replace("data/graph.json#base", "data/graph.json") for i in ins], c) for o, ins, c in RC.GROUPS]
        self.assertFalse(RC.acyclic(full))                  # 기각 표시까지 해시하면 weights→edge_evidence→graph→weights

    def test_workflows_gate_before_publish(self):
        """게시 직전(push 바로 앞)과 출시판 빌드 앞에 고치지 않는 검사(revcheck, --fix 없이)가 있다"""
        root = Path(__file__).parent / ".github" / "workflows"
        for wf in ("collect.yml", "prices.yml"):
            t = (root / wf).read_text(encoding="utf-8")
            i_push = t.index("git push", t.index("revcheck.py --fix"))
            self.assertIn("python tools/revcheck.py ||", t[t.index("revcheck.py --fix"):i_push], wf)
        t = (root / "collect.yml").read_text(encoding="utf-8")
        self.assertLess(t.index("python tools/revcheck.py ||", t.index("Cloudflare")), t.index("node build_public.mjs"))


if __name__ == "__main__":
    unittest.main()