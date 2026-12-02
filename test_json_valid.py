"""저장소의 모든 JSON 이 제대로 읽히는지 본다 — 인터넷 없이 돈다

깨진 JSON 하나는 화면에서 조용히 빈칸이 되거나(v2.html 의 opt()), 도구가 빈 값으로 바꿔 계속하게 만든다.
2026-11-26 config/edge_review.json 이 두 덩어리로 붙어 승인 41줄이 무시됐는데 시험 459개가 모두 통과했다
(실사 보고서 F-01). 그래서 파일 내용 자체를 한 번 다 읽어 본다.

  python -m unittest test_json_valid.py
"""
import json
import os
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
SKIP_DIRS = {".git", "node_modules", "public", "work", "__pycache__"}
EXTS = (".json", ".webmanifest")


def json_files():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(EXTS):
                yield os.path.join(base, f)


def broken():
    out = []
    for p in json_files():
        try:
            with open(p, encoding="utf-8") as f:
                json.load(f)
        except (ValueError, UnicodeDecodeError) as e:
            out.append("%s: %s" % (os.path.relpath(p, ROOT), e))
    return out


class AllJson(unittest.TestCase):
    def test_every_json_parses(self):
        bad = broken()
        self.assertEqual(bad, [], "깨진 JSON:\n" + "\n".join(bad))

    def test_found_files(self):
        self.assertGreater(sum(1 for _ in json_files()), 100)


if __name__ == "__main__":
    unittest.main()
