"""추정 성적표 테스트 (인터넷 없이 돈다)

  python -m unittest test_track.py
"""
import datetime as dt
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import spreadrules as SR  # noqa: E402
import track as T  # noqa: E402
import cfg_ledger as CFG  # noqa: E402

GRAPH = {"names": {"skh": ["SK하이닉스", "000660", "KR", ""], "hanmi": ["한미반도체", "042700", "KR", ""],
                   "tsmc": ["TSMC", "2330", "TW", ""]},
         "edges": [["hanmi", "skh", "TC 본더", ["hbm"]], ["tsmc", "skh", "HBM4 베이스 다이 생산", ["hbm"]]]}
WT = {"pairs": {"hanmi>skh": {"n": 2, "ratio": 30.0}}}
PIT = CFG.ledger_for(GRAPH, "2000-01-01")          # 합성 그래프 구성은 처음부터 있었다고 본다 (구성 원장 시험은 GraphAsOf·RealGraph)


def days(n, start="2026-08-03"):
    d, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


DAYS = days(120)


def series(step):            # 매일 step% 씩 오르는 주가
    c, v = [], 100.0
    for _ in DAYS:
        c.append(round(v, 4))
        v *= 1 + step / 100
    return {"d": DAYS, "c": c, "b": "KOSPI", "u": "KRW"}


PX = {"hanmi": series(0.3), "skh": series(0.1), "tsmc": series(-0.2), "_KOSPI": series(0.0)}


def G():
    return SR.make(GRAPH, [], weights=WT, customers={}, rules=SR.load_rules(), sec={})


def fact(**kw):
    f = {"id": "f1", "chain": "hbm", "text": "SK하이닉스 HBM 매출이 두 배로 늘었다.", "kind": "earn", "status": "confirmed",
         "companies": ["skh"], "impact": [{"co": "skh", "dir": "up", "sup": "up"}], "date": DAYS[5]}
    f.update(kw)
    return f


def run(facts, today=None, fixed=""):
    return T.build(facts, G(), lambda c: PX.get(c), lambda k: PX.get("_" + k), today or DAYS[-1], {}, fixed)


class Track(unittest.TestCase):
    def test_groups_and_hits(self):
        res = run([fact()])
        by = {(r["co"], r["g"]) for r in res["rows"]}
        self.assertIn(("hanmi", "sure"), by)          # 공시 30% 짝 → 크기 확인
        self.assertIn(("tsmc", "est"), by)            # 비중 모름 → 추정
        self.assertIn(("skh", "direct"), by)
        h = {r["co"]: r for r in res["rows"]}
        self.assertEqual(h["hanmi"]["o30"], "hit")
        self.assertEqual(h["tsmc"]["o30"], "miss")
        self.assertEqual(h["hanmi"]["w"], 30.0)
        self.assertIn("est", h["tsmc"]["why"])

    def test_horizon_is_calendar_days_and_pending(self):
        res = run([fact(date=DAYS[-15])])
        r = [x for x in res["rows"] if x["co"] == "hanmi"][0]
        self.assertIn("x14", r)
        self.assertNotIn("x30", r)                    # 30일이 아직 안 지남 → 채점 전
        self.assertEqual(res["stats"]["replay"]["sure"]["pending"], 0)
        b = dt.date.fromisoformat(r["b"])
        self.assertLessEqual(dt.date.fromisoformat(r["e14"]), b + dt.timedelta(days=14))

    def test_one_sample_per_fact(self):
        f2 = fact(id="f2", date=DAYS[6], text="SK하이닉스 HBM 증설 투자를 늘렸다.", kind="invest")
        res = run([fact(), f2])
        st = res["stats"]["replay"]["sure"]["h30"]
        self.assertEqual(st["n"], 2)                  # 사실 2개 = 표본 2개

    def test_live_vs_replay(self):
        res = run([fact(), fact(id="f3", date=DAYS[40], text="SK하이닉스 HBM 출하가 늘었다.")], fixed=DAYS[30])
        self.assertEqual({r["m"] for r in res["rows"] if r["f"] == "f1"}, {"replay"})
        self.assertEqual({r["m"] for r in res["rows"] if r["f"] == "f3"}, {"live"})

    def test_held_facts_not_scored(self):
        res = run([fact(status="single")])            # 한 곳 보도는 번지지 않는다 → 번진 회사 채점 없음
        self.assertFalse([r for r in res["rows"] if r["g"] != "direct"])
        res = run([fact(kind="view")])                # 증권사 의견 갈래는 채점하지 않는다
        self.assertEqual(res["rows"], [])

    def test_no_price_is_unscored(self):
        PX2 = dict(PX)
        del PX2["tsmc"]
        res = T.build([fact()], G(), lambda c: PX2.get(c), lambda k: PX2.get("_" + k), DAYS[-1], {}, "")
        self.assertEqual(res["unscored"].get("no_price"), 1)


