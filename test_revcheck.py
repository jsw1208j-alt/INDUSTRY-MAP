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
        """모든 저장 단계가 sync_push(파일별 정책 → --fix → 검사만 → push)를 쓰고, -X theirs 가 없다.
        출시판 빌드 앞에도 고치지 않는 검사가 있다"""
        root = Path(__file__).parent / ".github" / "workflows"
        for wf in sorted(root.glob("*.yml")):
            t = wf.read_text(encoding="utf-8")
            self.assertNotIn("rebase -X theirs", t, wf.name)
            if "git commit" in t and ("collect" in wf.name or "prices" in wf.name or wf.name in ("cards.yml", "cycle.yml", "digest.yml")):
                self.assertIn("python tools/sync_push.py", t, wf.name)
        src = (Path(__file__).parent / "tools" / "sync_push.py").read_text(encoding="utf-8")
        self.assertLess(src.index('revcheck("--fix")'), src.index("if revcheck():"))
        self.assertLess(src.index("if revcheck():"), src.index('git("push"'))
        t = (root / "collect.yml").read_text(encoding="utf-8")
        self.assertLess(t.index("python tools/revcheck.py ||", t.index("Cloudflare")), t.index("node build_public.mjs"))


class CommittedTree(unittest.TestCase):
    """PLN-001 §3.4-1·2: 커밋된 트리 그대로 입력 판이 맞는다 (생성물 갱신 누락을 CI 가 잡게)"""

    def test_tree_consistent(self):
        self.assertEqual(RC.check(), [])

    def test_price_ledgers_in_same_commit(self):
        """가격 파일·가격 기준 원장·시점 가격 원장은 같은 git add (같은 커밋)"""
        t = (Path(__file__).parent / ".github" / "workflows" / "prices.yml").read_text(encoding="utf-8")
        line = [ln for ln in t.splitlines() if "git add data/prices" in ln][0]
        for f in ("data/prices", "data/pit/price_basis.json", "data/pit/price_obs.json"):
            self.assertIn(f, line)


class SyncPush(unittest.TestCase):
    """PLN-001 §3.4-3·5: 동시 실행 모의 (임시 bare 저장소 + 복제 둘), 파일별 정책, 롤백"""

    def setUp(self):
        import subprocess
        import tempfile
        import sync_push as SP
        self.SP = SP
        self.sp = subprocess
        self.t = tempfile.TemporaryDirectory()
        base = Path(self.t.name)
        self.origin, self.a, self.b = base / "origin.git", base / "a", base / "b"
        run = lambda *a, cwd=None: subprocess.run(list(a), cwd=cwd, check=True, capture_output=True, text=True)  # noqa: E731
        self.run = run
        run("git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        run("git", "clone", "-q", str(self.origin), str(self.a))
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            run("git", "config", k, v, cwd=self.a)
        (self.a / "data").mkdir()
        for f in ("weights.json", "deals.json", "x.json"):
            (self.a / "data" / f).write_text("0\n")
        run("git", "add", "-A", cwd=self.a)
        run("git", "commit", "-q", "-m", "init", cwd=self.a)
        run("git", "push", "-q", "origin", "HEAD:main", cwd=self.a)
        run("git", "clone", "-q", str(self.origin), str(self.b))
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            run("git", "config", k, v, cwd=self.b)
        self.calls = []

    def tearDown(self):
        self.t.cleanup()

    def commit(self, repo, f, v):
        (repo / "data" / f).write_text(v)
        self.run("git", "commit", "-qam", f + "=" + v, cwd=repo)

    def remote(self, f):
        return self.run("git", "show", "origin/main:data/" + f, cwd=self.a).stdout if not self.run(
            "git", "fetch", "-q", "origin", cwd=self.a).returncode else None

    def sync(self, repo, rc=0):
        def revcheck(*a):
            self.calls.append(a)
            return rc
        return self.SP.run("main", root=repo, log=lambda *x: None, revcheck=revcheck)

    def test_derived_conflict_takes_remote_then_regenerates(self):
        self.commit(self.a, "weights.json", "A\n")
        self.assertEqual(self.sync(self.a), 0)
        self.commit(self.b, "weights.json", "B\n")                     # 같은 파생 파일을 다른 실행이 고침
        self.commit(self.b, "x.json", "B\n")
        self.assertEqual(self.sync(self.b), 0)
        self.assertEqual(self.remote("weights.json"), "A\n")           # 덮지 않고 원격 판을 받은 뒤 --fix 로 다시 계산
        self.assertEqual(self.remote("x.json"), "B\n")                 # 겹치지 않은 이번 결과는 올라감
        self.assertIn(("--fix",), self.calls)
        self.assertIn((), self.calls)                                   # 게시 직전 검사

    def test_non_derived_conflict_skips(self):
        self.commit(self.a, "deals.json", "A\n")
        self.sync(self.a)
        self.commit(self.b, "deals.json", "B\n")                       # 다시 만들 수 없는 파일 → 어느 쪽도 덮지 않음
        self.assertEqual(self.sync(self.b), 0)
        self.assertEqual(self.remote("deals.json"), "A\n")
        self.assertEqual(self.calls.count(("--fix",)), 1)               # B 는 검사 전에 건너뜀

    def test_publish_gate_blocks(self):
        self.commit(self.a, "x.json", "A\n")
        self.assertEqual(self.sync(self.a, rc=1), 0)                    # --fix 실패 → 올리지 않음
        self.assertEqual(self.remote("x.json"), "0\n")

    def test_rollback(self):
        self.commit(self.a, "x.json", "bad\n")
        self.sync(self.a)
        self.run("git", "revert", "--no-edit", "HEAD", cwd=self.a)      # 문서화한 롤백 절차
        self.sync(self.a)
        self.assertEqual(self.remote("x.json"), "0\n")

    def test_shared_files_have_policy(self):
        """git 이력에서 서로 다른 동시성 그룹 워크플로가 같이 쓴 파일은 모두 정책 표(SHARED)에 있다"""
        import collections
        import subprocess
        root = Path(__file__).parent
        if subprocess.run(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"], capture_output=True,
                          text=True).stdout.strip() == "true":
            self.skipTest("얕은 복제")
        bots = {"news-bot": "collect", "price-bot": "prices", "cards-bot": "cards", "cycle-bot": "cycle",
                "customers-bot": "customers", "backfill-bot": "backfill", "digest-bot": "digest"}
        ws = {}
        for bot, grp in bots.items():
            out = subprocess.run(["git", "-C", str(root), "log", "--all", "--author=" + bot, "--name-only", "--format="],
                                 capture_output=True, text=True).stdout
            ws[grp] = {ln for ln in out.splitlines() if ln.startswith("data/")}
        seen = collections.Counter(f for fs in ws.values() for f in fs)
        shared = {f for f, n in seen.items() if n > 1}
        uncovered = {f for f in shared if f not in self.SP.SHARED and not any(f.startswith(p) for p in self.SP.SHARED if p.endswith("/"))
                     and not f.startswith("data/prices/")}
        self.assertEqual(uncovered, set())

if __name__ == "__main__":
    unittest.main()