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


class TestResume(unittest.TestCase):
    """재개 조건: 지문 + 비교 성공 + 필수 산출물 존재 + 산출물 해시 (G5A-REAUDIT-FIX-001 의무 3)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.l1 = os.path.join(self.d, "l1")
        os.makedirs(os.path.join(self.l1, "values"))
        open(os.path.join(self.l1, "values", "a.parquet"), "wb").write(b"AAAA")
        self.code = os.path.join(self.d, "code")
        os.makedirs(self.code)
        for f in F.CODE_FILES:
            open(os.path.join(self.code, f), "w").write("v1 " + f)
        self.run = os.path.join(self.d, "run")
        os.makedirs(os.path.join(self.run, "l2_a"))
        for f in F.REQUIRED_L2:
            open(os.path.join(self.run, "l2_a", f), "wb").write(b"L2 " + f.encode())
        for d in F.REQUIRED_L2_DIRS:
            os.makedirs(os.path.join(self.run, "l2_a", d))
            open(os.path.join(self.run, "l2_a", d, "p0.parquet"), "wb").write(b"P " + d.encode())
        h = {"core_long": {"rows": 1, "sha256": "x"}}
        for f in ("hash_a.json", "hash_b.json"):
            json.dump(h, open(os.path.join(self.run, f), "w"))
        json.dump({"identical": True, "datasets": ["core_long"]}, open(os.path.join(self.run, "hash_compare.json"), "w"))
        json.dump(F.compute(self.l1, self.code), open(os.path.join(self.run, "fingerprint.json"), "w"))
        F.record(self.run)

    def tearDown(self):
        shutil.rmtree(self.d)

    def resume(self):
        return F.resume_check(self.l1, self.run, self.code)

    def test_all_good_resumes(self):
        self.assertEqual(self.resume(), (True, []))

    def test_comparison_failure_never_resumes_even_if_file_exists(self):
        json.dump({"identical": False, "datasets": []}, open(os.path.join(self.run, "hash_compare.json"), "w"))
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("비교 실패" in w for w in why))

    def test_hash_a_b_difference_blocks_resume(self):
        json.dump({"core_long": {"rows": 2, "sha256": "y"}}, open(os.path.join(self.run, "hash_b.json"), "w"))
        self.assertFalse(self.resume()[0])

    def test_missing_required_output_blocks_resume(self):
        os.remove(os.path.join(self.run, "l2_a", "scope_switches.parquet"))
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("scope_switches" in w for w in why))

    def test_tampered_output_blocks_resume(self):
        open(os.path.join(self.run, "l2_a", "core_long.parquet"), "wb").write(b"tampered")
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("산출물 해시 불일치" in w and "core_long" in w for w in why))

    def test_outputs_never_recorded_blocks_resume(self):
        fp = json.load(open(os.path.join(self.run, "fingerprint.json")))
        fp.pop("outputs")
        json.dump(fp, open(os.path.join(self.run, "fingerprint.json"), "w"))
        self.assertIn("산출물 해시 기록 없음", self.resume()[1])

    def test_record_refuses_when_comparison_failed(self):
        json.dump({"identical": False}, open(os.path.join(self.run, "hash_compare.json"), "w"))
        with self.assertRaises(SystemExit):
            F.record(self.run)

    def test_input_change_blocks_resume(self):
        open(os.path.join(self.l1, "values", "a.parquet"), "wb").write(b"AAAB")
        self.assertFalse(self.resume()[0])

    # ---- CLOSEOUT-002 의무 5: 실제 사용하는 전체 입력·L2 산출물
    def test_l1_rows_or_quarantine_change_blocks_resume(self):
        for sub in ("rows", "quarantine"):
            os.makedirs(os.path.join(self.l1, sub), exist_ok=True)
            open(os.path.join(self.l1, sub, "r.parquet"), "wb").write(b"R")
            ok, why = self.resume()
            self.assertFalse(ok, sub)
            self.assertIn("입력 데이터 해시 불일치", why)
            os.remove(os.path.join(self.l1, sub, "r.parquet"))

    def test_tampered_partition_file_blocks_resume(self):
        open(os.path.join(self.run, "l2_a", "values", "p0.parquet"), "wb").write(b"tampered")
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("해시 불일치" in w and "values" in w for w in why), why)

    def test_extra_or_missing_l2_file_blocks_resume(self):
        open(os.path.join(self.run, "l2_a", "values", "p1.parquet"), "wb").write(b"new")
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("기록에 없는 산출물" in w for w in why), why)
        os.remove(os.path.join(self.run, "l2_a", "values", "p1.parquet"))
        os.remove(os.path.join(self.run, "l2_a", "l2_core_wide.parquet"))
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("l2_core_wide" in w for w in why), why)

    def test_required_partition_dir_must_exist(self):
        shutil.rmtree(os.path.join(self.run, "l2_a", "revenue_composite"))
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("revenue_composite" in w for w in why), why)

    def test_old_narrow_record_does_not_resume(self):
        fp = json.load(open(os.path.join(self.run, "fingerprint.json")))
        fp["outputs"] = {k: v for k, v in fp["outputs"].items() if os.sep + "values" not in k}
        json.dump(fp, open(os.path.join(self.run, "fingerprint.json"), "w"))
        self.assertFalse(self.resume()[0])

    def test_imported_module_change_blocks_resume(self):
        # build_l2.py 가 import 하는 로컬 모듈도 코드 지문에 들어간다
        open(os.path.join(self.code, "build_l2.py"), "w").write("import helper_mod\n")
        open(os.path.join(self.code, "helper_mod.py"), "w").write("X = 1\n")
        json.dump(F.compute(self.l1, self.code), open(os.path.join(self.run, "fingerprint.json"), "w"))
        F.record(self.run)
        self.assertTrue(self.resume()[0])
        self.assertIn("helper_mod.py", F.code_files(self.code))
        open(os.path.join(self.code, "helper_mod.py"), "w").write("X = 2\n")
        ok, why = self.resume()
        self.assertFalse(ok)
        self.assertTrue(any("helper_mod.py" in w for w in why), why)


if __name__ == "__main__":
    unittest.main()