if __name__ == "__main__":
    unittest.main()


class PointInTime(unittest.TestCase):
    """HEF-T01 F-011 · T02 PIT-008/009/010: 사실 날짜 기준 그래프·승격·직접 증거. 미래 자료가 과거 채점 대상을 바꾸지 않는다"""

    def at(self, wt_first=None):
        """그날 기준 그래프 함수 흉내: hanmi>skh 계약이 wt_first 에 처음 공시"""
        def G_at(day):
            w = WT if (wt_first is None or wt_first < day) else {"pairs": {}}
            return SR.make(GRAPH, [], weights=w, customers={}, rules=SR.load_rules(), sec={}, as_of=day, pit=PIT)
        return G_at

    def build(self, facts, G_at, conf=None, fixed="", frozen=None):
        return T.build(facts, G_at, lambda c: PX.get(c), lambda k: PX.get("_" + k), DAYS[-1], {}, fixed, conf=conf, frozen=frozen)

    def groups(self, res):
        return {(r["co"], r["dir"], r["g"]) for r in res["rows"]}

    def test_future_contract_does_not_upgrade_past_link(self):
        # 계약이 사실 뒤(DAYS[30])에 공시 → 사실 날(DAYS[5]) 기준으로는 hanmi→skh 가 '확인된 연결' 이 아니다
        late = self.groups(self.build([fact()], self.at(wt_first=DAYS[30])))
        early = self.groups(self.build([fact()], self.at(wt_first=DAYS[0])))
        self.assertIn(("hanmi", "up", "sure"), early)
        self.assertNotIn(("hanmi", "up", "sure"), late)

    def test_next_day_opposite_fact_keeps_past_targets(self):
        # PIT-008: D+1 에 hanmi 자기 악재가 나와도 D+0 번짐 대상(hanmi up)은 그대로
        f0 = fact()
        f1 = fact(id="f2", text="한미반도체 수주 취소", companies=["hanmi"], impact=[{"co": "hanmi", "dir": "down"}], date=DAYS[6])
        def G_at(day):
            return SR.make(GRAPH, [f0, f1], weights=WT, customers={}, rules=SR.load_rules(), sec={}, as_of=day, pit=PIT)
        rows = [r for r in self.build([f0], G_at)["rows"] if r["f"] == "f1"]
        self.assertIn(("hanmi", "up"), {(r["co"], r["dir"]) for r in rows})
        # 지금 화면(as_of 없음)은 앞뒤 하루를 보므로 지운다 — 화면 동작은 그대로
        g_now = SR.make(GRAPH, [f0, f1], weights=WT, customers={}, rules=SR.load_rules(), sec={})
        self.assertNotIn(("hanmi", "up"), {(cid, d) for cid, d, _, _ in T.targets(g_now, f0, lambda i: False)})

    def test_later_promotion_is_new_sample_not_past(self):
        # PIT-009: 단독 보도가 D+5 에 승격 → D+0 기준으로는 번지지 않고, 승격 시각 기준 새 표본(ev=promo)
        single = fact(status="single")
        conf = {"rows": {"f1": {"by": "outlets", "at": DAYS[10] + "T01:00:00Z"}}}
        res = self.build([single], self.at(wt_first=DAYS[0]), conf=conf)
        spread = [r for r in res["rows"] if r["co"] != "skh"]
        self.assertTrue(spread)
        self.assertTrue(all(r.get("ev") == "promo" and r["d0"] == DAYS[10] for r in spread))
        # at 이 사실 날짜 전이면 처음부터 승격 상태
        conf2 = {"rows": {"f1": {"by": "outlets", "at": DAYS[1] + "T01:00:00Z"}}}
        res2 = self.build([single], self.at(wt_first=DAYS[0]), conf=conf2)
        self.assertTrue(all(not r.get("ev") for r in res2["rows"]))

    def test_future_termination_keeps_past_relation(self):
        # PIT-010: until(끝난 달)이 사실 뒤면 그날엔 관계가 있었다
        g = {"names": GRAPH["names"], "edges": [["hanmi", "skh", "TC 본더", ["hbm"], {"until": DAYS[60][:7]}],
                                                ["tsmc", "skh", "HBM4 베이스 다이 생산", ["hbm"]]]}
        pit = CFG.ledger_for(g, "2000-01-01")                     # until 이 예전부터 알려져 있던 경우
        G_past = SR.make(g, [], weights=WT, customers={}, rules=SR.load_rules(), sec={}, as_of=DAYS[5], pit=pit)
        self.assertIn("hanmi", {cid for cid, _, _, _ in T.targets(G_past, fact(), lambda i: False)})
        G_after = SR.make(g, [], weights=WT, customers={}, rules=SR.load_rules(), sec={}, as_of=DAYS[90], pit=pit)
        self.assertNotIn("hanmi", {cid for cid, _, _, _ in T.targets(G_after, fact(), lambda i: False)})

    def test_live_targets_frozen(self):
        # 운영 예측 고정: 지난 실행의 live 대상을 그대로 이어받는다 (그래프가 바뀌어도)
        frozen = {("f1", DAYS[5]): [("tsmc", "up", "est", None)]}
        res = self.build([fact()], self.at(wt_first=DAYS[0]), fixed=DAYS[0], frozen=frozen)
        self.assertEqual({(r["co"], r["dir"], r["g"]) for r in res["rows"]}, {("tsmc", "up", "est")})
        self.assertTrue(all(r.get("fz") for r in res["rows"]))
        self.assertEqual(T.frozen_from({"pit_v": 0, "rows": [{"m": "live", "f": "x", "d0": "d", "co": "a", "dir": "up", "g": "est"}]}), {})


