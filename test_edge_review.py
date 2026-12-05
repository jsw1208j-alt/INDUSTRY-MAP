"""관계선 검수 (설계서 F1 · 2주차) 시험 — 인터넷 없이 돈다

  tools/edge_review.py   검수 기록 형식·등급
  tools/edge_evidence.py 검수 승인 → A/B, 기각 → X
  tools/edge_queue.py    대기열 순서·근거 후보
  spread.js · spreadrules.py  기각 선은 번짐에서 빠진다 (둘이 같게)

  python -m unittest test_edge_review.py
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import edge_evidence as EE  # noqa: E402
import edge_queue as EQ  # noqa: E402
import edge_review as ER  # noqa: E402
import spreadrules as S  # noqa: E402

DART = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20250101000001"


def ok(**k):
    r = {"sup": "hanmi", "cust": "skh", "kind": "공시", "src": DART, "quote": "TC 본더 공급계약 · 상대방 SK하이닉스", "at": "2026-11-25"}
    r.update(k)
    return r


class Grade(unittest.TestCase):
    def test_official_is_a(self):
        self.assertEqual(ER.grade_of(ok()), "A")
        self.assertEqual(ER.grade_of(ok(kind="보고서", src="https://www.sec.gov/Archives/x.htm")), "A")

    def test_report_not_official_fails(self):
        self.assertIsNone(ER.grade_of(ok(kind="보고서", src="https://blog.example.com/a")))

    def test_ir_is_b(self):
        self.assertEqual(ER.grade_of(ok(kind="IR", src="https://www.hanmisemi.com/ir.pdf")), "B")

    def test_press_needs_two_outlets(self):
        one = ok(kind="보도", src="https://www.hankyung.com/a")
        self.assertIsNone(ER.grade_of(one))
        self.assertIsNone(ER.grade_of(dict(one, src2="https://hankyung.com/b")))          # 같은 언론
        self.assertEqual(ER.grade_of(dict(one, src2="https://www.mk.co.kr/b")), "B")

    def test_no_link(self):
        self.assertIsNone(ER.grade_of(ok(src="")))


class Problems(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(ER.problems({"ok": [ok()], "rej": []}, {"hanmi", "skh"}), [])

    def test_catches(self):
        rv = {"ok": [ok(quote=""), ok(sup="x", cust="y", kind="소문", at="어제")],
              "rej": [{"sup": "hanmi", "cust": "skh", "why": "", "at": "2026-11-25"}]}
        p = "\n".join(ER.problems(rv, {"hanmi", "skh"}))
        for w in ("quote", "kind", "at 은", "why", "승인과 기각", "모르는 회사 id x"):
            self.assertIn(w, p)

    def test_repo_file_is_valid(self):
        self.assertEqual(ER.problems(ER.load()), [])

    def test_repo_file_has_approvals(self):
        # 깨진 파일이 빈 기록으로 바뀌어 '오류 0' 으로 통과하던 일(실사 F-01)을 다시 못 하게
        self.assertGreater(len(ER.load()["ok"]), 0)


class Load(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def path(self, text):
        p = os.path.join(self.dir, "edge_review.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_missing_file_stops(self):
        """HEF-T01 F-009 보완: 파일이 없어지면 승인이 통째로 사라지므로 조용히 빈 기록으로 계속하지 않는다"""
        with self.assertRaises(ER.BrokenReview):
            ER.load(os.path.join(self.dir, "none.json"))

    def test_empty_object_and_missing_key_stop(self):
        """재감사 반례: {} 는 빈 기록으로 통과했다 → ok·rej 두 칸이 모두 있어야 한다"""
        for bad in ("{}", '{"ok": []}', '{"rej": []}', '{"ok": [], "rej": null}'):
            with self.assertRaises(ER.BrokenReview, msg=bad):
                ER.load(self.path(bad))
        self.assertEqual(ER.load(self.path('{"ok": [], "rej": []}')), {"ok": [], "rej": []})   # 처음 시작하는 빈 기록은 됨

    def test_two_objects_glued_stops(self):
        one = json.dumps({"ok": [ok()], "rej": []}, ensure_ascii=False)
        with self.assertRaises(ER.BrokenReview):
            ER.load(self.path(one + "\n\n" + one))

    def test_bad_shape_stops(self):
        with self.assertRaises(ER.BrokenReview):
            ER.load(self.path("[]"))
        with self.assertRaises(ER.BrokenReview):
            ER.load(self.path('{"ok": {}}'))

    def test_good_file(self):
        self.assertEqual(len(ER.load(self.path(json.dumps({"ok": [ok()], "rej": []})))["ok"]), 1)

    def test_check_fails_on_broken_file(self):
        p = self.path("{} {}")
        old = ER.PATH
        ER.PATH = p
        try:
            self.assertEqual(ER.main(["--check"]), 1)
        finally:
            ER.PATH = old


class Evidence(unittest.TestCase):
    EDGES = [["hanmi", "skh", "TC 본더", ["hbm"], {}], ["kcarbon", "hanwhaocean", "보냉재", ["ship"], {}],
             ["ab", "cd", "x", ["semi"], {}]]

    def build(self, review):
        return EE.build(self.EDGES, {}, {}, {}, {}, "2026-11-25", review=review)

    def test_approved_a_and_b(self):
        rv = {"ok": [ok(ratio=12.5, of="sup_rev"),
                     ok(sup="kcarbon", cust="hanwhaocean", kind="보도", src="https://www.hankyung.com/a", src2="https://www.mk.co.kr/b")],
              "rej": []}
        out = self.build(rv)
        self.assertEqual(out["hanmi>skh"]["g"], "A")
        self.assertEqual(out["hanmi>skh"]["sr"], 12.5)
        self.assertEqual(out["hanmi>skh"]["ev"][0]["k"], "검수")
        self.assertEqual(out["kcarbon>hanwhaocean"]["g"], "B")
        self.assertNotIn("ab>cd", out)                       # 근거 없는 선은 싣지 않는다(C)

    def test_bad_row_does_not_lift(self):
        out = self.build({"ok": [ok(kind="보도", src="https://www.hankyung.com/a")], "rej": []})
        self.assertNotIn("hanmi>skh", out)

    def test_rejected_is_x(self):
        out = self.build({"ok": [], "rej": [{"sup": "ab", "cust": "cd", "why": "원문에 거래 없음", "at": "2026-11-25"}]})
        self.assertEqual(out["ab>cd"]["g"], "X")
        self.assertEqual(out["ab>cd"]["rej"], 1)


class FlagGraph(unittest.TestCase):
    def test_add_and_remove(self):
        g = {"edges": [["a", "b", "x", [], {}], ["c", "d", "y", [], {"rej": 1}]]}
        rv = {"ok": [], "rej": [{"sup": "a", "cust": "b", "why": "w", "at": "2026-11-25"}]}
        n = ER.flag_graph(g, rv)
        self.assertEqual(n, 2)
        self.assertEqual(g["edges"][0][4], {"rej": "2026-11-25"})       # HEF-T01 F-011: 기각 결정일을 남긴다
        self.assertEqual(g["edges"][1][4], {})
        self.assertEqual(ER.flag_graph(g, rv), 0)                       # 두 번 돌려도 같다
        self.assertEqual(ER.flag_graph(g, {"ok": [], "rej": [{"sup": "a", "cust": "b"}]}), 1)   # 결정일 없는 기록 → 1
        self.assertEqual(g["edges"][0][4], {"rej": 1})


class Queue(unittest.TestCase):
    def test_order_candidates_and_done(self):
        graph = {"names": {"hanmi": ["한미반도체"], "skh": ["SK하이닉스"], "ab": ["에이비"], "cd": ["씨디"], "ef": ["이에프"]},
                 "edges": [["hanmi", "skh", "TC 본더", [], {}], ["ab", "cd", "부품", [], {}], ["ef", "cd", "부품", [], {}],
                           ["ab", "ef", "지분", [], {"t": "equity"}]]}
        facts = [{"companies": ["ab"], "tone": "up"}, {"companies": ["cd"]}, {"companies": ["skh"]}]
        old = {"rows": {"20240101000001": {"co": "hanmi", "date": "2024-01-01", "what": "TC 본더", "party": "SK하이닉스(주)"},
                        "20240101000002": {"co": "hanmi", "date": "2024-01-01", "what": "TC 본더", "party": "SK하이닉스(주)"}}}
        rv = {"ok": [], "rej": [{"sup": "ef", "cust": "cd", "why": "w", "at": "2026-11-25"}]}
        q = EQ.build(graph, {"edges": {}}, facts, {}, {}, {}, old, rv, top=10)
        ks = [r["k"] for r in q["rows"]]
        self.assertEqual(ks[0], "hanmi>skh")                 # 근거 후보가 있는 선이 먼저
        self.assertEqual(len(q["rows"][0]["cand"]), 1)       # 같은 계약 재공시는 한 번만
        self.assertIn("ab>cd", ks)
        self.assertNotIn("ef>cd", ks)                        # 이미 판정한 선은 빠진다
        self.assertNotIn("ab>ef", ks)                        # 거래가 아닌 선(지분)은 대상 아님
        self.assertEqual(q["rows"][1]["u"], 3)               # ab(호재 표시 2) + cd(1)
        self.assertIn("search.naver.com", q["rows"][0]["q"]["naver"])

    def test_short_names_not_matched(self):
        self.assertEqual(EQ.name_keys("lg", {"lg": {"name": "LG"}}, {}, {}), set())


GRAPH = {"names": {}, "edges": [["hanmi", "skh", "TC 본더", ["hbm"], {}], ["kcarbon", "skh", "부품", ["hbm"], {"rej": 1}]], "peers": []}
FACT = {"id": "f", "date": "2026-11-25", "text": "SK하이닉스 HBM 증설", "kind": "invest", "status": "confirmed",
        "companies": ["skh"], "impact": [{"co": "skh", "dir": "up", "sup": "up"}], "chain": "hbm"}


class SpreadSkips(unittest.TestCase):
    def test_python(self):
        ids = {r["id"] for r in S.spread(S.Graph(GRAPH), FACT)}
        self.assertIn("hanmi", ids)
        self.assertNotIn("kcarbon", ids)

    @unittest.skipUnless(shutil.which("node"), "node 없음")
    def test_js_same(self):
        js = ("const fs=require('fs');require(process.argv[1]+'/spread.js');const i=JSON.parse(fs.readFileSync(0,'utf8'));"
              "const G=SPREAD.build(i.g.edges,[],()=>false,{});process.stdout.write(JSON.stringify(SPREAD.spread(G,i.f).map(r=>r.id)));")
        out = subprocess.run(["node", "-e", js, ROOT], input=json.dumps({"g": GRAPH, "f": FACT}).encode(), capture_output=True, check=True)
        ids = set(json.loads(out.stdout))
        self.assertIn("hanmi", ids)
        self.assertNotIn("kcarbon", ids)


if __name__ == "__main__":
    unittest.main()
