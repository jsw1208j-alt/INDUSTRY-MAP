"""tools/questions.py 테스트 (인터넷 없이 돈다). 앞부분 값은 가상이고, 뒷부분은 저장소의 실제 설정이 규칙을 지키는지 본다."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
import questions as Q  # noqa: E402

TODAY = "2026-11-27"


def cond(cid, src, **kw):
    c = {"id": cid, "t": cid, "src": src}
    c.update(kw)
    return c


def spec_of(*qs):
    return {"q": list(qs)}


def q_of(qid, scen):
    return {"id": qid, "name": qid, "q": qid, "s": [{"k": k, "name": k, "conds": cs} for k, cs in scen]}


class Judge(unittest.TestCase):
    def test_ops(self):
        c = {"on": [">=", 50], "part": [">=", 35]}
        self.assertEqual(Q.judge(c, 52), "on")
        self.assertEqual(Q.judge(c, 40), "part")
        self.assertEqual(Q.judge(c, 10), "off")

    def test_between_is_half_open(self):
        c = {"on": ["between", [1300, 1400]]}
        self.assertEqual(Q.judge(c, 1300), "on")
        self.assertEqual(Q.judge(c, 1399.9), "on")
        self.assertEqual(Q.judge(c, 1400), "off")

    def test_rule_text(self):
        self.assertEqual(Q.rule_text([">=", 1400], "원"), "1,400원 이상")
        self.assertEqual(Q.rule_text(["between", [4.2, 4.8]], "%"), "4.2% 이상 4.8% 미만")
        self.assertEqual(Q.rule_text(["<", 30], "%"), "30% 미만")


class Read(unittest.TestCase):
    def ctx(self, rows):
        return {"readings": {"rows": rows}, "cycle": {}, "today": TODAY, "prices": "/nonexistent"}

    def test_latest_value_and_state(self):
        c = cond("b1", {"k": "read", "key": "x"}, on=[">=", 50], part=[">=", 35], u="%")
        r = Q.eval_read(c, self.ctx([{"key": "x", "d": "2026-10-01", "v": 30, "src": "a", "url": "https://a"},
                                     {"key": "x", "d": "2026-11-17", "v": 52, "src": "b", "url": "https://b"}]))
        self.assertEqual((r["s"], r["v"], r["vt"], r["src"]), ("on", 52, "52%", "b"))

    def test_stale_becomes_unknown_but_keeps_last(self):
        c = cond("a1", {"k": "read", "key": "x"}, ttl=30)
        r = Q.eval_read(c, self.ctx([{"key": "x", "d": "2026-09-01", "st": "on", "src": "a", "url": "https://a"}]))
        self.assertEqual((r["s"], r["why"], r["last"]), ("unk", "old", "on"))

    def test_since_waits_for_new_release(self):
        c = cond("a4", {"k": "read", "key": "dots", "since": "2026-12-10"}, on=["<=", 4.1], when="12월 10일")
        r = Q.eval_read(c, self.ctx([{"key": "dots", "d": "2026-09-16", "v": 4.1, "src": "a", "url": "https://a"}]))
        self.assertEqual((r["s"], r["why"]), ("unk", "before"))
        self.assertEqual(r["prev"]["d"], "2026-09-16")
        r = Q.eval_read(c, self.ctx([{"key": "dots", "d": "2026-12-10", "v": 4.4, "src": "a", "url": "https://a"}]))
        self.assertEqual(r["s"], "off")

    def test_missing_is_unknown(self):
        r = Q.eval_read(cond("a1", {"k": "read", "key": "none"}), self.ctx([]))
        self.assertEqual((r["s"], r["why"]), ("unk", "none"))

    def test_calc_rate_gap(self):
        rows = [{"key": "fed_upper", "d": "2026-09-16", "v": 4.0, "src": "a", "url": "https://a"},
                {"key": "bok_rate", "d": "2026-11-26", "v": 3.25, "src": "b", "url": "https://b"}]
        c = cond("b2", {"k": "calc", "f": "rate_gap"}, on=[">=", 0.75], part=[">=", 0.6], u="%p")
        r = Q.eval_calc(c, self.ctx(rows))
        self.assertEqual((r["s"], r["v"]), ("on", 0.75))


class Auto(unittest.TestCase):
    def test_cycle_mom_needs_consecutive_months(self):
        self.assertEqual(Q.mom([["2026-09-01", 26.0], ["2026-10-01", 27.5]])[0], 5.77)
        self.assertIsNone(Q.mom([["2025-10-01", 7.0], ["2026-10-01", 27.5]])[0])

    def test_cycle_last_and_stale(self):
        cyc = {"ind": {"usdkrw": {"last": 1342.95, "asof": "2026-11-26", "freq": "d"}}}
        c = cond("b4", {"k": "cycle", "ind": "usdkrw", "f": "last"}, on=[">=", 1400], part=[">=", 1380], u="원", ttl=7)
        r = Q.eval_cycle(c, {"cycle": cyc, "today": TODAY})
        self.assertEqual((r["s"], r["vt"]), ("off", "1,343원"))
        r = Q.eval_cycle(c, {"cycle": cyc, "today": "2026-12-20"})
        self.assertEqual(r["s"], "unk")

    def test_cycle_failure_is_unknown(self):
        c = cond("x", {"k": "cycle", "ind": "us10y", "f": "last"}, on=[">=", 5])
        r = Q.eval_cycle(c, {"cycle": {"ind": {"us10y": {"last": None, "err": "막힘"}}}, "today": TODAY})
        self.assertEqual((r["s"], r["why"]), ("unk", "fail"))

    def test_bench_drawdown(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "_KOSPI.json").write_text(json.dumps({"n": "코스피", "d": ["2026-06-22", "2026-11-26", "2026-11-27"], "c": [9000, 5000, 4500]}))
            c = cond("b1", {"k": "bench", "id": "KOSPI", "f": "dd"}, on=["<=", -15], part=["<=", -8], u="%")
            r = Q.eval_bench(c, {"prices": d, "today": TODAY})
            self.assertEqual((r["s"], r["v"]), ("on", -50.0))


class Links(unittest.TestCase):
    def test_count_and_top_settle(self):
        rows = [{"key": "k%d" % i, "d": TODAY, "st": "on", "src": "a", "url": "https://a"} for i in range(3)]
        a = q_of("ai", [("b", [cond("b1", {"k": "read", "key": "k0"})]),
                        ("c", [cond("c1", {"k": "read", "key": "k1"}), cond("c2", {"k": "read", "key": "k2"})])])
        r = q_of("rate", [("c", [cond("c1", {"k": "count", "q": "ai", "s": "c"}, on=[">=", 2], part=[">=", 1])])])
        v = q_of("valueup", [("b", [cond("b4", {"k": "top", "q": "ai", "in": ["b", "c"]})])])
        k = q_of("krw", [("c", [cond("c2", {"k": "count", "q": "rate", "s": "c"}, on=[">=", 1])])])
        out = Q.build(spec_of(a, r, v, k), {"rows": rows}, {}, {}, today=TODAY)
        by = {q["id"]: q for q in out["q"]}
        self.assertEqual(by["ai"]["top"], ["c"])
        self.assertEqual(by["rate"]["s"][0]["conds"][0]["s"], "on")
        self.assertEqual(by["valueup"]["s"][0]["conds"][0]["s"], "on")
        self.assertEqual(by["krw"]["s"][0]["conds"][0]["s"], "on")       # 다른 질문의 연결 조건까지 다시 세어 멈춘 값


class Log(unittest.TestCase):
    def test_changes_are_logged_with_since(self):
        q = q_of("ai", [("b", [cond("b1", {"k": "read", "key": "x"}, on=[">=", 50])])])
        rows = [{"key": "x", "d": "2026-11-01", "v": 40, "src": "a", "url": "https://a"}]
        first = Q.build(spec_of(q), {"rows": rows}, {}, {}, today="2026-11-20")
        self.assertEqual(first["log"], [])
        rows.append({"key": "x", "d": "2026-11-26", "v": 52, "src": "a", "url": "https://a"})
        second = Q.build(spec_of(q), {"rows": rows}, {}, {}, old=first, today=TODAY)
        self.assertEqual(second["log"], [{"d": TODAY, "q": "ai", "c": "b1", "from": "off", "to": "on"}])
        self.assertEqual(second["q"][0]["s"][0]["conds"][0]["since"], TODAY)
        third = Q.build(spec_of(q), {"rows": rows}, {}, {}, old=second, today="2026-11-28")
        self.assertEqual(len(third["log"]), 1)
        self.assertEqual(third["q"][0]["s"][0]["conds"][0]["since"], TODAY)

    def test_changed_condition_starts_fresh(self):
        q = q_of("ai", [("a", [cond("a1", {"k": "read", "key": "x"}, on=[">=", 50])])])
        rows = [{"key": "x", "d": "2026-11-01", "v": 40, "src": "a", "url": "https://a"},
                {"key": "y", "d": "2026-11-01", "v": 60, "src": "a", "url": "https://a"}]
        first = Q.build(spec_of(q), {"rows": rows}, {}, {}, today="2026-11-20")
        q2 = q_of("ai", [("a", [dict(cond("a1", {"k": "read", "key": "y"}, on=[">=", 50]), t="새 조건")])])
        second = Q.build(spec_of(q2), {"rows": rows}, {}, {}, old=first, today=TODAY)
        self.assertEqual(second["log"], [])                       # 조건을 바꾼 건 세상이 바뀐 게 아니다
        self.assertEqual(second["q"][0]["s"][0]["conds"][0]["s"], "on")
        self.assertEqual(second["q"][0]["s"][0]["conds"][0]["since"], TODAY)

    def test_ties_and_empty_top(self):
        self.assertEqual(Q.tops({"a": [{"s": "on"}], "c": [{"s": "on"}], "b": [{"s": "off"}]}), ["a", "c"])
        self.assertEqual(Q.tops({"a": [{"s": "off"}], "b": [{"s": "unk"}]}), [])


class AddReading(unittest.TestCase):
    SPEC = spec_of(q_of("ai", [("b", [cond("b1", {"k": "read", "key": "x"})])]))

    def test_rules(self):
        R = {"rows": []}
        with self.assertRaises(ValueError):
            Q.add_reading(R, self.SPEC, "nope", TODAY, "on", "a", "https://a")
        with self.assertRaises(ValueError):
            Q.add_reading(R, self.SPEC, "x", TODAY, "on", "a", "")            # 켜짐은 URL 필수
        with self.assertRaises(ValueError):
            Q.add_reading(R, self.SPEC, "x", TODAY, "off", "a", "")           # 출처 없는 off 는 메모 필수
        with self.assertRaises(ValueError):
            Q.add_reading(R, self.SPEC, "x", TODAY, "on", "a", "https://news.google.com/x")
        Q.add_reading(R, self.SPEC, "x", TODAY, "52", "a", "https://a")
        Q.add_reading(R, self.SPEC, "x", TODAY, "3.5", "a", "https://a")     # 같은 날은 바뀐다
        self.assertEqual(R["rows"], [{"key": "x", "d": TODAY, "src": "a", "url": "https://a", "v": 3.5}])
        Q.add_reading(R, self.SPEC, "x", "2026-11-28", "off", "한다리 확인", "", "보도 없음")
        self.assertEqual(len(R["rows"]), 2)


class Problems(unittest.TestCase):
    def test_tier_and_duplicate_evidence(self):
        same = {"k": "read", "key": "foreign_net_4w"}
        q = q_of("krw", [("a", [cond("a1", same, tier="시장")]), ("c", [cond("c1", same, tier="시장"), cond("c2", {"k": "read", "key": "z"})])])
        p = Q.spec_problems(spec_of(q))
        self.assertTrue(any("krw.c1" in x and "krw.a1" in x for x in p), p)
        self.assertTrue(any("krw.c2" in x and "tier" in x for x in p), p)
        ok = q_of("semi", [("a", [cond("a1", {"k": "read", "key": "n"}, on=["<=", 5], tier="시장")]),
                           ("b", [cond("b1", {"k": "read", "key": "n"}, on=[">=", 15], tier="시장")])])
        self.assertEqual(Q.spec_problems(spec_of(ok)), [])      # 같은 값이라도 기준이 갈리면 서로 다른 근거

    def test_tier_is_passed_through(self):
        q = q_of("ai", [("a", [cond("a1", {"k": "read", "key": "x"}, on=[">=", 1], tier="공시")])])
        out = Q.build(spec_of(q), {"rows": []}, {}, {}, today=TODAY)
        self.assertEqual(out["q"][0]["s"][0]["conds"][0]["tier"], "공시")


class RealConfig(unittest.TestCase):
    """저장소의 config/questions.json · data/q_readings.json 이 규칙을 지키나"""
    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads((ROOT / "config/questions.json").read_text(encoding="utf-8"))
        cls.readings = json.loads((ROOT / "data/q_readings.json").read_text(encoding="utf-8"))
        cls.chains = {c["id"] for c in json.loads((ROOT / "config/chains.json").read_text(encoding="utf-8"))["chains"]}

    def test_shape(self):
        qids = [q["id"] for q in self.spec["q"]]
        self.assertEqual(len(qids), 8)
        self.assertEqual(len(set(qids)), 8)
        for q in self.spec["q"]:
            self.assertEqual([s["k"] for s in q["s"]], ["a", "b", "c"], q["id"])
            ids = []
            for s in q["s"]:
                self.assertEqual(len(s["conds"]), 4, (q["id"], s["k"]))
                for c in s["conds"]:
                    self.assertTrue(c["id"].startswith(s["k"]), (q["id"], c["id"]))
                    self.assertIn(c["src"]["k"], ("read", "cycle", "bench", "calc", "count", "top"))
                    ids.append(c["id"])
                for h in s.get("hits") or []:
                    self.assertIn(h["c"], self.chains, (q["id"], s["k"], h["c"]))
                    self.assertIn(h["r"], ("price", "cost", "demand", "fund", "rule"))
            self.assertEqual(len(ids), len(set(ids)), q["id"])
            self.assertIn(q["pivot"]["c"], ids, q["id"])
            for l in q.get("links") or []:
                self.assertIn(l["to"], qids)
            for c in q.get("chains") or []:
                self.assertIn(c, self.chains)
            for n in q.get("now") or []:
                self.assertRegex(n["url"], r"^https://")

    def test_no_spec_problems(self):
        self.assertEqual(Q.spec_problems(self.spec), [])

    def test_links_point_to_real_scenarios(self):
        qs = {q["id"]: {s["k"] for s in q["s"]} for q in self.spec["q"]}
        for q in self.spec["q"]:
            for s in q["s"]:
                for c in s["conds"]:
                    src = c["src"]
                    if src["k"] == "count":
                        self.assertIn(src["s"], qs[src["q"]])
                    if src["k"] == "top":
                        self.assertTrue(set(src["in"]) <= qs[src["q"]])

    def test_readings_have_sources(self):
        keys = Q.read_keys(self.spec)
        for r in self.readings["rows"]:
            self.assertIn(r["key"], keys, r)
            self.assertRegex(r["d"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertTrue(r.get("src"), r)
            if r.get("st") in ("on", "part") or "v" in r:
                self.assertRegex(r.get("url", ""), r"^https?://", r)
            if r.get("st") == "off" and not r.get("url"):
                self.assertTrue(r.get("note"), r)

    def test_build_real(self):
        out = Q.build(self.spec, self.readings, json.loads((ROOT / "data/cycle.json").read_text(encoding="utf-8")),
                      json.loads((ROOT / "config/calendar_fixed.json").read_text(encoding="utf-8")), today=TODAY)
        for q in out["q"]:
            for s in q["s"]:
                self.assertEqual(sum(s["n"].values()), 4)
                for c in s["conds"]:
                    self.assertIn(c["s"], Q.STATES)
                    if c["s"] in ("on", "part") and c["kind"] == "read":
                        self.assertTrue(c.get("url"), (q["id"], c["id"]))


if __name__ == "__main__":
    unittest.main()