class GraphAsOf(unittest.TestCase):
    """HEF-T01 F-011 재개방 — 재감사 반례: 미래 기각·미래 가용 관계가 과거 그래프를 바꾸면 안 된다"""

    def g(self, meta_ab=None, extra=None):
        edges = [["a", "b", "부품", ["semi"], dict(meta_ab or {})]] + (extra or [])
        return {"names": {"a": ["A"], "b": ["B"], "c": ["C"]}, "edges": edges}

    def G(self, g, as_of=None):
        """구성 원장: 이 합성 그래프의 선·속성이 2000-01-01 부터 있었다고 본다"""
        return SR.Graph(g, as_of=as_of, pit=CFG.ledger_for(g, "2000-01-01") if as_of else None)

    def test_future_rejection_keeps_past_relation(self):
        """반례 1: 2026-11-25 에 기각된 선은 그 전 날짜 그래프엔 있다 (예전: 있음→없음)"""
        g = self.g({"rej": "2026-11-25"})
        self.assertEqual([e[1] for e in self.G(g, as_of="2025-06-01").outs.get("a", [])], ["b"])
        self.assertEqual(self.G(g, as_of="2026-11-25").outs.get("a", []), [g["edges"][0]])   # 결정 당일은 아직
        self.assertEqual(self.G(g, as_of="2026-11-26").outs.get("a"), None)                  # 다음 날부터 기각
        self.assertEqual(self.G(g).outs.get("a"), None)                                       # 지금 화면은 그대로 기각

    def test_rejection_without_date_excluded(self):
        g = self.g({"rej": 1})
        self.assertIsNone(self.G(g, as_of="2025-06-01").outs.get("a"))

    def test_future_available_relation_not_added(self):
        """반례 2: 가용 시각이 그날 뒤인 관계를 넣어도 그날 관계 수 불변 (예전: 1→2)"""
        base = self.G(self.g(), as_of="2025-06-01")
        g2 = self.g(extra=[["a", "c", "부품", ["semi"], {"avail": "2026-03-01"}]])
        self.assertEqual(len(self.G(g2, as_of="2025-06-01").outs["a"]), len(base.outs["a"]))
        self.assertEqual(len(self.G(g2, as_of="2026-03-02").outs["a"]), 2)
        self.assertEqual(len(self.G(g2).outs["a"]), 2)                                        # 지금 화면은 그대로

    def test_replay_est_is_held(self):
        """F-011: 지난 기록 재채점의 '추정'(공개 시점 미입증 지도 관계)은 엄격한 판정에서 보류, 숫자는 남김"""
        rows = [{"m": "replay", "g": "est", "f": "f%d" % i, "dir": "up", "x14": 1.0} for i in range(40)]
        rows += [{"m": "live", "g": "est", "f": "g%d" % i, "dir": "up", "x14": 1.0} for i in range(40)]
        st = T.stats(rows, [14], {"edge": 0.5, "min_n": 30}, None)
        self.assertEqual(st["replay"]["est"]["h14"]["verdict"], T.HOLD_EST)
        self.assertEqual(st["replay"]["est"]["h14"]["n"], 40)
        self.assertEqual(st["replay"]["est"]["pit"], "PIT_UNKNOWN_AVAILABILITY")
        self.assertNotEqual(st["live"]["est"]["h14"]["verdict"], T.HOLD_EST)


