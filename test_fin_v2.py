"""tools/fin_v2.py (조건 검색 재무 v2) 테스트 — 인터넷 없이 돈다.

  python -m unittest -q test_fin_v2.py
"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import fin_v2 as F  # noqa: E402

NOW = dt.date(2026, 11, 28)


def labels(n, last=(2026, 3)):
    y, q = last
    out = []
    for _ in range(n):
        out.append("%dQ%02d" % (q, y % 100))
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    return out[::-1]


def card(rows, ttm=None, bs=None, bs_x=None, shares=None, cur="KRW", src="dart"):
    fin = {"src": src, "cur": cur, "qhist": [dict(zip(("p", "rev", "op", "ni"), r)) for r in rows]}
    for k, v in (("ttm", ttm), ("bs", bs), ("bs_x", bs_x), ("shares", shares)):
        if v is not None:
            fin[k] = v
    return {"quarters": {"cur": cur, "rows": fin["qhist"][-5:]}, "_fin": fin}


def flat(n=16, rev=100.0, op=10.0, ni=8.0, grow=0.0):
    """n분기, 분기마다 grow 만큼 매출·이익이 는다"""
    ps = labels(n)
    return [(p, rev * (1 + grow) ** i, op * (1 + grow) ** i, ni * (1 + grow) ** i) for i, p in enumerate(ps)]


BS = {"assets": 1000.0, "liab": 400.0, "equity": 600.0, "cash": 100.0}


class Series(unittest.TestCase):
    def test_ttm_needs_four_consecutive_quarters(self):
        q = [{"p": p, "rev": 1.0} for p in ("1Q26", "2Q26", "3Q26", "4Q26")]
        self.assertEqual(F.ttm_series(q, "rev"), [("4Q26", 4.0)])
        gap = [{"p": p, "rev": 1.0} for p in ("1Q25", "2Q25", "4Q25", "1Q26", "2Q26")]
        self.assertEqual(F.ttm_series(gap, "rev"), [])                       # 3Q25 가 빠지면 못 만든다
        miss = [{"p": p, "rev": (None if p == "2Q26" else 1.0)} for p in ("1Q26", "2Q26", "3Q26", "4Q26")]
        self.assertEqual(F.ttm_series(miss, "rev"), [])

    def test_ago(self):
        self.assertEqual(F._ago("1Q26"), "1Q25")
        self.assertEqual(F._ago("3Q26", 1), "2Q26")
        self.assertEqual(F._ago("1Q26", 1), "4Q25")


class Metrics(unittest.TestCase):
    def test_general_company(self):
        rows = flat(16, grow=0.02)
        last = rows[-1][0]
        c = card(rows, bs=BS,
                 ttm={"end": last, "cfo": 60.0, "capex": 20.0, "capex_int": 5.0, "lease_pay": 3.0, "int_paid": 2.0,
                      "int_cls": "fin", "dna": 15.0, "tax": 9.0, "pretax": 45.0, "int_exp": 4.0, "ni_parent": 30.0},
                 bs_x={"debt": 200.0, "lease_liab": 30.0, "equity_parent": 500.0},
                 shares={"date": "20260930", "common": 1000, "common_treasury": 100, "common_float": 900, "pref": 100})
        it = F.metrics(c, ["semi"], {"c": 50000, "u": "KRW"}, NOW, cid="x")
        m, v = it["m"], it["v"]
        rev = sum(r[1] for r in rows[-4:])
        op = sum(r[2] for r in rows[-4:])
        rev4 = sum(r[1] for r in rows[-8:-4])
        op4 = sum(r[2] for r in rows[-8:-4])
        self.assertEqual(it["tpl"], "G")
        self.assertAlmostEqual(m["opm"], op / rev)
        self.assertAlmostEqual(m["revg"], rev / rev4 - 1)
        self.assertAlmostEqual(m["opd"], (op - op4) / rev4)
        fcf = 60 - 20 - 5 - 3 - 2                                                  # 재무활동 이자도 뺀다
        self.assertAlmostEqual(m["fcf"], fcf)
        self.assertAlmostEqual(m["fcfm"], fcf / rev)
        ni = sum(r[3] for r in rows[-4:])
        self.assertAlmostEqual(m["accr"], (ni - 60) / 1000)
        self.assertAlmostEqual(m["roic"], op * (1 - 0.2) / (600 + 200 + 30 - 100))  # 실효세율 9/45
        self.assertAlmostEqual(m["ndebitda"], (200 + 30 - 100) / (op + 15))
        self.assertAlmostEqual(m["icov"], op / 4)
        self.assertAlmostEqual(m["roe"], 30 / 500)
        # 가치: 유통 보통주 900주 × 5만원 = 4,500만원 = 0.45억원, 이익은 보통주 몫 900/1000
        self.assertAlmostEqual(v["mcap"], round(0.45))
        self.assertAlmostEqual(it["frac"], 0.9)
        self.assertAlmostEqual(v["ep"], 30 * 0.9 / 0.45)
        self.assertEqual(v["ep_cyc_q"], 16)
        self.assertNotIn("sh_issued", it["flags"])
        self.assertIn("opm", it["ts"])

    def test_order_based_uses_debt_without_advances(self):
        rows = flat(12)
        c = card(rows, bs={"assets": 1000.0, "liab": 800.0, "equity": 200.0, "cash": 150.0},
                 bs_x={"debt": 100.0, "contract_liab": 300.0, "contract_asset": 50.0})
        it = F.metrics(c, ["ship"], None, NOW)
        self.assertEqual(it["tpl"], "O")                                          # 계약자산 50/400 ≥ 0.08
        sw = card(rows, bs=BS, bs_x={"debt": 0.0, "contract_liab": 300.0})       # 선수 수익만 큰 구독 소프트웨어
        self.assertEqual(F.metrics(sw, ["software"], None, NOW)["tpl"], "G")
        self.assertAlmostEqual(it["m"]["debt_xadv"], (800 - 300) / 200)          # 선수금 뺀 부채비율 2.5 (그냥은 4.0)
        self.assertAlmostEqual(it["m"]["ncash"], (150 - 100) / 1000)
        self.assertIn("opm_min", it["m"])

    def test_templates(self):
        rows = flat(12)
        self.assertEqual(F.metrics(card(rows, bs=BS), ["reit"], None, NOW)["tpl"], "R")
        self.assertEqual(F.metrics(card(rows, bs=BS), ["finance"], None, NOW, cid="kbfg", cfg={"F": ["kbfg"]})["tpl"], "F")
        self.assertEqual(F.metrics(card(rows, bs=BS), ["finance"], None, NOW, cid="sec", cfg={"F": ["kbfg"]})["tpl"], "G")
        loss = flat(12, op=-5.0, ni=-6.0)
        it = F.metrics(card(loss, bs=BS, ttm={"end": loss[-1][0], "cfo": -20.0, "capex": 4.0}), ["pharma"], None, NOW)
        self.assertEqual(it["tpl"], "L")
        self.assertAlmostEqual(it["m"]["runway"], 100 / (24 / 4))                 # 현금 100 ÷ 분기당 6 소진
        self.assertIn("loss", it["flags"])

    def test_stale_numbers_not_scored(self):
        rows = [(p, 100.0, 10.0, 8.0) for p in labels(6, last=(2014, 4))]
        it = F.metrics(card(rows), ["finance"], None, NOW)
        self.assertEqual(it["flags"], ["qold"])
        self.assertNotIn("tpl", it)

    def test_ttm_period_mismatch_drops_cash_metrics(self):
        rows = flat(12)
        it = F.metrics(card(rows, bs=BS, ttm={"end": "1Q20", "cfo": 60.0, "capex": 20.0}), ["semi"], None, NOW)
        self.assertIn("ttm_mis", it["flags"])
        self.assertNotIn("fcfm", it["m"])

    def test_flags(self):
        rows = flat(12)
        rows[-5] = (rows[-5][0], 100.0, -3.0, -3.0)                               # 1년 전 같은 분기 적자
        it = F.metrics(card(rows, bs=BS), ["semi"], None, NOW)
        self.assertIn("turn", it["flags"])
        self.assertNotIn("turn", F.metrics(card(flat(12), bs=BS), ["semi"], None, NOW)["flags"])
        spike = flat(16)
        spike[-1] = (spike[-1][0], 100.0, 40.0, 30.0)                             # 이번 분기만 이익률 40%
        self.assertIn("unexpl", F.metrics(card(spike, bs=BS), ["semi"], None, NOW)["flags"])

    def test_issued_shares_fallback_is_flagged(self):
        c = card(flat(12), bs=BS)
        c["stock"] = {"rows": [["발행주식 수 (9.30)", "보통 1,000,000"]]}
        it = F.metrics(c, ["semi"], {"c": 10000, "u": "KRW"}, NOW)
        self.assertIn("sh_issued", it["flags"])
        self.assertAlmostEqual(it["v"]["mcap"], 100)


class Ranking(unittest.TestCase):
    def test_pct_map_ties(self):
        p = F.pct_map([("a", 1), ("b", 2), ("c", 2), ("d", 3)])
        self.assertEqual(p, {"a": 12.5, "b": 50.0, "c": 50.0, "d": 87.5})

    def test_shrinkage_toward_template(self):
        items = {"c%d" % i: {"tpl": "G", "m": {"opm": i / 100}} for i in range(12)}
        member = {cid: (["tiny"] if cid in ("c0", "c11") else ["big"]) for cid in items}
        s = F.cs_scores(items, member, "opm", 1, "G")
        # c11: 산업 'tiny' (2곳) 안에서 1등(75) · 전체에서 1등(95.8) → (2×75 + 8×95.8)/10
        self.assertAlmostEqual(s["c11"], (2 * 75 + 8 * (11.5 / 12 * 100)) / 10)
        low = F.cs_scores(items, member, "opm", -1, "G")                           # 작을수록 좋은 지표
        self.assertAlmostEqual(low["c11"], 100 - s["c11"])

    def test_financial_subtypes_ranked_inside_first(self):
        cfg = {"F": {"bank": ["b%d" % i for i in range(8)], "ins": ["i%d" % i for i in range(4)]}}
        items = {}
        for cid in cfg["F"]["bank"] + cfg["F"]["ins"]:
            it = F.metrics(card(flat(12), bs=BS), ["finance"], None, NOW, cid=cid, cfg=cfg)
            items[cid] = it
        self.assertEqual(items["i0"]["grp"], "ins")
        for i in range(8):
            items["b%d" % i]["m"]["capr"] = 0.06 + i * 0.002                     # 은행 자본비율 6~7%
        for i in range(4):
            items["i%d" % i]["m"]["capr"] = 0.10 + i * 0.05                      # 보험 10~25%
        F.score_all(items, {cid: ["finance"] for cid in items})
        # 보험 중 가장 낮은 i0 도 은행보다 자본비율이 높지만, 보험 안에서 꼴찌라 은행 1등보다 낮게 나온다
        self.assertLess(items["i0"]["cs"]["capr"], items["b7"]["cs"]["capr"])

    def test_small_template_not_ranked(self):
        items = {"c%d" % i: {"tpl": "R", "m": {"ffom": i}} for i in range(5)}
        self.assertEqual(F.cs_scores(items, {}, "ffom", 1, "R"), {})

    def test_score_needs_two_level_axes(self):
        items = {}
        for i in range(20):
            items["c%d" % i] = {"tpl": "G", "m": {"opm": i, "fcfm": i, "revg": i}, "ts": {}, "v": {}, "flags": []}
        items["only"] = {"tpl": "G", "m": {"opm": 5, "revg": 5}, "ts": {}, "v": {}, "flags": []}
        F.score_all(items, {})
        self.assertIsNotNone(items["c19"].get("fin"))
        self.assertEqual(items["c19"]["g_fin"], 5)
        self.assertEqual(items["c0"]["g_fin"], 1)
        self.assertIsNone(items["only"].get("fin"))                                # 수준 축이 1개뿐

    def test_pb_roe_residual(self):
        items = {}
        for i in range(12):
            roe = 0.05 + i * 0.01
            pb = 0.3 + 5 * roe                                                     # 선 위에 정확히
            items["b%d" % i] = {"tpl": "F", "m": {"roe": roe}, "v": {"pb": pb}}
        items["b0"]["v"]["pb"] = 0.2                                               # 같은 ROE 보다 싸게
        F.pb_roe_residual(items)
        self.assertGreater(items["b0"]["v"]["pbroe"], 0)
        self.assertLess(items["b5"]["v"]["pbroe"], items["b0"]["v"]["pbroe"])


class Build(unittest.TestCase):
    def test_build_end_to_end(self):
        cards, member, prices = {}, {}, {}
        for i in range(15):
            rows = flat(16, op=5.0 + i, grow=0.01 * i)
            cards["k%d" % i] = card(rows, bs=BS, ttm={"end": rows[-1][0], "cfo": 30.0 + i, "capex": 10.0, "dna": 5.0,
                                                      "ni_parent": 20.0 + i},
                                    bs_x={"debt": 100.0}, shares={"common": 1000000, "common_float": 1000000})
            member["k%d" % i] = ["semi"]
            prices["k%d" % i] = {"c": 10000 + 1000 * i, "u": "KRW"}
        out, meta = F.build(cards, member, prices, NOW)
        self.assertEqual(meta["templates"], {"G": 15})
        self.assertEqual(meta["scored"], 15)
        self.assertEqual(meta["valued"], 15)
        self.assertIn("g_fin", out["k14"])
        self.assertIn("ep", out["k14"]["vcs"])
        self.assertEqual(meta["rules"]["version"], F.RULES["version"])


if __name__ == "__main__":
    unittest.main()


import fin_snap  # noqa: E402
import screen_eval_v2 as EV  # noqa: E402


class Snap(unittest.TestCase):
    def test_snapshot_added_once_per_quarter(self):
        fin = {"src": "dart", "cur": "KRW", "filed": "2026-11-14", "ttm": {"end": "3Q26", "cfo": 10.0},
               "bs_x": {"debt": 5.0}, "qhist": []}
        book = {}
        self.assertEqual(fin_snap.update(book, {"a": {"_fin": fin}, "b": {"_fin": {"src": "dart"}}}, "2026-11-28"), 1)
        self.assertEqual(book["a"][0]["t"], "2026-11-14")
        self.assertEqual(book["a"][0]["bx"], {"debt": 5.0})
        self.assertEqual(fin_snap.update(book, {"a": {"_fin": fin}}, "2026-12-05"), 0)       # 같은 분기·같은 값은 다시 안 씀
        fin2 = dict(fin, filed=None, ttm={"end": "4Q26", "cfo": 12.0}, qhist=[{"p": "4Q26", "f": "2027-03-10"}])
        fin_snap.update(book, {"a": {"_fin": fin2}}, "2027-03-20")
        self.assertEqual([r["t"] for r in book["a"]], ["2026-11-14", "2027-03-10"])   # 접수일 없으면 그 분기 f

    def test_revision_appended_not_overwritten(self):
        """2026-12-01: 같은 분기 값이 바뀌면 예전 줄은 두고 새 판을 덧붙인다 (정정 공시·수집기 개선)"""
        fin = {"src": "dart", "cur": "KRW", "filed": "2026-11-14", "ttm": {"end": "3Q26", "cfo": 10.0}, "qhist": []}
        book = {}
        fin_snap.update(book, {"a": {"_fin": fin}}, "2026-11-28")
        sh = dict(fin, shares={"common": 100})                                         # 같은 공시, 주식 수를 나중에 읽음
        self.assertEqual(fin_snap.update(book, {"a": {"_fin": sh}}, "2026-12-06"), 1)
        fix = dict(sh, filed="2026-12-10", ttm={"end": "3Q26", "cfo": 9.0})              # 정정 공시
        fin_snap.update(book, {"a": {"_fin": fix}}, "2026-12-13")
        a = book["a"]
        self.assertEqual([(r["ttm"]["cfo"], r.get("v"), r.get("why")) for r in a],
                         [(10.0, None, None), (10.0, 2, "collect"), (9.0, 3, "filing")])
        self.assertEqual(a[1]["diff"], ["sh"])
        self.assertEqual(fin_snap.as_of(a, "2026-12-01")[0]["ttm"]["cfo"], 10.0)
        self.assertEqual(fin_snap.as_of(a, "2026-12-01")[0].get("sh"), {"common": 100})   # 공시상으로는 그날 있었다
        self.assertIsNone(fin_snap.as_of(a, "2026-12-01", strict=True)[0].get("sh"))      # 우리가 본 건 12-06
        self.assertEqual(fin_snap.as_of(a, "2026-12-11")[0]["ttm"]["cfo"], 9.0)
        self.assertEqual(fin_snap.update(book, {"a": {"_fin": fix}}, "2026-12-20"), 0)


class EvalV2(unittest.TestCase):
    def test_pit_card_drops_future_and_snapshot_values(self):
        c = card(flat(8), bs=BS, ttm={"end": "3Q26", "cfo": 1.0}, bs_x={"debt": 1.0})
        c["_fin"]["qhist"][-1]["f"] = "2026-11-14"
        c["id"] = "t_pitcard"
        import fin_ledger as FL                       # HEF-T01 F-007: pit_card 는 카드 qhist 가 아니라 판본 원장을 읽는다
        book = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(book, "t_pitcard", c["_fin"], "2026-11-14")
        saved = FL._BOOK.get(str(FL.PATH))
        FL._BOOK[str(FL.PATH)] = book
        self.addCleanup(lambda: FL._BOOK.__setitem__(str(FL.PATH), saved) if saved is not None else FL._BOOK.pop(str(FL.PATH), None))
        p = EV.pit_card(c, "2026-11-14")
        self.assertNotIn("3Q26", [r["p"] for r in p["_fin"]["qhist"]])                  # 접수일 당일은 아직 모름
        self.assertIn("3Q26", [r["p"] for r in EV.pit_card(c, "2026-11-15")["_fin"]["qhist"]])
        self.assertIsNone(p["_fin"]["ttm"])
        self.assertIsNone(p["_fin"]["bs_x"])
        old = [r["p"] for r in EV.pit_card(c, "2026-08-01")["_fin"]["qhist"]]
        self.assertEqual(old, [])                    # HEF-T01 F-007: 접수일(f) 없는 분기는 짐작(분기 끝+45일)하지 않고 쓰지 않는다

    def test_known_by_uses_value_filing_date(self):
        """HEF-T01 F-007 · T02 PIT-004/006: 그 값이 실린 공시 접수일 다음 날부터만. 정정 값은 정정일부터"""
        import screen_eval as E1
        self.assertFalse(E1.known_by({"p": "1Q26"}, "2026-12-01"))                   # f 없음 → 모름
        self.assertFalse(E1.known_by({"p": "1Q26", "f": "2026-05-15"}, "2026-05-15"))  # 당일은 아직
        self.assertTrue(E1.known_by({"p": "1Q26", "f": "2026-05-15"}, "2026-05-16"))
        # 원래 5/15 에 나왔지만 값은 9/1 정정본(f=9/1) → 6/1 에는 쓰지 않는다 (예전 v1 은 분기 끝+45일=5/15 부터 썼다)
        self.assertFalse(E1.known_by({"p": "1Q26", "f": "2026-09-01", "op": 80}, "2026-06-01"))

    def test_fin_snap_strict_drops_unseen_rows(self):
        rows = [{"t": "2026-05-15", "end": "1Q26", "v": 1, "ttm": {"cfo": 1.0}},                      # seen 없음 (옛 기록)
                {"t": "2026-08-14", "end": "2Q26", "v": 1, "seen": "2026-12-01", "ttm": {"cfo": 2.0}}]
        self.assertEqual([r["end"] for r in fin_snap.as_of(rows, "2026-12-02")], ["1Q26", "2Q26"])
        self.assertEqual([r["end"] for r in fin_snap.as_of(rows, "2026-12-02", strict=True)], ["2Q26"])
        self.assertEqual(fin_snap.as_of(rows, "2026-11-30", strict=True), [])                       # 우리가 본 날 전

    def test_neutral_and_boot(self):
        n = EV.neutral({"a": 5.0, "b": 1.0, "c": 3.0, "d": 9.0}, {"a": ["x"], "b": ["x"], "c": ["x"], "d": ["y"]})
        self.assertEqual(n, {"a": 2.0, "b": -2.0, "c": 0.0})                             # 산업 y 는 3곳 미만이라 빠짐
        ci = EV.block_boot([1.0] * 10)
        self.assertEqual(ci, [1.0, 1.0])
        self.assertIsNone(EV.block_boot([1.0]))


class PitShares(unittest.TestCase):
    """HEF-T01 F-003 (PLN-001 §3.1): 그날 관측 종가 × 그날까지 공시된 주식 수. 판정은 그날 관측 기록에 고정된 것만 본다.
    미래 주식 수·미래 보고서·나중 감시 기록은 적격성·값에 쓰지 않고, 가격 조정 비율로 주식 수를 고치지 않는다 (CEO 조건 1)"""
    BASE = [{"t": "2024-11-14", "end": "2024-09-30", "n": 1_000_000, "src": "dart"}]
    DAY = "2025-01-02"

    def po(self, day=None, c=50000.0, cs="2024-06-01", at=None):
        day = day or self.DAY
        e = {"c": c, "at": (at or day) + "T07:40:00+00:00"}
        if cs:
            e["cs"] = cs
        return {"cos": {"x": {day: e}}}

    def basis(self, rows, day=None, adj=50000.0, pb=None, po=None):
        import pit_shares as PS
        day = day or self.DAY
        return PS.basis(rows, day, pb=pb or {"events": {}}, cid="x", po=po if po is not None else self.po(day), adj=adj)

    def per(self, rows, day=None, price=50000, **k):
        import screen
        b = self.basis(rows, day, adj=float(price), **k)
        if not b["ok"]:
            return b["why"]
        card = {"quarters": {"cur": "KRW", "rows": [{"p": "%dQ24" % q, "f": "2024-12-01", "ni": 25.0} for q in (1, 2, 3, 4)]},
                "stock": {"rows": [["발행주식", "보통 %d주" % round(b["issued"])]]}, "_fin": {}}
        return screen.valuation(card, {"c": price, "u": "KRW"}).get("per")

    def test_unavailable_and_same_day(self):
        rows = [{"t": "2024-03-15", "end": "2023-12-31", "n": 1_000_000, "src": "dart"}]
        self.assertEqual(self.basis(rows, "2024-03-15")["why"], "PIT_SHARES_UNAVAILABLE")   # 공시 당일은 아직 모름
        self.assertEqual(self.basis([])["why"], "PIT_SHARES_UNAVAILABLE")
        self.assertEqual(self.basis(rows, "2025-06-02")["why"], "PIT_SHARES_STALE")

    def test_normal_calculation(self):
        """정상 계산 가능성 (CEO 조건 6): 관측 종가 + 연속 감시가 기준일을 덮음 → PER 계산됨"""
        self.assertEqual(self.per(self.BASE), 5.0)
        self.assertEqual(self.basis(self.BASE)["route"], "obs")

    def test_no_observation_holds(self):
        self.assertEqual(self.basis(self.BASE, po={"cos": {}})["why"], "PIT_PRICE_BASIS_UNPROVEN")
        self.assertEqual(self.basis(self.BASE, adj=None)["why"], "PIT_PRICE_BASIS_UNPROVEN")

    def test_audit_counterexample_future_double(self):
        fut = self.BASE + [{"t": "2027-03-15", "end": "2026-12-31", "n": 2_000_000, "src": "dart"}]
        self.assertEqual(self.basis(self.BASE), self.basis(fut))

    def test_audit_counterexample_future_one_percent(self):
        fut = self.BASE + [{"t": "2027-03-15", "end": "2026-12-31", "n": 1_010_000, "src": "dart"}]
        self.assertEqual(self.basis(self.BASE), self.basis(fut))

    def test_future_split_keeps_market_cap(self):
        """미래 2:1 분할 → 원천이 그날 수정주가를 25,000 으로 고침. 관측 종가(50,000)는 그대로 → 시가총액·PER 불변"""
        fut = self.BASE + [{"t": "2027-03-15", "end": "2026-12-31", "n": 2_000_000, "src": "dart"}]
        pb = {"events": {"x": [{"ex": "2027-02-01", "k": 2.0, "seen": "2027-02-02"}]}}
        self.assertEqual(self.per(self.BASE), self.per(fut, price=25000, pb=pb))

    def test_pre_monitor_invariant_to_future_report(self):
        """재감사 v1.3 003-pre-monitor: 연속 감시가 기준일을 못 덮으면 보류. 사이 보고서를 더해도 판정 불변"""
        late = self.po(cs="2026-12-04")
        mid = self.BASE + [{"t": "2025-08-14", "end": "2025-06-30", "n": 2_000_000, "src": "dart"}]
        self.assertEqual(self.per(self.BASE, po=late), "PIT_PRICE_BASIS_UNPROVEN")
        self.assertEqual(self.per(mid, po=late), "PIT_PRICE_BASIS_UNPROVEN")
        self.assertEqual(self.per(self.BASE, po=self.po(cs=None)), "PIT_PRICE_BASIS_UNPROVEN")

    def test_small_change_not_inferred(self):
        """재감사 v1.3 003-small-unproven-adjustment: 1% 변화를 '가격 조정 아님'으로 추론하지 않는다"""
        rows = self.BASE + [{"t": "2025-08-14", "end": "2025-06-30", "n": 1_010_000, "src": "dart"}]
        d = "2025-09-01"
        self.assertEqual(self.basis(rows, d, po=self.po(d, cs="2026-12-04"))["why"], "PIT_PRICE_BASIS_UNPROVEN")
        self.assertEqual(self.basis(rows, d, po=self.po(d))["issued"], 1_010_000)       # 덮이면 그날 보고서 주식 수

    def test_capital_event_between_report_and_day_holds(self):
        """CEO 조건 1: 보고서 기준일 뒤 가격 조정 사건이 그 관측 전에 잡혔으면 k 로 주식 수를 고치지 않고 보류"""
        pb = {"events": {"x": [{"ex": "2024-11-01", "k": 2.0, "seen": "2024-11-01"}]}}
        self.assertEqual(self.per(self.BASE, pb=pb), "PIT_SHARES_CAPITAL_EVENT")

    def test_unit_jump_quarantined(self):
        """실측 단위 오류(SEC 표지 ×1,000,000): 직전 보고서 대비 20배 넘게 변한 행은 쓰지 않는다. 미래 행은 비교에 안 씀"""
        bad = self.BASE + [{"t": "2024-12-20", "end": "2024-12-15", "n": 1_000_000 * 10**6, "src": "sec"}]
        self.assertEqual(self.basis(bad)["why"], "PIT_SHARES_UNIT_SUSPECT")
        fut = self.BASE + [{"t": "2025-02-01", "end": "2025-01-20", "n": 1_000_000 * 10**6, "src": "sec"}]
        self.assertTrue(self.basis(fut)["ok"])                                   # 그날 뒤 행이면 영향 없음

    def test_later_monitoring_records_do_not_change_past(self):
        """나중 회차의 끊김·사건 기록은 그날 관측에 고정된 판정을 바꾸지 않는다"""
        a = self.basis(self.BASE)
        pb = {"events": {"x": [{"ex": "2024-12-01", "k": 2.0, "seen": "2025-03-01"}]},     # 그날 뒤에야 잡힌 사건
              "gaps": {"x": [{"from": "2025-02-01", "to": "2025-03-01", "why": "no_overlap"}]}}
        self.assertEqual(self.basis(self.BASE, pb=pb), a)


class PitCardShareClass(unittest.TestCase):
    """재감사 v1.3 003-future-preferred: 주식 종류는 그날까지의 이력 행으로만. 지금 카드 우선주 여부를 보지 않는다"""

    def run_card(self, card_pref, row):
        import pit_shares as PS
        saved = PS.at
        po = {"cos": {"x": {"2025-01-02": {"c": 100.0, "at": "2025-01-02T07:40:00+00:00", "cs": "2024-01-01"}}}}
        PS.at = lambda cid, day, adj=None, **k: PS.basis([row], day, pb={"events": {}}, cid="x", po=po, adj=adj)
        EV.HOLD.clear()
        try:
            card = {"id": "x", "_fin": {"shares": {"common": 1000, "pref": card_pref}}, "quarters": {"rows": []}}
            return EV.pit_card(card, "2025-01-02", adj=100.0)["_fin"]["shares"], dict(EV.HOLD)
        finally:
            PS.at = saved

    def test_no_class_history_holds_regardless_of_card(self):
        row = {"t": "2024-11-14", "end": "2024-09-30", "n": 1_000_000, "src": "dart"}
        a = self.run_card(0, row)
        b = self.run_card(500, row)                                   # 나중에 우선주가 생긴 카드
        self.assertEqual(a, b)
        self.assertEqual(a, (None, {"PIT_SHARE_CLASS_UNAVAILABLE": 1}))

    def test_class_history_used(self):
        row = {"t": "2024-11-14", "end": "2024-09-30", "n": 1_000_000, "src": "dart", "pref": 300, "pref_treasury": 100}
        sh, hold = self.run_card(999, row)
        self.assertEqual((sh["common"], sh["pref"], hold), (1_000_000, 200, {}))


class IndustryAsOf(unittest.TestCase):
    """HEF-T01 F-011 (PLN-001 §3.3): 성적표의 산업 소속은 구성 판본 원장에서 그날 전에 있던 것만"""

    def test_chains_at(self):
        import screen_eval as SE
        pit = {"industry": {"a": {"semi": [["2026-11-08", None]]}, "b": {"semi": [["2025-01-01", "2026-01-01"]]}}}
        ch = [{"id": "semi", "companies": ["a", "b", "c"]}]
        SE.IND_HOLD.clear()
        self.assertEqual(SE.chains_at(ch, "2025-06-01", pit=pit)[0]["companies"], ["b"])
        self.assertEqual(SE.chains_at(ch, "2026-12-01", pit=pit)[0]["companies"], ["a"])   # b 는 빠졌고, c 는 원장에 없음
        self.assertEqual(SE.IND_HOLD["PIT_INDUSTRY_UNKNOWN"], 4)


class PriceBasisMonitor(unittest.TestCase):
    """HEF-T01 F-003: 원천의 소급 가격 조정 감시"""

    def test_detect_adjust(self):
        import price_basis as PB
        d = ["2026-01-%02d" % i for i in range(1, 21)]
        old = [100.0] * 20
        new = [(x, 50.0 if x < "2026-01-15" else 100.0) for x in d]
        self.assertEqual(PB.detect(d, old, new), ("adjust", "2026-01-15", 2.0))

    def test_detect_split_right_after(self):
        """분할 직후 수집: 저장 날짜 전부 1/2 → ex = 저장된 마지막 날 다음 첫 새 날짜"""
        import price_basis as PB
        d = ["2026-01-%02d" % i for i in range(1, 21)]
        new = [(x, 50.0) for x in d] + [("2026-01-21", 49.0)]
        self.assertEqual(PB.detect(d, [100.0] * 20, new), ("adjust", "2026-01-21", 2.0))
        self.assertEqual(PB.detect(d, [100.0] * 20, [(x, 50.0) for x in d]), ("adjust", "2026-01-21", 2.0))

    def test_detect_none_and_last_two_days(self):
        import price_basis as PB
        d = ["2026-01-%02d" % i for i in range(1, 21)]
        old = [100.0] * 20
        new = [(x, 101.0 if x >= "2026-01-19" else 100.0) for x in d]   # 마지막 이틀(장중) 차이는 보지 않음
        self.assertEqual(PB.detect(d, old, new), ("no_change",))

    def test_detect_isolated_correction(self):
        import price_basis as PB
        d = ["2026-01-%02d" % i for i in range(1, 21)]
        new = [(x, 120.0 if x == "2026-01-05" else 100.0) for x in d]
        self.assertEqual(PB.detect(d, [100.0] * 20, new)[0], "correction")

    def test_record_once_and_factor(self):
        import price_basis as PB
        b = PB.load(path="/nonexistent")
        self.assertTrue(PB.record(b, "x", ("adjust", "2026-01-15", 2.0), "2026-01-16"))
        self.assertTrue(PB.record(b, "x", ("adjust", "2026-01-15", 2.0), "2026-01-17"))     # 결정적 판정
        self.assertEqual(len(b["events"]["x"]), 1)                                          # 사건은 한 번만
        self.assertEqual(PB.factor_after(b, "x", "2026-01-14"), 2.0)
        self.assertEqual(PB.factor_after(b, "x", "2026-01-15"), 1.0)

    def test_subthreshold_adjust_is_adjust(self):
        """재감사 v1.3 003-subthreshold-adjustment: 0.8% 같은 비율 구간은 '값 정정'이 아니라 조정"""
        import price_basis as PB
        d = ["2025-01-%02d" % i for i in range(1, 13)]
        old = [50000.0 + 100 * i for i in range(12)]
        new = [(d[i], round(old[i] / 1.008) if i < 8 else old[i]) for i in range(12)]
        r = PB.detect(d, old, new)
        self.assertEqual(r[:2], ("adjust", "2025-01-09"))
        self.assertAlmostEqual(r[2], 1.008, places=4)

    def test_no_overlap_is_unknown_and_not_monitoring(self):
        """재감사 v1.3 003-no-overlap: 비교할 날짜가 없으면 판정 불가 → 끊김 기록, 감시 시작으로 치지 않음"""
        import price_basis as PB
        b = PB.load(path="/nonexistent")
        r = PB.detect(["2025-01-01"], [100.0], [("2025-02-01", 100.0)])
        self.assertEqual(r[:2], ("unknown", "no_overlap"))
        ok = PB.record(b, "x", r, "2025-02-02")
        PB.start(b, ["x"], "2025-02-02", decisive=ok)
        self.assertFalse(ok)
        self.assertNotIn("x", b["monitored_since"])
        self.assertEqual(b["gaps"]["x"][0]["why"], "no_overlap")

    def test_chain(self):
        """연속 감시: 결정적 첫 비교는 (지난 저장 마지막 날, 오늘], 판정 불가면 끊기고 다음 결정적 회차부터 다시"""
        import price_basis as PB
        b = PB.load(path="/nonexistent")
        PB.record(b, "x", ("no_change",), "2025-01-20", last_stored="2025-01-17")
        self.assertEqual(PB.chain_since(b, "x"), "2025-01-17")
        PB.record(b, "x", ("adjust", "2025-01-22", 2.0), "2025-01-22", last_stored="2025-01-20")
        self.assertEqual(PB.chain_since(b, "x"), "2025-01-17")            # 이어짐
        PB.record(b, "x", ("unknown", "no_overlap", []), "2025-02-01", last_stored="2025-01-22")
        self.assertIsNone(PB.chain_since(b, "x"))
        PB.record(b, "x", ("no_change",), "2025-02-03", last_stored="2025-01-31")
        self.assertEqual(PB.chain_since(b, "x"), "2025-01-31")            # 끊긴 뒤 새 사슬

    def test_gap_blocks_earlier_days(self):
        import price_basis as PB
        b = PB.load(path="/nonexistent")
        PB.start(b, ["x"], "2025-01-10")
        PB.record(b, "x", ("no_change",), "2025-01-20")
        self.assertEqual(PB.proven(b, "x", "2025-01-15"), (True, ""))
        PB.record(b, "x", ("unknown", "multi_step", []), "2025-02-01")
        self.assertFalse(PB.proven(b, "x", "2025-01-15")[0])          # 끊긴 구간 앞 날짜는 입증 불가
        self.assertTrue(PB.proven(b, "x", "2025-02-01")[0])           # 끊김이 끝난 날부터는 다시
        self.assertFalse(PB.proven(b, "x", "2025-01-05")[0])          # 감시 시작 전

    def test_multi_step_unknown(self):
        import price_basis as PB
        d = ["2025-01-%02d" % i for i in range(1, 13)]
        old = [50000.0] * 12
        new = [(d[i], 25000.0 if i < 5 else (50000.0 / 1.1 if i < 10 else 50000.0)) for i in range(12)]
        self.assertEqual(PB.detect(d, old, new)[:2], ("unknown", "multi_step"))

    def test_rounding_tolerance(self):
        """소수 둘째 자리 반올림 차이는 조정이 아니다"""
        import price_basis as PB
        d = ["2025-01-%02d" % i for i in range(1, 11)]
        old = [12.34] * 10
        new = [(x, 12.35 if x < "2025-01-08" else 12.34) for x in d]
        self.assertEqual(PB.detect(d, old, new), ("no_change",))       # 반올림 한 단위 안 (영향도 반올림 오차 이하)
        new2 = [(x, 12.36 if x < "2025-01-08" else 12.34) for x in d]   # 0.16%: 반올림 2단위 → 조정과 구별 못 함
        self.assertEqual(PB.detect(d, old, new2)[:2], ("unknown", "below_rounding"))
        self.assertEqual(PB.detect(d, [123400.0] * 10, [(x, 123400.0) for x in d]), ("no_change",))


class RoutedPending(unittest.TestCase):
    """HEF-T01 PIT-INDUSTRY-ROUTING: 업종 소속으로 템플릿이 갈리는 회사는 과거 검증에서 보류"""

    def test_routed_ids(self):
        member = {"a": ["reit"], "b": ["semi"], "c": ["bank", "semi"]}
        cfg = {"F": {"bank": ["c"]}, "R": ["d"]}
        self.assertEqual(EV.routed_ids(member, cfg), {"a", "c", "d"})
