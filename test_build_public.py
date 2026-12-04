"""출시판 빌드(build_public.mjs) 시험 — 인터넷 없이 돈다 (HEF-T01 F-001)

  카드 sources[] 의 구글 뉴스 출처 → 출시판 복사본에서만 빠지고 src 참조도 빠진다, 빌드 성공
  모든 공개 JSON 의 구글 뉴스 출처(값 전체가 주소인 칸) → 빠짐 (F-002, 개인판 2 포함)
  문장 안에 섞인 구글 뉴스 주소 → 2차 검사에서 빌드 실패 (exit 1)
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
        lists = subprocess.run([NODE, "-e", "import('./build_public.mjs').then(m => console.log(JSON.stringify({f: m.FILES, d: m.DIRS.map(x => x[0])})))"],
                               cwd=self.tmp, capture_output=True, text=True, timeout=60)
        L = json.loads(lists.stdout)
        for rel in L["f"]:
            self.write(rel, "{}" if rel.endswith(".json") else "<!-- stub -->")
        for d in L["d"]:
            os.makedirs(os.path.join(self.tmp, d), exist_ok=True)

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
        self.assertIn("data/cards/gn.json 1건", r.stdout)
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

    def test_google_link_inside_sentence_still_fails(self):
        # 값 전체가 주소가 아니라 문장 안에 섞인 주소는 지우지 않고 멈춘다
        self.write("data/outlook.json", json.dumps({"t": "자세히는 " + GN + " 참고"}, ensure_ascii=False))
        r = self.build()
        self.assertEqual(r.returncode, 1)
        self.assertIn("data/outlook.json", r.stderr)

    def test_digest_sources_stripped_facts_kept(self):
        """F-002: 사실 요약의 구글 뉴스 출처는 빠지고 사실 문장·다른 출처는 남는다"""
        dm = {"updated": "x", "chains": {"hbm": [
            {"id": "f1", "fact": "사실 A", "sources": [{"name": "디일렉", "url": GN}, {"name": "DART", "url": OK_URL}]},
            {"id": "f2", "fact": "사실 B", "sources": [{"name": "뉴스1", "url": GN}]}]}}
        self.write("data/digest_month.json", json.dumps(dm, ensure_ascii=False))
        self.write("data/buzz.json", json.dumps({"hot": [{"top": [{"t": "제목", "s": "언론", "u": GN}], "w": "HBM"}]}, ensure_ascii=False))
        self.write("data/events/lib/2026-11.json", json.dumps({"recs": {"f:1": {"t": "사건", "links": [{"n": "연합", "u": GN}], "d": "2026-11-01"}}}, ensure_ascii=False))
        self.write("data/outlook.json", json.dumps({"u": GN, "keep": 1}))
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(self.out("data/digest_month.json"))["chains"]["hbm"]
        self.assertEqual([f["fact"] for f in out], ["사실 A", "사실 B"])
        self.assertEqual(out[0]["sources"], [{"name": "DART", "url": OK_URL}])
        self.assertEqual(out[1]["sources"], [])
        self.assertEqual(json.loads(self.out("data/buzz.json"))["hot"], [{"top": [], "w": "HBM"}])
        self.assertEqual(json.loads(self.out("data/events/lib/2026-11.json"))["recs"]["f:1"]["links"], [])
        self.assertEqual(json.loads(self.out("data/outlook.json")), {"keep": 1})
        for rel in ["data/digest_month.json", "data/buzz.json", "data/events/lib/2026-11.json"]:
            self.assertNotIn("news.google.com", self.out(rel))

    def test_personal_edition_2_included(self):
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stderr)
        for rel in ["v2.html", "map2.html", "spread.js", "ripple.js", "data/digest.json", "data/digest_month.json"]:
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "public", rel)), rel)

    def test_raw_google_news_list_never_copied(self):
        # 구글 뉴스 원 기사 목록(data/news.json)은 저장소에 있어도 출시판에 안 들어간다
        self.write("data/news.json", json.dumps({"items": [{"u": GN}]}))
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "public", "data/news.json")))

    def test_rights_unverified_warns_only(self):
        """INT-010 (CEO 결정 2026-12-02): 권리 미확인 파일은 경고만, 빌드는 계속. RIGHTS_STRICT=1 이면 멈춤"""
        r = self.build()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("공개 이용 권리 미확인", r.stderr)
        self.assertIn("구글 뉴스 기사로 만든 사실 요약", r.stderr)
        env = dict(os.environ, RIGHTS_STRICT="1")
        s = subprocess.run([NODE, "build_public.mjs"], cwd=self.tmp, capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(s.returncode, 1)

    def test_broken_card_json_fails(self):
        self.write("data/cards/broken.json", "{not json")
        r = self.build()
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken.json", r.stderr)


if __name__ == "__main__":
    unittest.main()


class StripShapes(unittest.TestCase):
    """HEF-T01 F-002 보완: 구글 주소 칸이 있는 '본문 행'은 통째로 빠지지 않게 빌드를 멈춘다 (출처 모양만 통째로)"""

    def run_node(self, data):
        import subprocess
        js = ("import('./build_public.mjs').then(m=>{const r=m.stripGoogle(%s);"
              "console.log(JSON.stringify({u:r.unknown,n:r.removed,d:r.data}))})" % json.dumps(data))
        out = subprocess.run(["node", "--input-type=module", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_source_shapes_removed_whole(self):
        g = "https://news.google.com/rss/articles/x"
        r = self.run_node({"a": [{"name": "x", "url": g}, {"n": "x", "u": g}, {"p": "1", "s": "x", "t": "제목", "u": g}, {"name": "y", "url": "https://dart.fss.or.kr"}]})
        self.assertEqual(r["u"], [])
        self.assertEqual(r["n"], 3)
        self.assertEqual(r["d"]["a"], [{"name": "y", "url": "https://dart.fss.or.kr"}])

    def test_content_row_flagged(self):
        """재감사 반례: 평면 URL 칸이 있는 사실 행 → 통째 삭제 대상이 '출처 모양 아님'으로 잡힌다 (빌드가 멈춤)"""
        r = self.run_node({"facts": [{"id": "f1", "text": "삼성 수주", "co": "sec", "url": "https://news.google.com/rss/x"}]})
        self.assertEqual(r["u"], ["co,id,text,url"])