class CfgLedgerCases(unittest.TestCase):
    """재감사 v1.3 011-unknown-edge · 011-later-until-change · 011-group-change, CEO 조건 4 (STRICT/EVIDENCE 분리)"""

    def base(self):
        return {"names": {"a": ["A"], "b": ["B"], "c": ["C"], "g": ["G", "—"]},
                "edges": [["a", "b", "부품", [], {}]], "groups": {}}

    def outs(self, g, day, pit, mode="strict"):
        G = SR.Graph(g, as_of=day, pit=pit, pit_mode=mode)
        return sorted(e[1] for es in G.outs.values() for e in es), G

    def test_unknown_edge_excluded(self):
        g = self.base()
        pit = CFG.ledger_for(g, "2025-01-01")
        g["edges"].append(["a", "c", "부품", [], {}])               # 원장에 없는 선 (언제 알았는지 모름)
        got, G = self.outs(g, "2025-06-01", pit)
        self.assertEqual(got, ["b"])
        self.assertEqual(G.held["PIT_UNKNOWN_AVAILABILITY"], 1)

    def test_later_until_change_ignored(self):
        g = self.base()
        pit = CFG.ledger_for(g, "2025-01-01")
        before, _ = self.outs(g, "2025-06-01", pit)
        g2 = self.base()
        g2["edges"][0][4] = {"until": "2025-03"}                    # 나중에 '2025-03 에 끝남'이라고 적음
        CFG.update(pit, CFG.snapshot(lambda rel: json.dumps(g2) if rel == "data/graph.json" else None), "2026-12-01")
        after, _ = self.outs(g2, "2025-06-01", pit)
        self.assertEqual(after, before)                             # 그날엔 몰랐던 종료
        self.assertEqual(self.outs(g2, "2026-12-02", pit)[0], [])   # 안 뒤부터는 반영

    def test_group_change_no_new_past_edges(self):
        g = self.base()
        g["edges"] = [["a", "g", "부품", [], {}]]
        g["groups"] = {"g": ["b"]}
        pit = CFG.ledger_for(g, "2025-01-01")
        G0 = SR.Graph(g, as_of="2025-06-01", pit=pit)
        g2 = json.loads(json.dumps(g))
        g2["groups"]["g"] = ["b", "c"]                              # 나중에 c 가 묶음에 들어옴
        CFG.update(pit, CFG.snapshot(lambda rel: json.dumps(g2) if rel == "data/graph.json" else None), "2026-12-01")
        G1 = SR.Graph(g2, as_of="2025-06-01", pit=pit)
        self.assertEqual(sorted(G0.ins), sorted(G1.ins))
        self.assertNotIn("c", G1.ins)
        self.assertIn("c", SR.Graph(g2, as_of="2026-12-02", pit=pit).ins)

    def test_evidence_mode_separate(self):
        g = self.base()
        pit = CFG.ledger_for(g, "2026-11-07")
        self.assertEqual(self.outs(g, "2025-06-01", pit)[0], [])                       # STRICT: 원장 전엔 없음
        CFG.add_evidence(pit, {"a>b": {"g": "A", "first": "2024-05-01"}})
        self.assertEqual(self.outs(g, "2025-06-01", pit)[0], [])                       # STRICT 는 근거일을 안 씀
        self.assertEqual(self.outs(g, "2025-06-01", pit, mode="evidence")[0], ["b"])  # EVIDENCE(연구 전용)만
        with self.assertRaises(ValueError):
            CFG.edge_ok(pit, "a>b", "2025-06-01", mode="loose")

    def test_ledger_append_only_and_rebuild_deterministic(self):
        if CFG._git(T.ROOT, "rev-parse", "--is-shallow-repository").strip() == "true":
            self.skipTest("얕은 복제 (Actions) — 이력 재구성 시험은 전체 이력 사본에서")
        a = CFG.build(T.ROOT)
        b = CFG.build(T.ROOT)
        self.assertEqual(a, b)
        first = min(sp[0][0] for v in a["edges"].values() for sp in [v["spans"]])
        self.assertEqual(first, "2026-11-07")


