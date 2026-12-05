"""재감사 HEF-T01-RPT-004 v1.3 반례 32건 — 제품 모듈 직접 호출판 (CEO 승인 HEF-T01-PLN-001 조건부 개발 승인 §4)

독립 감사의 시험(run.py · run_js.mjs, 함수 발췌 대상)을 읽고 같은 입력·같은 기대로 다시 썼다. 감사 패키지의 스크립트는
실행하지 않았다(받은 압축 파일은 신뢰하지 않는 자료로 다룸). 발췌 대신 tools/ 의 실제 모듈과 build_public.mjs · v2.html 의
실제 함수를 부른다.

API 가 바뀐 곳은 '같은 의도'로 옮겼다 (각 시험 docstring 에 적음):
  · pit_shares.basis 는 시점 가격 원장(po)을 받는다 → 관측 없음 {"cos": {}} 을 넘겨 감사 때와 같은 '원장만' 조건으로
  · Graph(as_of) 는 구성 판본 원장(pit)을 쓴다 → '기존 구성은 예전부터 알던 것'(ledger_for 2024-01-01)으로 두고,
    감사가 '나중에 생긴 변화'로 넣은 것은 원장에 나중 날짜로 덧붙인다. 감사가 날짜 없이 넣은 선은 원장에 넣지 않는다
  · price_basis.detect 는 4가지 결과를 돌려준다 (None 대신 ('no_change',) / ('unknown', …))
  · fin_ledger 는 원천 식별자가 있어야 공시일 기준을 쓴다 → 감사 행에 식별자(src)를 붙인 것과 안 붙인 것을 둘 다 본다
"""
import copy
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
import cfg_ledger as CFG  # noqa: E402
import edge_review as ER  # noqa: E402
import fin_ledger as FL  # noqa: E402
import pit_shares as PS  # noqa: E402
import price_basis as PB  # noqa: E402
import revcheck as RC  # noqa: E402
import screen_eval_v2 as EV  # noqa: E402
import spreadrules as SR  # noqa: E402

D = "2025-04-01"
BASE = [{"t": "2025-03-20", "end": "2024-12-31", "n": 1000000, "issued": 1000000, "src": "dart"}]
FUTURE = BASE + [{"t": "2025-05-01", "end": "2025-03-31", "n": 2000000, "issued": 2000000, "src": "dart"}]
NO_OBS = {"cos": {}}


def pb(m, events=None):
    """감사의 가격 기준 원장 + 같은 감시 시작을 그날 관측 기록에 고정한 시점 가격 원장 (cs = 감시 시작)"""
    evs = [dict(e, seen=e.get("seen") or "2025-06-02") for e in events or []]
    po = {"cos": {"x": {D: {"c": 100.0, "at": D + "T07:40:00+00:00", "cs": m}}}} if m else NO_OBS
    return {"monitored_since": {"x": m} if m else {}, "events": {"x": evs}, "gaps": {}}, po


def basis(rows, b, adj=100.0):
    book, po = b
    return PS.basis(rows, D, book, "x", po=po, adj=adj)


