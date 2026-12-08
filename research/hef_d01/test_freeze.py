"""동결 매니페스트 시험: 코드·입력·산출물 중 하나라도 바뀌면 잡아낸다."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import freeze as Z


class TestFreeze(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.code = os.path.join(self.d, "code")
        os.makedirs(os.path.join(self.code, "out"))
        open(os.path.join(self.code, "a.py"), "w").write("print(1)")
        open(os.path.join(self.code, "run.sh"), "w").write("echo")
        open(os.path.join(self.code, "requirements.txt"), "w").write("x==1")
        open(os.path.join(self.code, "out", "skip.py"), "w").write("산출물 폴더는 코드 아님")
        self.inp = os.path.join(self.d, "in")
        os.makedirs(os.path.join(self.inp, "sub"))
        open(os.path.join(self.inp, "x.csv"), "w").write("1")
        open(os.path.join(self.inp, "sub", "y.csv"), "w").write("2")
        self.single = os.path.join(self.d, "fv.json")
        open(self.single, "w").write("{}")
        self.ins = {"l1": self.inp, "fv": self.single}
        self.frozen = Z.create(self.code, self.ins)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_unchanged_matches(self):
        self.assertEqual(Z.diff(self.frozen, self.code, self.ins), [])

    def test_code_scope(self):
        self.assertEqual(sorted(self.frozen["code"]["file_sha256"]), ["a.py", "requirements.txt", "run.sh"])

    def test_code_change_detected(self):
        open(os.path.join(self.code, "a.py"), "w").write("print(2)")
        self.assertEqual(Z.diff(self.frozen, self.code, self.ins), ["code: a.py 변경"])

    def test_new_code_file_detected(self):
        open(os.path.join(self.code, "b.py"), "w").write("")
        self.assertEqual(Z.diff(self.frozen, self.code, self.ins), ["code: b.py 추가"])

    def test_input_change_add_delete_detected(self):
        open(os.path.join(self.inp, "x.csv"), "w").write("9")
        os.remove(os.path.join(self.inp, "sub", "y.csv"))
        open(os.path.join(self.inp, "z.csv"), "w").write("3")
        self.assertEqual(Z.diff(self.frozen, self.code, self.ins),
                         ["input l1: sub/y.csv 삭제", "input l1: x.csv 변경", "input l1: z.csv 추가"])

    def test_single_file_input_change_detected(self):
        open(self.single, "w").write('{"a":1}')
        self.assertEqual(Z.diff(self.frozen, self.code, self.ins), ["input fv: fv.json 변경"])

    def test_missing_input_name_detected(self):
        d = Z.diff(self.frozen, self.code, {"l1": self.inp})
        self.assertTrue(any("fv" in x for x in d))

    def test_symlink_is_hashed_not_followed(self):
        os.symlink(os.path.join(self.inp, "x.csv"), os.path.join(self.inp, "lnk"))
        t = Z.hash_tree(self.inp)
        self.assertTrue(t["lnk"].startswith("symlink:"))

    def test_git_state_clean_and_dirty(self):
        subprocess.run(["git", "-C", self.code, "init", "-q"], check=True)
        subprocess.run(["git", "-C", self.code, "-c", "user.email=a@b", "-c", "user.name=t", "add", "-A"], check=True)
        subprocess.run(["git", "-C", self.code, "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "x"], check=True)
        self.assertTrue(Z.git_state(self.code)["clean"])
        open(os.path.join(self.code, "a.py"), "w").write("changed")
        st = Z.git_state(self.code)
        self.assertFalse(st["clean"])
        self.assertIn(" M a.py", st["dirty_files"])

    def test_verify_outputs(self):
        run = os.path.join(self.d, "run")
        os.makedirs(run)
        open(os.path.join(run, "o.csv"), "w").write("abc")
        json.dump({"output_sha256": {"o.csv": Z.sha_file(os.path.join(run, "o.csv"))}}, open(os.path.join(run, "run_manifest.json"), "w"))
        self.assertEqual(Z.verify_outputs(run), [])
        open(os.path.join(run, "o.csv"), "w").write("abd")
        self.assertEqual(Z.verify_outputs(run), ["o.csv: 해시 불일치"])
        os.remove(os.path.join(run, "o.csv"))
        self.assertEqual(Z.verify_outputs(run), ["o.csv: 없음"])


if __name__ == "__main__":
    unittest.main()
