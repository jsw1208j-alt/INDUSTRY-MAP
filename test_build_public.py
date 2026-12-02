"""출시판 빌드(build_public.mjs) 시험 — 인터넷 없이 돈다 (HEF-T01 F-001)

  카드 sources[] 의 구글 뉴스 출처 → 출시판 복사본에서만 빠지고 src 참조도 빠진다, 빌드 성공
  카드 본문·다른 파일에 구글 뉴스 링크 → 2차 검사에서 빌드 실패 (exit 1)
  출처를 뺄 게 없는 카드 → 원본 바이트 그대로

  python -m unittest test_build_public.py
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
GN = "https://news.google.com/rss/articles/CBMiTEST?oc=5"
OK_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20250101000001"


def card(cid, url=OK_URL, extra=None):
    c = {
        "id": cid,
        "sources": [
            {"id": "dart-1", "title": "공시", "publisher": "DART", "url": OK_URL},
            {"id": "news-1", "title": "보도", "publisher": "언론사", "url": url},
        ],
        "whatif": [{"k": "a", "t": "만약", "src": ["dart-1", "news-1"]}],
        "callout": {"title": "t", "text": "x", "src": "news-1"},
    }
    if extra:
        c.update(extra)
    return c


@unittest.skipUnless(NODE, "node 가 없으면 건너뜀")
class BuildPublicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pub_")
        shutil.copy(os.path.join(ROOT, "build_public.mjs"), self.tmp)
        for rel in ["index.html", "map.html", "company.html", "newsfilter.js"]:
            self.write(rel, "<!-- stub -->")
        for rel in ["config/chains.json", "config/companies.json", "config/sources.json", "data/outlook.json"]:
            self.write(rel, "{}")
        os.makedirs(os.path.join(self.tmp, "data/cards"), exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def build(self):
        return subprocess.run([NODE, "build_public.mjs"], cwd=self.tmp, capture_output=True, text=True, timeout=120)

    def out(self, rel):
        with open(os.path.join(self.tmp, "public", rel), encoding="utf-8") as f:
            return f.read()

    def test_google_source_stripped_from_public_card(self):
        self.write("data/cards/gn.json", json.dumps(card("gn", GN), ensure_ascii=False))
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stderr)
        c = json.loads(self.out("data/cards/gn.json"))
        self.assertNotIn("news.google.com", self.out("data/cards/gn.json"))
        self.assertEqual([s["id"] for s in c["sources"]], ["dart-1"])
        self.assertEqual(c["whatif"][0]["src"], ["dart-1"])      # 빠진 출처를 가리키던 참조도 빠짐
        self.assertNotIn("src", c["callout"])                      # 문자열 하나짜리 src 도
        self.assertIn("gn.json (news-1)", r.stdout)
        # 개인판 원본 카드는 그대로
        with open(os.path.join(self.tmp, "data/cards/gn.json"), encoding="utf-8") as f:
            self.assertIn("news.google.com", f.read())

    def test_clean_card_is_byte_identical(self):
        raw = json.dumps(card("ok"), ensure_ascii=False, indent=1)
        self.write("data/cards/ok.json", raw)
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out("data/cards/ok.json"), raw)

    def test_google_link_in_card_text_still_fails(self):
        self.write("data/cards/bad.json", json.dumps(card("bad", extra={"note": "원문 " + GN}), ensure_ascii=False))
        r = self.build()
        self.assertEqual(r.returncode, 1)
        self.assertIn("news.google.com", r.stderr)

    def test_google_link_in_other_public_file_still_fails(self):
        self.write("data/outlook.json", json.dumps({"u": GN}))
        r = self.build()
        self.assertEqual(r.returncode, 1)
        self.assertIn("data/outlook.json", r.stderr)

    def test_personal_files_still_forbidden(self):
        # v2.html·map2.html 은 구글 뉴스 요약을 담아 출시판 금지 목록에 있다 (F-002 는 별도 결정 사항)
        with open(os.path.join(self.tmp, "build_public.mjs"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"v2.html", "map2.html"]', src)

    def test_broken_card_json_fails(self):
        self.write("data/cards/broken.json", "{not json")
        r = self.build()
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken.json", r.stderr)


if __name__ == "__main__":
    unittest.main()