class F003(unittest.TestCase):
    """감사 기준: 감시 시작 2025-03-25 (보고서 기준일 2024-12-31 보다 늦음)"""

    def test_003_future_double(self):
        a, b = basis(BASE, pb("2025-03-25")), basis(FUTURE, pb("2025-03-25"))
        self.assertEqual(a, b)

    def test_003_future_small(self):
        small = copy.deepcopy(FUTURE)
        small[-1].update(n=1010000, issued=1010000)
        self.assertEqual(basis(BASE, pb("2025-03-25")), basis(small, pb("2025-03-25")))

    def test_003_no_history(self):
        self.assertFalse(basis([], pb("2025-03-25"))["ok"])

    def test_003_pre_monitor(self):
        a, b = basis(BASE, pb("2025-06-01")), basis(FUTURE, pb("2025-06-01"))
        self.assertEqual(a["ok"], b["ok"])
        self.assertEqual(a["why"], b["why"])

    def test_003_small_unproven_adjustment(self):
        small = copy.deepcopy(FUTURE)
        small[-1].update(n=1010000, issued=1010000)
        self.assertFalse(basis(small, pb("2025-06-01"))["ok"])

    def test_003_unmonitored(self):
        self.assertFalse(basis(BASE, pb(None))["ok"])

    def test_003_matched_split(self):
        """감사: 감시 2025-03-25 + 미래 2:1 → 100×a == 50×b. 이제는 보고서 기준일(2024-12-31)이 그날 관측의 연속 감시
        시작(2025-03-25) 전이라 그 사이 사건 유무를 원장이 못 덮음 → 둘 다 같은 사유로 보류.
        덮이는 경우(연속 감시 2024-06-01): 원천이 그날 수정주가를 100→50 으로 고쳐도 시가총액이 같다"""
        a, b = basis(BASE, pb("2025-03-25")), basis(FUTURE, pb("2025-03-25", [{"ex": "2025-05-01", "k": 2}]))
        self.assertEqual((a["ok"], a["why"]), (b["ok"], b["why"]))
        a = basis(BASE, pb("2024-06-01"), adj=100.0)
        b = basis(FUTURE, pb("2024-06-01", [{"ex": "2025-05-01", "k": 2}]), adj=50.0)
        self.assertEqual(100 * a["n"], 50 * b["n"])

    def test_003_subthreshold_adjustment(self):
        days = [(datetime.date(2025, 1, 1) + datetime.timedelta(days=i)).isoformat() for i in range(10)]
        d = PB.detect(days, [100] * 10, [(x, 100 / 1.008) for x in days] + [("2025-01-11", 100)])
        self.assertIn(d[0], ("adjust", "unknown"))                   # 조정 또는 판정 불가(격리) — 'correction' 은 안 됨
        self.assertEqual(d[0], "adjust")

    def test_003_no_overlap(self):
        days = [(datetime.date(2025, 1, 1) + datetime.timedelta(days=i)).isoformat() for i in range(10)]
        d = PB.detect(days, [100] * 10, [("2025-02-01", 50)])
        self.assertEqual(d[:2], ("unknown", "no_overlap"))
        b = PB.load("/nonexistent")
        PB.start(b, ["x"], "2025-02-02", decisive=PB.record(b, "x", d, "2025-02-02"))
        self.assertNotIn("x", b["monitored_since"])

    def test_003_future_preferred(self):
        """감사: 지금 카드에 우선주가 생기면 과거 shares 가 유효→None 이었다. 이제 이력 행만 봄 → 같음"""
        saved = PS.at
        PS.at = lambda *a, **k: {"ok": True, "n": 1000000}             # 감사 입력과 같은 주식 수 결과 (종류 정보 없음)
        EV.HOLD.clear()
        try:
            a = EV.pit_card({"id": "x", "_fin": {"shares": {"common": 1000000}}}, D)["_fin"]["shares"]
            b = EV.pit_card({"id": "x", "_fin": {"shares": {"common": 1000000, "pref": 50000}}}, D)["_fin"]["shares"]
        finally:
            PS.at = saved
        self.assertEqual(a, b)


def fin(v, f="2025-03-20", src=True, **extra):
    row = dict(p="4Q24", f=f, ebit=v, **extra)
    if src and f:
        row["src"] = ["dart:%s000001" % f.replace("-", "")]
    return {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [row]}


