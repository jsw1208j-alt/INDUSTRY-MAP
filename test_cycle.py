"""tools/cycle.py 테스트 (인터넷 없이 돈다). 값은 가상이다."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import cycle as C  # noqa: E402

RULE = {"years": 5, "min_years": 2, "band_pct": 2.0, "band_diff": 0.1}


def monthly(vals, start=2020):
    out, y, m = [], start, 1
    for v in vals:
        out.append(("%d-%02d-01" % (y, m), float(v)))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def daily(n, f, start="2021-01-04"):
    d0 = dt.date.fromisoformat(start)
    return [((d0 + dt.timedelta(days=i)).isoformat(), f(i)) for i in range(n)]


class Parse(unittest.TestCase):
    def test_fred(self):
        t = "observation_date,X\n2026-08-01,478.291\n2026-09-01,.\n2026-10-01,483.910\n"
        self.assertEqual(C.parse_fred(t), [("2026-08-01", 478.291), ("2026-10-01", 483.91)])

    def test_sina(self):
        t = 'var _LC0=([{"d":"2023-07-21","o":"1","c":"215100.000"},{"d":"2023-07-24","c":"0"},{"d":"2023-07-25","c":"216000"}]);'
        self.assertEqual(C.parse_sina(t), [("2023-07-21", 215100.0), ("2023-07-25", 216000.0)])

    def test_sina_global(self):
        t = 'var _OIL=([{"date":"2016-11-21","open":"49.0","close":"49.040"},{"date":"2016-11-22","close":"50.1"}]);'
        self.assertEqual(C.parse_sina(t), [("2016-11-21", 49.04), ("2016-11-22", 50.1)])

    def test_bls(self):
        t = '{"Results":{"series":[{"data":[{"year":"2026","period":"M10","value":"483.9"},{"year":"2026","period":"M13","value":"1"}]}]}}'
        self.assertEqual(C.parse_bls(t), [("2026-10-01", 483.9)])

    def test_alt_unit(self):
        conf = {"rule": RULE, "ind": [{"id": "c", "name": "옥수수", "unit": "달러/톤", "freq": "m", "src": {"type": "fred"},
                                       "alt": [{"type": "sinag", "sym": "C", "unit": "센트/부셸", "freq": "d"}]}]}
        rows = [("2026-01-%02d" % i, 400.0 + i) for i in range(1, 20)]
        e = C.build(conf, {"c": rows}, {}, {}, {}, {"c": conf["ind"][0]["alt"][0]})["ind"]["c"]
        self.assertEqual((e["unit"], e["src"], e["freq"]), ("센트/부셸", "sinag", "d"))     # 대신 받은 출처의 단위를 쓴다

    def test_crack(self):
        r = C.derive_crack([("d", 2.5)], [("d", 2.7)], [("d", 70.0)])
        self.assertAlmostEqual(r[0][1], (2 * 2.5 * 42 + 2.7 * 42 - 210) / 3, places=3)


class Stats(unittest.TestCase):
    def test_phase_quadrants(self):
        up_hi = monthly(list(range(1, 61)))                      # 5년 내내 오름 → 맨 위·상승 = 확장
        s = C.stats(up_hi, {}, RULE)
        self.assertEqual((s["pct"], s["phase"]), (100.0, "확장"))
        down_lo = monthly(list(range(60, 0, -1)))
        self.assertEqual(C.stats(down_lo, {}, RULE)["phase"], "수축")
        v = monthly(list(range(1, 50)) + [48, 46, 44])           # 높은 곳에서 꺾임
        self.assertEqual(C.stats(v, {}, RULE)["phase"], "둔화")
        v = monthly(list(range(50, 1, -1)) + [4, 6, 8])          # 낮은 곳에서 오름
        self.assertEqual(C.stats(v, {}, RULE)["phase"], "회복")
        flat = monthly([10] * 30 + [10.1] * 4)
        self.assertEqual(C.stats(flat, {}, RULE)["phase"], "제자리")

    def test_short_history(self):
        s = C.stats(monthly([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]), {}, RULE)
        self.assertIsNone(s["pct"])
        self.assertIsNone(s["phase"])                            # 2년이 안 되면 사이클 시계에 올리지 않는다

    def test_rate_uses_diff(self):
        rows = monthly([4.0] * 30 + [4.0, 4.1, 4.2, 4.3])
        s = C.stats(rows, {"diff": True}, RULE)
        self.assertAlmostEqual(s["chg3m"], 0.3)                  # 금리는 %가 아니라 %p

    def test_thin_weekly(self):
        rows = daily(800, lambda i: 100 + i)
        t = C.thin(rows, "d", 5)
        self.assertLess(len(t), 130)
        self.assertEqual(t[-1], rows[-1])                        # 마지막 값은 꼭 남긴다


class Build(unittest.TestCase):
    CONF = {"rule": RULE, "ind": [
        {"id": "a", "name": "A", "src": {"type": "fred", "sym": "A"}, "freq": "m", "chains": {"x": "price"}},
        {"id": "b", "name": "B", "src": {"type": "sina", "sym": "B"}, "freq": "d"},
        {"id": "m", "name": "M", "src": {"type": "manual"}, "freq": "m"}]}

    def test_failure_keeps_old(self):
        old = {"ind": {"b": {"name": "B", "last": 5, "asof": "2026-01-01", "s": [["2026-01-01", 5]]}}}
        res = C.build(self.CONF, {"a": monthly(range(1, 40))}, {"rows": []}, old, {"b": "HTTP 403"})
        self.assertEqual(res["ind"]["b"]["last"], 5)
        self.assertTrue(res["ind"]["b"]["stale"])
        self.assertEqual(res["ind"]["b"]["err"], "HTTP 403")
        self.assertEqual(res["ind"]["a"]["chains"], {"x": "price"})
        self.assertEqual(res["ind"]["m"]["err"], "기사 값 없음")

    def test_manual(self):
        rd = {"rows": [{"id": "m", "d": "2026-08", "v": 25, "src": "S", "url": "https://x"},
                       {"id": "m", "d": "2026-09", "v": 26, "src": "S", "url": "https://x"}]}
        res = C.build(self.CONF, {}, rd)
        self.assertEqual(res["ind"]["m"]["last"], 26.0)
        self.assertEqual(res["ind"]["m"]["asof"], "2026-09-01")
        self.assertEqual(len(res["ind"]["m"]["refs"]), 2)

    def test_add_reading(self):
        rd = C.add_reading({"rows": []}, self.CONF, "m", "2026-10", "27.5", "트렌드포스", "https://example.com/a")
        rd = C.add_reading(rd, self.CONF, "m", "2026-10", "27.0", "트렌드포스", "https://example.com/b")   # 같은 달은 바꿈
        self.assertEqual([(r["d"], r["v"]) for r in rd["rows"]], [("2026-10", 27.0)])
        with self.assertRaises(ValueError):
            C.add_reading(rd, self.CONF, "a", "2026-10", "1", "s", "https://x")                       # 받는 지표에는 못 넣음
        with self.assertRaises(ValueError):
            C.add_reading(rd, self.CONF, "m", "2026-10", "1", "s", "https://news.google.com/x")         # 원문 링크 필요


class Config(unittest.TestCase):
    def test_real_config(self):
        conf = C.load(C.CONF)
        ids = [i["id"] for i in conf["ind"]]
        self.assertEqual(len(ids), len(set(ids)))
        roles = {"price", "cost", "demand"}
        import json
        chains = {c["id"] for c in json.loads((C.ROOT / "config/chains.json").read_text(encoding="utf-8"))["chains"]}
        for i in conf["ind"]:
            self.assertIn((i.get("src") or {}).get("type"), ("fred", "sina", "manual", "derived"), i["id"])
            self.assertTrue(i.get("why"), i["id"])
            r = i.get("rights") or {}
            self.assertTrue(r.get("owner"), i["id"])             # 원자료 소유자와 이용 조건을 적어 둔다 (출시 전 점검표)
            self.assertIn(r.get("use"), ("공공", "확인 전", "제한"), i["id"])
            for ch, role in (i.get("chains") or {}).items():
                self.assertIn(ch, chains, i["id"])
                self.assertIn(role, roles, i["id"])


if __name__ == "__main__":
    unittest.main()
