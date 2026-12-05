"""tools/prices.py · tools/reactions.py 테스트 (인터넷 없이 돈다)"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import prices as P  # noqa: E402
import reactions as R  # noqa: E402


class Symbols(unittest.TestCase):
    def test_candidates(self):
        self.assertEqual(P.candidates("005930", "KR", "코스피"), ["005930.KS", "005930.KQ"])
        self.assertEqual(P.candidates("042700", "KR", "코스닥"), ["042700.KQ", "042700.KS"])
        self.assertEqual(P.candidates("NVDA", "US"), ["NVDA"])
        self.assertEqual(P.candidates("BRK.B", "US"), ["BRK-B"])
        self.assertEqual(P.candidates("2330 · TSM", "TW"), ["2330.TW", "TSM"])
        self.assertEqual(P.candidates("0700", "HK"), ["0700.HK"])
        self.assertEqual(P.candidates("300750", "CN"), ["300750.SZ"])
        self.assertEqual(P.candidates("ASML", "NL"), ["ASML.AS", "ASML"])
        self.assertEqual(P.candidates("비상장", "US"), [])
        self.assertEqual(P.candidates("—", "KR"), [])

    def test_bench(self):
        self.assertEqual(P.bench_of("KRX:042700", "KR", "코스닥"), "KOSDAQ")
        self.assertEqual(P.bench_of("n:7203.T", "JP"), "N225")
        self.assertEqual(P.bench_of("n:X", "ZZ"), "SPX")
        self.assertEqual(P.bench_of("005930.KS"), "KOSPI")
        self.assertEqual(P.bench_of("042700.KQ"), "KOSDAQ")
        self.assertEqual(P.bench_of("NVDA"), "SPX")
        self.assertEqual(P.bench_of("2330.TW"), "TWII")


class Parse(unittest.TestCase):
    def test_yahoo(self):
        body = json.dumps({"chart": {"result": [{"meta": {"currency": "KRW", "gmtoffset": 32400},
                                                 "timestamp": [1762732800, 1762819200, 1762905600],
                                                 "indicators": {"quote": [{"close": [100.0, None, 102.5]}]}}]}})
        cur, rows = P.parse_yahoo(body)
        self.assertEqual(cur, "KRW")
        self.assertEqual([c for _, c in rows], [100.0, 102.5])
        self.assertEqual(rows[0][0], "2025-11-10")       # 한국 시간 기준 날짜

    def test_yahoo_empty(self):
        self.assertEqual(P.parse_yahoo(json.dumps({"chart": {"result": None}})), (None, []))

    def test_naver(self):
        xml = '<chartdata><item data="20261110|100|110|90|105|1000" /><item data="20261111|105|120|100|118|2000" /></chartdata>'
        self.assertEqual(P.parse_naver(xml), [("2026-11-10", 105.0), ("2026-11-11", 118.0)])

    def test_naver_foreign(self):
        body = json.dumps([{"localDate": "20261110", "closePrice": 190.5}, {"localDate": "20261111", "closePrice": None},
                           {"localDate": "20261112", "closePrice": 192}])
        self.assertEqual(P.parse_naver_foreign(body), [("2026-11-10", 190.5), ("2026-11-12", 192.0)])
        self.assertEqual(P.parse_naver_foreign(json.dumps({"priceInfos": [{"localDate": "20261110", "closePrice": 5}]})), [("2026-11-10", 5.0)])
        self.assertEqual(P.foreign_guesses("NVDA", "US"), ["NVDA.O", "NVDA", "NVDA.K"])
        self.assertEqual(P.foreign_guesses("0700", "HK"), ["0700.HK"])
        self.assertEqual(P.foreign_guesses("600519", "CN"), ["600519.SS"])

    def test_merge_and_round(self):
        d, c = P.merge(["2026-11-09", "2026-11-10"], [1, 2], [("2026-11-10", 3), ("2026-11-11", 4)], keep=2)
        self.assertEqual((d, c), (["2026-11-10", "2026-11-11"], [3, 4]))
        self.assertEqual(P.rnd(215500.4), 215500)
        self.assertEqual(P.rnd(12.345), 12.35)
        self.assertEqual(P.rnd(0.0123456), 0.012346)

    def test_splits(self):
        self.assertEqual(P.adjust_splits([7800, 7900, 2610, 2650], "TW"), [2600, 2633, 2610, 2650])
        self.assertEqual(P.adjust_splits([100, 125, 100], "KR"), [100, 125, 100])     # 제한폭 안: 그대로
        self.assertEqual(P.adjust_splits([100, 30], "US"), [100, 30])                 # 제한폭 없는 시장: 그대로

    def test_jp_splits_by_price_band(self):
        """HEF-T01 F-014: 일본은 구간별 제한값폭 표로 판정 — 분할은 맞추고, 저가주의 제한폭 안 급등은 그대로"""
        self.assertAlmostEqual(P.jp_limit(6000), 1000 / 6000)
        self.assertAlmostEqual(P.jp_limit(27), 30 / 27)
        self.assertEqual(P.adjust_splits([6800, 6900, 3410, 3420], "JP"), [3400, 3450, 3410, 3420])     # 2:1 분할 (브리지스톤형)
        self.assertEqual(P.adjust_splits([56000, 55700, 11140], "JP"), [11200, 11140, 11140])           # 5:1 (키엔스형)
        self.assertEqual(P.adjust_splits([27, 52], "JP"), [27, 52])                                     # 27엔 → +92.6%: 제한폭 30엔 안 (JDI형)
        self.assertEqual(P.adjust_splits([6000, 5100], "JP"), [6000, 5100])                             # −15%: 제한폭 1,000엔 안

    def test_summary(self):
        s = P.summary(["a", "b", "c"], [100, 110, 99])
        self.assertEqual((s["c"], s["r1"], s["r5"], s["hi"], s["lo"]), (99, -10.0, None, 110, 99))


def ser(days, closes, b="KOSPI"):
    return {"d": days, "c": closes, "b": b}


DAYS = ["2026-11-0%d" % i for i in range(2, 10)]


class Reactions(unittest.TestCase):
    def test_react_uses_close_before_fact(self):
        s = ser(DAYS, [100, 100, 100, 110, 110, 110, 110, 120])
        b = ser(DAYS, [100] * 8)
        x = R.react(s, b, "2026-11-05", win=5)       # 기준 11-04(100), 5거래일 뒤 11-09(120)
        self.assertEqual((x["b"], x["e"], x["n"], x["r"], x["ex"]), ("2026-11-04", "2026-11-09", 5, 20.0, 20.0))

    def test_bench_removed(self):
        s = ser(DAYS, [100] * 3 + [105] * 5)
        b = ser(DAYS, [100] * 3 + [110] * 5)
        x = R.react(s, b, "2026-11-05", win=3)
        self.assertEqual(x["ex"], -5.0)
        self.assertEqual(R.kind("up", x["ex"]), "weak")
        self.assertEqual(R.kind("down", 4.0), "strong")
        self.assertEqual(R.kind("down", -4.0), "hit")
        self.assertEqual(R.kind("up", 1.0), "flat")

    def test_no_reaction_yet(self):
        s = ser(DAYS, [100] * 8)
        self.assertIsNone(R.react(s, None, "2026-11-10"))   # 사실 뒤 거래일이 없음
        self.assertIsNone(R.react(s, None, "2026-11-01"))   # 사실 전 거래일이 없음

    def test_build_dedupes_and_counts(self):
        s = ser(DAYS, [100, 100, 100, 90, 90, 90, 90, 90])
        b = ser(DAYS, [100] * 8)
        facts = [{"id": "a", "date": "2026-11-05", "impact": [{"co": "x", "dir": "up"}, {"co": "y", "dir": "mixed"}]},
                 {"id": "b", "date": "2026-11-05", "impact": [{"co": "x", "dir": "up"}]},
                 {"id": "c", "date": "2026-11-05", "impact": [{"co": "z", "dir": "down"}]}]
        res = R.build(facts, lambda c: s if c == "x" else None, lambda k: b, win=3)
        self.assertEqual(len(res["rows"]), 1)                        # 같은 회사·같은 날·같은 방향은 한 줄
        self.assertEqual(res["stats_v1"]["up"], {"n": 1, "agree": 0, "avg": -10.0})   # 예전 방식: 전날 종가에서
        self.assertEqual(res["rows"][0]["b"], "2026-11-06")           # 새 방식: 시각이 없으면 다음 거래일 종가에서
        self.assertEqual(res["stats"]["up"]["h3"]["n"], 1)


if __name__ == "__main__":
    unittest.main()


class LongSeries(unittest.TestCase):
    """긴 기록(long/) 앞에 최근 기록(c/)을 이어 붙이기 (tools/prices.py load_series)"""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "data" / "prices"
        (self.base / "c").mkdir(parents=True)
        (self.base / "long").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, sub, obj):
        (self.base / sub / "x.json").write_text(json.dumps(obj), encoding="utf-8")

    def test_stitch_prefers_recent(self):
        self.put("long", {"id": "x", "s": "A", "d": ["2024-01-02", "2024-01-03", "2025-01-02"], "c": [10, 11, 12]})
        self.put("c", {"id": "x", "s": "A", "b": "KOSPI", "d": ["2025-01-02", "2025-01-03"], "c": [12, 13]})
        s = P.load_series("x", self.base.parent.parent)
        self.assertEqual(s["d"], ["2024-01-02", "2024-01-03", "2025-01-02", "2025-01-03"])
        self.assertEqual(s["c"], [10, 11, 12, 13])
        self.assertEqual(s["b"], "KOSPI")

    def test_rescale_on_split_mismatch(self):
        self.put("long", {"id": "x", "s": "A", "d": ["2024-01-02", "2025-01-02"], "c": [100, 120]})
        self.put("c", {"id": "x", "s": "A", "d": ["2025-01-02"], "c": [60]})   # 최근 기록만 2:1 분할 보정됨
        s = P.load_series("x", self.base.parent.parent)
        self.assertEqual(s["c"], [50.0, 60])

    def test_symbol_change_not_mixed(self):
        self.put("long", {"id": "x", "s": "OLD", "d": ["2024-01-02"], "c": [1]})
        self.put("c", {"id": "x", "s": "NEW", "d": ["2025-01-02"], "c": [2]})
        self.assertEqual(P.load_series("x", self.base.parent.parent)["d"], ["2025-01-02"])

    def test_only_recent(self):
        self.put("c", {"id": "x", "s": "A", "d": ["2025-01-02"], "c": [2]})
        self.assertEqual(P.load_series("x", self.base.parent.parent)["c"], [2])


class YahooBreaker(unittest.TestCase):
    """HEF-T01 F-016: 야후가 막히면 이번 회차에서 끄고, 한국 종목은 네이버를 먼저 쓴다"""

    def setUp(self):
        self.saved = (P.fetch_yahoo, P.fetch_naver, P.YAHOO_OK[0], P.YAHOO_STREAK[0])
        P.YAHOO_OK[0], P.YAHOO_STREAK[0] = True, 0
        self.calls = []
        self.rows = [("2026-11-%02d" % d, 100.0 + d) for d in range(2, 9)]

    def tearDown(self):
        P.fetch_yahoo, P.fetch_naver, P.YAHOO_OK[0], P.YAHOO_STREAK[0] = self.saved

    def blocked(self, sym, rng):
        self.calls.append(sym)
        raise RuntimeError("HTTP Error 429: Too Many Requests")

    def test_kr_uses_naver_first(self):
        P.fetch_yahoo = self.blocked
        P.fetch_naver = lambda code: ("KRW", self.rows)
        cid, sym, cur, rows, how = P.one(("x", {"code": "005930", "country": "KR"}, "KOSPI"), {}, "1y")
        self.assertEqual(how, "naver")
        self.assertEqual(self.calls, [])              # 네이버가 되면 야후는 부르지도 않음
        self.assertEqual(sym, P.candidates("005930", "KR", "KOSPI")[0])

    def test_trips_after_streak(self):
        P.fetch_yahoo = self.blocked
        for _ in range(P.YAHOO_TRIP):
            P.yahoo_result(False)
        self.assertFalse(P.YAHOO_OK[0])

    def test_blocked_run_stops_calling_yahoo(self):
        P.fetch_yahoo = self.blocked
        P.fetch_naver = lambda code: (_ for _ in ()).throw(RuntimeError("down"))
        for i in range(P.YAHOO_TRIP + 5):
            P.one(("k%d" % i, {"code": "%06d" % i, "country": "KR"}, "KOSPI"), {}, "1y")
        self.assertFalse(P.YAHOO_OK[0])
        self.assertLessEqual(len(self.calls), P.YAHOO_TRIP + 1)   # 꺼진 뒤로는 호출 없음

    def test_404_not_counted(self):
        for _ in range(P.YAHOO_TRIP * 2):
            P.yahoo_result(True)  # 404는 yahoo_result(True)로 들어온다
        self.assertTrue(P.YAHOO_OK[0])
        P.fetch_yahoo = lambda sym, rng: (_ for _ in ()).throw(RuntimeError("HTTP Error 404: Not Found"))
        P.fetch_naver = lambda code: (_ for _ in ()).throw(RuntimeError("down"))
        for i in range(P.YAHOO_TRIP * 2):
            P.one(("k%d" % i, {"code": "%06d" % i, "country": "KR"}, "KOSPI"), {}, "1y")
        self.assertTrue(P.YAHOO_OK[0])
        self.assertEqual(P.YAHOO_STREAK[0], 0)

    def test_success_resets_streak(self):
        for _ in range(P.YAHOO_TRIP - 1):
            P.yahoo_result(False)
        P.yahoo_result(True)
        for _ in range(P.YAHOO_TRIP - 1):
            P.yahoo_result(False)
        self.assertTrue(P.YAHOO_OK[0])


class FixLong(unittest.TestCase):
    """HEF-T01 F-003: 원천이 소급 조정하면 긴 기록(long/)도 같은 기준으로, 이미 맞으면 다시 나누지 않는다"""

    def test_fix_long_once(self):
        import json
        import tempfile
        from pathlib import Path as _P
        saved = P.OUT
        with tempfile.TemporaryDirectory() as t:
            P.OUT = _P(t)
            (P.OUT / "long").mkdir()
            (P.OUT / "c").mkdir()
            d = ["2026-01-%02d" % i for i in range(1, 21)]
            json.dump({"d": d, "c": [100.0] * 20}, open(P.OUT / "long" / "x.json", "w"))
            json.dump({"d": d[10:], "c": [50.0 if x < "2026-01-15" else 100.0 for x in d[10:]]}, open(P.OUT / "c" / "x.json", "w"))
            try:
                self.assertEqual(P.fix_long("x", "2026-01-15", 2.0), 14)
                lg = json.load(open(P.OUT / "long" / "x.json"))
                self.assertEqual(lg["c"][:14], [50.0] * 14)
                self.assertEqual(lg["c"][14:], [100.0] * 6)
                self.assertEqual(P.fix_long("x", "2026-01-15", 2.0), 0)     # 두 번째는 이미 맞음
            finally:
                P.OUT = saved


class PriceObs(unittest.TestCase):
    """HEF-T01 F-003 경로 A: 시점 가격 원장 (장 마감 뒤 ~ 다음 장 시작 전 관측만)"""

    def test_windows(self):
        import datetime as _dt
        import price_obs as PO
        u = lambda *a: _dt.datetime(*a, tzinfo=_dt.timezone.utc)  # noqa: E731
        self.assertTrue(PO.eligible("KR", "2026-01-21", u(2026, 1, 21, 7, 40)))     # 16:40 KST
        self.assertFalse(PO.eligible("KR", "2026-01-21", u(2026, 1, 21, 5, 0)))     # 장중
        self.assertFalse(PO.eligible("KR", "2026-01-21", u(2026, 1, 22, 0, 5)))     # 다음 장 시작 뒤
        self.assertTrue(PO.eligible("KR", "2026-01-23", u(2026, 1, 25, 12, 0)))     # 금요일 종가, 일요일 관측
        self.assertTrue(PO.eligible("US", "2026-01-21", u(2026, 1, 21, 21, 40)))
        self.assertFalse(PO.eligible("US", "2026-01-21", u(2026, 1, 22, 14, 0)))
        self.assertFalse(PO.eligible("XX", "2026-01-21", u(2026, 1, 21, 21, 40)))  # 모르는 시장은 기록 안 함

    def test_append_only_and_conflict(self):
        import datetime as _dt
        import price_obs as PO
        b = PO.load("/nonexistent")
        t = _dt.datetime(2026, 1, 21, 7, 40, tzinfo=_dt.timezone.utc)
        self.assertTrue(PO.observe(b, "a", "KR", "2026-01-21", 100.0, t, "naver"))
        self.assertFalse(PO.observe(b, "a", "KR", "2026-01-21", 100.0, t, "naver"))
        self.assertEqual(PO.at(b, "a", "2026-01-21"), 100.0)
        PO.observe(b, "a", "KR", "2026-01-21", 101.0, t, "yahoo")
        self.assertEqual(PO.at(b, "a", "2026-01-21"), 100.0)                         # 처음 값 그대로 (나중 기록이 과거를 못 바꿈)
        self.assertEqual(b["conflicts"]["a"][0]["seen"], 101.0)                     # 다른 값은 기록만
        PO.observe(b, "a", "KR", "2026-01-22", 102.0, t.replace(day=22), "naver", chain_since="2026-01-10")
        self.assertEqual(PO.entry(b, "a", "2026-01-22")["cs"], "2026-01-10")        # 그 회차의 연속 감시 시작을 함께 고정


class MonitorInMain(unittest.TestCase):
    """HEF-T01 F-003: 주가 수집 본체가 저장된 값과 새 값을 비교해 가격 기준 원장에 조정을 남기고 긴 기록을 맞춘다"""

    def test_main_records_source_readjustment(self):
        import json
        import tempfile
        from pathlib import Path as _P
        import price_basis as PB
        import price_obs as PO
        saved = (P.OUT, P.one, P.fetch_yahoo, P.fetch_naver, P.fetch_naver_foreign, PB.PATH, P.write_index, P.LONG[0], PO.PATH, P.NOW)
        d = ["2026-01-%02d" % i for i in range(1, 21)]
        with tempfile.TemporaryDirectory() as t:
            P.OUT = _P(t)
            for sub in ("c", "long"):
                (P.OUT / sub).mkdir()
            json.dump({"id": "sec", "s": "005930.KS", "u": "KRW", "d": d, "c": [100.0] * 20}, open(P.OUT / "c" / "sec.json", "w"))
            json.dump({"id": "sec", "s": "005930.KS", "u": "KRW", "d": d, "c": [100.0] * 20}, open(P.OUT / "long" / "sec.json", "w"))
            PB.PATH = P.OUT / "pb.json"
            PO.PATH = P.OUT / "po.json"
            import datetime as _dt
            P.NOW = lambda: _dt.datetime(2026, 1, 21, 7, 40, tzinfo=_dt.timezone.utc)   # 한국 장 마감 뒤
            new = [(x, 50.0) for x in d] + [("2026-01-21", 50.0)]        # 실제 2:1 분할: 저장 날짜 전부 1/2, 다음 날 새 값
            P.one = lambda it, known, rng: (it[0], "005930.KS", "KRW", new, "naver")
            P.fetch_yahoo = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
            P.fetch_naver = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
            P.fetch_naver_foreign = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
            P.write_index = lambda: None
            P.LONG[0] = False
            try:
                P.main(["--only", "sec"])
                b = PB.load(PB.PATH)
                self.assertEqual([(e["ex"], e["k"]) for e in b["events"]["sec"]], [("2026-01-21", 2.0)])
                self.assertIn("sec", b["monitored_since"])
                lg = json.load(open(P.OUT / "long" / "sec.json"))
                self.assertEqual(lg["c"][0], 50.0)                              # 긴 기록도 같은 기준
                o = PO.load(PO.PATH)
                self.assertEqual(o["cos"]["sec"]["2026-01-21"]["c"], 50.0)        # 마감 뒤 관측 종가 + 관측 시각
                self.assertEqual(o["cos"]["sec"]["2026-01-21"]["at"], "2026-01-21T07:40:00+00:00")
                self.assertEqual(o["cos"]["sec"]["2026-01-21"]["cs"], "2026-01-20")     # 결정적 첫 비교: (지난 저장 마지막 날, 오늘]
                P.main(["--only", "sec"])                                       # 다시 받아도 사건은 하나
                self.assertEqual(len(PB.load(PB.PATH)["events"]["sec"]), 1)
                P.NOW = lambda: _dt.datetime(2026, 1, 21, 3, 0, tzinfo=_dt.timezone.utc)    # 장중
                o2 = PO.load(PO.PATH)
                self.assertEqual(PO.observe(o2, "x", "KR", "2026-01-21", 1.0, P.NOW(), "t"), False)
            finally:
                P.OUT, P.one, P.fetch_yahoo, P.fetch_naver, P.fetch_naver_foreign, PB.PATH, P.write_index, P.LONG[0], PO.PATH, P.NOW = saved
