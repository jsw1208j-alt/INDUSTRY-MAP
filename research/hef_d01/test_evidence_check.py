"""커밋·산출물 일치 증명 시험 (임시 git 저장소)."""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import evidence_check as E


def sh(*a, cwd):
    subprocess.run(a, cwd=cwd, check=True, capture_output=True)


class TestEvidence(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(self.repo, "out"))
        w = lambda n, t: open(os.path.join(self.repo, n), "w").write(t)
        w("regen_g5a.sh", 'python3 "$CODE/a.py"\n')
        w("a.py", "import b\n")
        w("b.py", "x=1\n")
        w("requirements_pinned.txt", "p==1\n")
        w("tool.py", "y=1\n")
        w("out/r.csv", "1")
        sh("git", "init", "-q", cwd=self.repo)
        self.commit("c0")
        self.run_dir = os.path.join(self.d, "run")
        os.makedirs(self.run_dir)
        open(os.path.join(self.run_dir, "o.txt"), "w").write("abc")
        for f in E.RUN_REQUIRED:
            if f != "run_manifest.json":
                open(os.path.join(self.run_dir, f), "w").write("MATCH\n" if f.endswith(".log") else '{"identical": true}')
        self.head0 = E.git("rev-parse", "HEAD", cwd=self.repo).strip()
        self.manifest(self.head0, True)

    def tearDown(self):
        shutil.rmtree(self.d)

    def commit(self, msg):
        sh("git", "add", "-A", cwd=self.repo)
        sh("git", "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", msg, cwd=self.repo)

    def manifest(self, head, clean):
        json.dump({"code_head": head, "git_clean": clean, "output_sha256": {"o.txt": hashlib.sha256(b"abc").hexdigest()}},
                  open(os.path.join(self.run_dir, "run_manifest.json"), "w"))

    def res(self, **k):
        return {r[0][:1]: r[1] for r in E.check(self.run_dir, code_dir=self.repo, **k)}

    def test_regen_closure_includes_imports(self):
        self.assertEqual(E.regen_executed(self.repo), {"a.py", "b.py", "requirements_pinned.txt", "regen_g5a.sh"})

    def test_tool_and_out_changes_allowed(self):
        open(os.path.join(self.repo, "tool.py"), "w").write("y=2\n")
        open(os.path.join(self.repo, "out/r.csv"), "w").write("2")
        self.commit("c1")
        self.assertTrue(all(self.res().values()))

    def test_changed_executed_import_is_caught(self):
        open(os.path.join(self.repo, "b.py"), "w").write("x=2\n")      # a.py 가 import 하는 모듈
        self.commit("c1")
        self.assertFalse(self.res()["2"])

    def test_dirty_tree_is_caught(self):
        open(os.path.join(self.repo, "tool.py"), "w").write("z=3\n")
        self.assertFalse(self.res()["1"])

    def test_dirty_run_is_caught(self):
        self.manifest(self.head0, False)
        self.assertFalse(self.res()["2"])

    def test_tampered_output_is_caught(self):
        open(os.path.join(self.run_dir, "o.txt"), "w").write("abd")
        self.assertFalse(self.res()["3"])

    def test_post_manifest_requires_only_out_changes_after(self):
        pm = os.path.join(self.d, "post.json")
        json.dump({"code_head": self.head0, "git_clean": True}, open(pm, "w"))
        open(os.path.join(self.repo, "out/r.csv"), "w").write("9")
        self.commit("c1")
        self.assertTrue(self.res(post=pm)["5"])
        open(os.path.join(self.repo, "tool.py"), "w").write("y=7\n")
        self.commit("c2")
        self.assertFalse(self.res(post=pm)["5"])

    # ---- CLOSEOUT-002 의무 6
    def pub(self, *names):
        p = os.path.join(self.d, "pub")
        shutil.rmtree(p, ignore_errors=True)
        os.makedirs(p)
        for n in names:
            shutil.copy(os.path.join(self.run_dir, n), p)
        return p

    def r4(self, spec, **k):
        return [x for x in E.check(self.run_dir, published=[spec], code_dir=self.repo, **k) if x[0].startswith("4")][0]

    def test_orphan_published_file_fails(self):
        p = self.pub("o.txt")
        self.assertTrue(self.r4(f"{p}:.")[1])
        open(os.path.join(p, "extra.csv"), "w").write("x")     # 실행 원본에 없는 파일
        ok, note = self.r4(f"{p}:.")[1:]
        self.assertFalse(ok)
        self.assertIn("extra.csv", note)

    def test_missing_required_published_file_fails(self):
        p = self.pub("o.txt")
        self.assertFalse(self.r4(f"{p}:.:run")[1])            # RUN_REQUIRED 를 공개하지 않음
        p = self.pub("o.txt", *E.RUN_REQUIRED)
        self.assertTrue(self.r4(f"{p}:.:run")[1])
        os.remove(os.path.join(p, "fingerprint.json"))
        ok, note = self.r4(f"{p}:.:run")[1:]
        self.assertFalse(ok)
        self.assertIn("fingerprint.json", note)
        p = self.pub("o.txt")
        self.assertFalse(self.r4(f"{p}:.:*.json")[1])           # 글롭 필수 집합

    def test_missing_or_failed_required_evidence_fails(self):
        self.assertTrue(self.res()["6"])
        open(os.path.join(self.run_dir, "freeze_verify.log"), "w").write("MISMATCH\n")
        self.assertFalse(self.res()["6"])
        open(os.path.join(self.run_dir, "freeze_verify.log"), "w").write("MATCH\n")
        os.remove(os.path.join(self.run_dir, "output_verify.log"))
        self.assertFalse(self.res()["6"])

    def test_post_outputs_tampered_or_missing_fail(self):
        post = os.path.join(self.run_dir, "post")
        os.makedirs(post)
        for f in E.POST_REQUIRED:
            if f != "post_manifest.json":
                open(os.path.join(post, f), "w").write("MATCH\n")
        h = lambda f: hashlib.sha256(open(os.path.join(post, f), "rb").read()).hexdigest()
        pm = os.path.join(post, "post_manifest.json")
        json.dump({"code_head": self.head0, "git_clean": True, "leak_check_exit_code": 0,
                   "output_sha256": {f: h(f) for f in E.POST_REQUIRED if f != "post_manifest.json"}}, open(pm, "w"))
        r = self.res(post=pm)
        self.assertTrue(r["6"] and r["7"], r)
        open(os.path.join(post, "holding_revenue_reconciliation.csv"), "w").write("tampered")
        self.assertFalse(self.res(post=pm)["7"])
        os.remove(os.path.join(post, "holding_revenue_reconciliation.csv"))
        r = self.res(post=pm)
        self.assertFalse(r["6"] or r["7"])
        p = self.pub()
        shutil.rmtree(p)
        shutil.copytree(post, p)
        self.assertFalse(self.r4(f"{p}:post:post", post=pm)[1])   # 원본에 없는 파일·필수 누락

    def test_published_copy_must_match_run_output(self):
        pub = os.path.join(self.d, "pub")
        os.makedirs(pub)
        shutil.copy(os.path.join(self.run_dir, "o.txt"), pub)
        r = E.check(self.run_dir, published=[f"{pub}:."], code_dir=self.repo)
        self.assertTrue([x for x in r if x[0].startswith("4")][0][1])
        open(os.path.join(pub, "o.txt"), "w").write("zzz")
        r = E.check(self.run_dir, published=[f"{pub}:."], code_dir=self.repo)
        self.assertFalse([x for x in r if x[0].startswith("4")][0][1])


if __name__ == "__main__":
    unittest.main()
