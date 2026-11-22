"""tools/sec_customers.py 테스트 (인터넷 없이 돈다)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import sec_customers as S  # noqa: E402

TEXT = ("For fiscal 2025, Apple Inc. accounted for approximately 69% of our net sales. "
        "Our largest customer, Microsoft, accounted for 62% of our revenue. "
        "Sales to distributors accounted for 48% of revenue. Customer A accounted for 12% of revenue. "
        "Apple and Qualcomm accounted for 29.8% of net sales. Sales outside the United States accounted for 70% of revenue. "
        "United States accounted for 45% of revenue.")


class Find(unittest.TestCase):
    def test_named_only(self):
        got = {n: p for n, p, _ in S.find_customers(TEXT)}
        self.assertEqual(got, {"Apple Inc": 69.0, "Microsoft": 62.0})   # 익명·대리점·합친 비율·지역은 뺀다


class Match(unittest.TestCase):
    def test_names(self):
        N = S.Names({"aapl": {"name": "애플", "code": "AAPL", "aliases": ["Apple"]}}, {"msft": ["마이크로소프트", "MSFT", "US", ""]},
                    {"AAPL": "Apple Inc.", "MSFT": "MICROSOFT CORP"})
        self.assertEqual(N("Apple Inc"), "aapl")
        self.assertEqual(N("Microsoft Corporation"), "msft")
        self.assertIsNone(N("Digicomm"))

    def test_build_and_seen(self):
        N = S.Names({}, {"aapl": ["애플", "AAPL", "US", ""], "msft": ["마이크로소프트", "MSFT", "US", ""]},
                    {"AAPL": "Apple Inc.", "MSFT": "MICROSOFT CORP"})
        calls = []

        def scan(cid, last):
            calls.append((cid, last))
            return None if last == "acc1" else ("acc1", "https://www.sec.gov/x.htm", "2025-09-27", TEXT)
        out = S.build(scan, N, ["crus"], {}, {}, "2026-11-21T00:00:00Z")
        self.assertEqual(set(out["pairs"]), {"crus>aapl", "crus>msft"})
        self.assertEqual(out["pairs"]["crus>aapl"]["ratio"], 69.0)
        self.assertEqual(out["seen"], {"crus": "acc1"})
        again = S.build(scan, N, ["crus"], out["seen"], out["pairs"], "2026-12-21T00:00:00Z")
        self.assertEqual(again["pairs"], out["pairs"])                  # 같은 10-K 는 다시 읽지 않고 짝은 그대로


class Parser2(unittest.TestCase):
    """2026-11-22: 285곳에서 짝 3개만 잡히고 지역 이름을 고객으로 읽던 것"""
    def test_more_forms(self):
        t = ("Apple Inc. (“Apple”) accounted for approximately 46 percent of our total revenue in fiscal 2025. "
             "Revenue from Amazon represented 14% of net revenue. "
             "In 2025, Microsoft and Oracle accounted for 28.8% and 12.4% of our revenue, respectively. "
             "Asia Pacific accounted for 40% of revenue. Greater China represented 21% of net sales. Silver accounted for 7% of revenue.")
        got = {n: p for n, p, _ in S.find_customers(t)}
        self.assertEqual(got, {"Apple Inc": 46.0, "Amazon": 14.0, "Microsoft": 28.8, "Oracle": 12.4})

    def test_anon(self):
        t = ("Customer A accounted for 12% of revenue and Customer B accounted for 11% of revenue. "
             "One customer accounted for approximately 19% of our net sales.")
        got = [(w, p) for w, p, _ in S.find_anon(t)]
        self.assertEqual(got, [("one customer", 19.0), ("customer a", 12.0), ("customer b", 11.0)])

    def test_parser_change_rescans(self):
        N = S.Names({}, {"aapl": ["애플", "AAPL", "US", ""]}, {"AAPL": "Apple Inc."})
        seen = []

        def scan(cid, last):
            seen.append(last)
            return None if last == "acc1" else ("acc1", "u", "2025-09-27", "Apple accounted for 30% of net sales. Customer A accounted for 15% of revenue.")
        out = S.build(scan, N, ["crus"], {"crus": "acc1"}, {}, "t", None, parser_prev=1)
        self.assertEqual(seen, [None])                     # 규칙이 바뀌어 지난 접수번호를 잊고 다시 읽음
        self.assertIn("crus>aapl", out["pairs"])
        self.assertEqual(out["anon"]["crus"][0]["ratio"], 15.0)
        self.assertEqual(out["parser"], S.PARSER)


if __name__ == "__main__":
    unittest.main()
