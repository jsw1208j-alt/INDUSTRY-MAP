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
    """HEF-T01 F-003 · T02 PIT-001/002: 그날 주식 수가 지금과 같다고 확인될 때만 가치 위치를 매긴다"""

    def test_check_rules(self):
        import pit_shares as PS
        rows = [{"t": "2024-03-15", "n": 1_000_000}, {"t": "2026-03-15", "n": 1_010_000}]
        self.assertEqual(PS.check(rows, "2024-03-15"), (False, "PIT_SHARES_UNAVAILABLE"))   # 공시 당일은 아직 모름
        self.assertEqual(PS.check(rows, "2025-01-02"), (True, ""))                           # 1% 차이 → 같은 기준
        self.assertEqual(PS.check([], "2025-01-02"), (False, "PIT_SHARES_UNAVAILABLE"))
        doubled = [{"t": "2024-03-15", "n": 1_000_000}, {"t": "2026-03-15", "n": 2_000_000}]
        self.assertEqual(PS.check(doubled, "2025-01-02"), (False, "PIT_SHARES_CHANGED"))      # 그 사이 2배 → 보류

    def test_future_share_change_never_changes_past_value(self):
        """PIT-001: 미래 주식 수만 1M→2M 으로 바꿔도 과거 E/P 가 바뀌지 않는다 (값이 같거나 둘 다 보류)"""
        import json
        import tempfile
        import pit_shares as PS
        import screen
        out = []
        for n_future in (1_000_000, 2_000_000):
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
                json.dump({"cos": {"x": [{"t": "2024-03-15", "n": 1_000_000}, {"t": "2026-03-15", "n": n_future}]}}, fh)
            ok = PS.ok_at("x", "2025-01-02", path=Path(fh.name))
            card = {"quarters": {"cur": "KRW", "rows": [{"p": "%dQ24" % k, "f": "2024-12-01", "ni": 25.0} for k in (1, 2, 3, 4)]},
                    "stock": {"rows": [["발행주식 수", "보통 %s주" % format(n_future, ",")]]}, "_fin": {}}
            v = screen.valuation(card, {"c": 50000, "u": "KRW"}) if ok[0] else {"hold": ok[1]}
            out.append(v.get("per") or v.get("hold"))
        self.assertEqual(out, [5.0, "PIT_SHARES_CHANGED"])   # 같으면 PER 5, 미래에 2배가 되면 과거도 보류 (10 으로 바뀌지 않음)


class RoutedPending(unittest.TestCase):
    """HEF-T01 PIT-INDUSTRY-ROUTING: 업종 소속으로 템플릿이 갈리는 회사는 과거 검증에서 보류"""

    def test_routed_ids(self):
        member = {"a": ["reit"], "b": ["semi"], "c": ["bank", "semi"]}
        cfg = {"F": {"bank": ["c"]}, "R": ["d"]}
        self.assertEqual(EV.routed_ids(member, cfg), {"a", "c", "d"})
