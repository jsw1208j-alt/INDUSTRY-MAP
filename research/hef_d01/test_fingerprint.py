"""재생성 체크포인트 지문 시험: 입력 데이터·코드가 하나라도 바뀌면 재개하지 않는다."""
import json
import os
import shutil
import tempfile
import unittest

import fingerprint as F


class TestFingerprint(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.l1 = os.path.join(self.d, "l1")
        os.makedirs(os.path.join(self.l1, "values"))
        self.code = os.path.join(self.d, "code")
        os.makedirs(self.code)
        for f in F.CODE_FILES:
            open(os.path.join(self.code, f), "w").write("v1 " + f)
        open(os.path.join(self.l1, "values", "a.parquet"), "wb").write(b"AAAA")
        open(os.path.join(self.l1, "values", "b.parquet"), "wb").write(b"BBBB")
        self.fp = os.path.join(self.d, "fp.json")
        json.dump(F.compute(self.l1, self.code), open(self.fp, "w"))

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_same_inputs_match(self):
        self.assertEqual(F.check(self.l1, self.fp, self.code), (True, []))

    def test_same_size_different_content_detected(self):
        open(os.path.join(self.l1, "values", "a.parquet"), "wb").write(b"AAAB")      # 크기 같고 내용만 다름
        ok, why = F.check(self.l1, self.fp, self.code)
        self.assertFalse(ok)
        self.assertIn("입력 데이터 해시 불일치", why)

    def test_added_or_removed_input_file_detected(self):
        open(os.path.join(self.l1, "values", "c.parquet"), "wb").write(b"C")
        self.assertFalse(F.check(self.l1, self.fp, self.code)[0])
        os.remove(os.path.join(self.l1, "values", "c.parquet"))
        os.remove(os.path.join(self.l1, "values", "b.parquet"))
        self.assertFalse(F.check(self.l1, self.fp, self.code)[0])

    def test_code_change_detected_with_file_name(self):
        open(os.path.join(self.code, "build_l2.py"), "w").write("changed")
        ok, why = F.check(self.l1, self.fp, self.code)
        self.assertFalse(ok)
        self.assertTrue(any("build_l2.py" in w for w in why))

    def test_missing_fingerprint_never_resumes(self):
        self.assertEqual(F.check(self.l1, os.path.join(self.d, "none.json"), self.code), (False, ["지문 없음"]))

    def test_file_order_and_mtime_do_not_matter(self):
        h1 = F.input_hash(self.l1)
        os.utime(os.path.join(self.l1, "values", "a.parquet"), (1, 1))
        self.assertEqual(F.input_hash(self.l1), h1)


if __name__ == "__main__":
    unittest.main()
