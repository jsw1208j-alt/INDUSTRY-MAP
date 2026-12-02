"""map2.html 생성기 시험 (HEF-T01 F-010) — 인터넷 없이 돈다

  tools/make_map2.py 로 map.html 에서 다시 만든 map2.html 이 저장소의 map2.html 과 바이트까지 같아야 한다.
  (예전에는 map2.html 의 iframe 처리(.embed)를 손으로 고쳐서 생성기를 돌리면 그 수정이 사라졌다)

  python -m unittest test_make_map2.py
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))


class MakeMap2(unittest.TestCase):
    def test_generated_equals_committed(self):
        tmp = tempfile.mkdtemp(prefix="map2_")
        try:
            os.makedirs(os.path.join(tmp, "tools"))
            shutil.copy(os.path.join(ROOT, "map.html"), tmp)
            shutil.copy(os.path.join(ROOT, "tools", "make_map2.py"), os.path.join(tmp, "tools"))
            r = subprocess.run([sys.executable, "tools/make_map2.py"], cwd=tmp, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            h = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
            self.assertEqual(h(os.path.join(tmp, "map2.html")), h(os.path.join(ROOT, "map2.html")),
                             "map2.html 을 손으로 고쳤거나 생성기가 바뀌었다 — tools/make_map2.py 에 반영하고 다시 만들 것")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_embed_rules_in_generator(self):
        src = open(os.path.join(ROOT, "tools", "make_map2.py"), encoding="utf-8").read()
        for s in ('.embed .hmark i', '.embed body::before', '.embed .bar { top: 0; }', 'textContent = "처음"'):
            self.assertIn(s, src)


if __name__ == "__main__":
    unittest.main()