class F007(unittest.TestCase):
    def setUp(self):
        self.book = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(self.book, "x", fin(200), "2025-03-21")

    def test_007_original(self):
        a = FL.as_of(self.book, "x", D)
        FL.record(self.book, "x", fin(120), "2025-05-01")
        b = FL.as_of(self.book, "x", D)
        self.assertEqual(a, b)
        self.assertEqual(a[0]["ebit"], 200)

    def test_007_corrected(self):
        FL.record(self.book, "x", fin(120), "2025-05-01")
        self.assertEqual(FL.as_of(self.book, "x", "2025-05-02")[0]["ebit"], 120)

    def test_007_return_to_original(self):
        FL.record(self.book, "x", fin(120), "2025-05-01")
        FL.record(self.book, "x", fin(200), "2025-06-01")
        ids = [v["revision_id"] for v in self.book["cos"]["x"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_007_first_seen(self):
        for src in (True, False):
            x = {"schema": FL.SCHEMA, "cos": {}}
            FL.record(x, "x", fin(120, s="2025-05-01", src=src), "2025-05-01")
            self.assertEqual(FL.as_of(x, "x", D), [], src)

    def test_007_operational(self):
        x = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(x, "x", fin(120, s="2025-05-01"), "2025-05-01")
        self.assertEqual(FL.as_of(x, "x", D, mode="operational"), [])

    def test_007_same_day(self):
        x = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(x, "x", fin(200, f=D), D)
        self.assertEqual(FL.as_of(x, "x", D), [])

    def test_007_missing_filing(self):
        x = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(x, "x", fin(200, f=""), D)
        self.assertEqual(x["cos"], {})


class F006(unittest.TestCase):
    def test_006_base_hash(self):
        g = {"edges": [["a", "b", "part", [], {}]]}
        g2 = {"edges": [["a", "b", "part", [], {"rej": "2025-05-01"}]]}
        self.assertEqual(RC.graph_base(g2), RC.graph_base(g))

    def test_006_base_content(self):
        g = {"edges": [["a", "b", "part", [], {}]]}
        g3 = {"edges": [["a", "b", "different", [], {}]]}
        self.assertNotEqual(RC.graph_base(g3), RC.graph_base(g))


def later(pit, g, day="2025-05-01"):
    """감사가 '나중에 생긴' 변화로 넣은 그래프 상태를 원장에 그 날짜로 덧붙인다"""
    CFG.update(pit, CFG.snapshot(lambda rel: json.dumps(g) if rel == "data/graph.json" else None), day)
    return pit


class F011(unittest.TestCase):
    G = {"edges": [["a", "b", "part", [], {}]]}

    def test_011_future_rejection(self):
        g1 = {"edges": [["a", "b", "part", [], {"rej": "2025-05-01"}]]}
        pit = later(CFG.ledger_for(self.G, "2024-01-01"), g1)
        self.assertEqual(len(SR.Graph(g1, as_of=D, pit=pit).outs["a"]), 1)

    def test_011_future_known_edge(self):
        g2 = {"edges": self.G["edges"] + [["a", "c", "part", [], {"avail": "2025-05-01"}]]}
        pit = later(CFG.ledger_for(self.G, "2024-01-01"), g2)
        self.assertEqual(len(SR.Graph(g2, as_of=D, pit=pit).outs["a"]), 1)

    def test_011_unknown_edge(self):
        g3 = {"edges": self.G["edges"] + [["a", "c", "part", [], {}]]}
        pit = CFG.ledger_for(self.G, "2024-01-01")                   # a>c 는 원장에 없음 (가용 시각 모름)
        self.assertEqual(len(SR.Graph(g3, as_of=D, pit=pit).outs["a"]), 1)
        self.assertEqual(SR.Graph(g3, as_of=D).outs.get("a"), None)  # 실제 원장(기본)에서도 모르는 선은 안 씀

    def test_011_later_until_change(self):
        g4 = {"edges": [["a", "b", "part", [], {"until": "2025-03"}]]}
        pit = later(CFG.ledger_for(self.G, "2024-01-01"), g4)
        self.assertTrue(bool(SR.Graph(g4, as_of=D, pit=pit).outs.get("a")))

    def test_011_group_change(self):
        g5 = {"edges": [["a", "group", "part", [], {"avail": "2024-01-01"}]], "groups": {"group": ["b"]}}
        g6 = copy.deepcopy(g5)
        g6["groups"]["group"].append("c")
        pit = later(CFG.ledger_for(g5, "2024-01-01"), g6)
        self.assertEqual(list(SR.Graph(g5, as_of=D, pit=pit).ins), list(SR.Graph(g6, as_of=D, pit=pit).ins))


class F009(unittest.TestCase):
    def test_009_cases(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "edge.json"
            for key, v in (("missing", None), ("empty-object", "{}"), ("malformed", "{} {}"), ("missing-key", '{"ok":[]}')):
                if v is not None:
                    p.write_text(v)
                with self.assertRaises(ER.BrokenReview, msg=key):
                    ER.load(p)
            p.write_text('{"ok":[{"sup":"a","cust":"b"}],"rej":[]}')
            self.assertEqual(len(ER.load(p)["ok"]), 1)


NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node 없음")
class JsCases(unittest.TestCase):
    """002·004: 제품 파일(build_public.mjs 의 export, v2.html 의 함수 본문)을 그대로 부른다"""

    def node(self, js):
        out = subprocess.run([NODE, "--input-type=module", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_002_flat_fact(self):
        d = self.node("import('./build_public.mjs').then(m=>console.log(JSON.stringify(m.stripGoogle("
                      "{rows:[{id:'event',text:'economic event',url:'https://news.google.com/a'}]}))))")
        self.assertEqual(len(d["unknown"]), 1)

    def test_002_nested_source(self):
        d = self.node("import('./build_public.mjs').then(m=>console.log(JSON.stringify(m.stripGoogle("
                      "{rows:[{id:'event',text:'economic event',sources:[{name:'Google',url:'https://news.google.com/a'}]}]}))))")
        self.assertEqual((d["unknown"], len(d["data"]["rows"]), d["data"]["rows"][0]["sources"]), ([], 1, []))

    def test_004_same_updated(self):
        src = (ROOT / "v2.html").read_text(encoding="utf-8")
        fns = [re.search(r"^\s*(function %s\(.*)$" % n, src, re.M).group(1) for n in ("fnv1a", "contentSig", "dataSig")]
        js = "\n".join(fns) + ("\nconsole.log(JSON.stringify([dataSig({updated:'2026-12-04',rows:[1]}),"
                               "dataSig({updated:'2026-12-04',rows:[2]})]))")
        a, b = self.node(js)
        self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main(verbosity=2)