class RealGraphInvariance(unittest.TestCase):
    """HEF-T01 F-011 — 실제 자료(사실·그래프·계약·매출처)로 track.targets 를 과거 사실 날짜에 돌리고
    미래 기각·미래 가용 관계·미래 매출처 공시를 넣어도 번짐 대상이 같은지 (PIT-008·009·010)"""

    @classmethod
    def setUpClass(cls):
        import copy
        import lead as L
        m, d = T.load(T.ROOT / "data/digest_month.json", {}), T.load(T.ROOT / "data/digest.json", {})
        facts = [dict(f, chain=ch) for ch, f in L.fact_list(m, d)]
        if not facts:
            raise unittest.SkipTest("사실 없음")
        facts.sort(key=lambda f: (SR.fact_day(f), f.get("id", "")))
        cls.facts = facts[:: max(1, len(facts) // 60)][:60]
        cls.all_facts = facts
        cls.graph = T.load(T.ROOT / "data/graph.json", {}) or {}
        cls.copy = copy

    def run_with(self, graph, pit=None):
        G_at = T.pit_world(graph, self.all_facts, pit=pit)
        is_ent = SR.make(graph, []).is_ent
        out = []
        for f in self.facts:
            day = SR.fact_day(f)
            if not day:
                continue
            out.append((f.get("id"), sorted(T.targets(G_at(day), f, is_ent), key=str)))
        return out

    def test_future_rejection_and_relations(self):
        base = self.run_with(self.graph)
        self.assertTrue(any(t for _, t in base))
        g = self.copy.deepcopy(self.graph)
        for e in g["edges"]:
            while len(e) < 5:
                e.append({} if len(e) == 4 else [])
            e[4] = dict(e[4] or {}, rej="2099-01-01")                 # 모든 선이 먼 미래에 기각
        ids = sorted({e[0] for e in g["edges"]})[:80]
        for a, b in zip(ids, ids[1:]):                                # 미래에야 공개되는 새 관계
            g["edges"].append([a, b, "부품", [], {"avail": "2099-01-01"}])
        self.assertEqual(self.run_with(g), base)

    def test_positive_control_past_rejection(self):
        """양성 대조: 구성 원장에 '과거에 이미 기각'을 적으면 번짐이 줄어야 한다 (원장이 판정에 실제로 쓰이는지).
        실제 원장은 관계선이 2026-11-07 부터라 과거 사실 대부분이 비어 있으므로, 같은 그래프가 2000년부터 있었다고 본 원장으로 비교"""
        pit0 = CFG.ledger_for(self.graph, "2000-01-01")
        base = self.run_with(self.graph, pit=pit0)
        self.assertTrue(any(t for _, t in base))
        g = self.copy.deepcopy(self.graph)
        for e in g["edges"]:
            while len(e) < 5:
                e.append({} if len(e) == 4 else [])
            e[4] = dict(e[4] or {}, rej="2020-01-01")                 # 모든 사실 날짜 전에 기각 → 번짐이 줄어야
        self.assertNotEqual(self.run_with(g, pit=CFG.ledger_for(g, "2000-01-01")), base)

    def test_strict_real_ledger_holds_pre_ledger_relations(self):
        """STRICT_OPERATIONAL: 실제 원장에서 관계선이 처음 들어온 2026-11-07 전 날짜에는 관계선을 쓰지 않는다"""
        G = SR.Graph(self.graph, as_of="2026-10-01")
        self.assertEqual(sum(len(v) for v in G.outs.values()), 0)
        self.assertGreater(G.held["PIT_UNKNOWN_AVAILABILITY"], 1000)
        G2 = SR.Graph(self.graph, as_of="2026-12-01")
        self.assertGreater(sum(len(v) for v in G2.outs.values()), 1000)
