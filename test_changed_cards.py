"""tools/changed_cards.py 테스트 (인터넷 없이 돈다)"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import changed_cards as X  # noqa: E402

COS = {"a": {"code": "000001", "country": "KR"}, "b": {"code": "000002", "country": "KR"}, "us": {"code": "XX", "country": "US"},
       "c": {"code": "000003", "country": "KR"}}


class Changed(unittest.TestCase):
    def test_sources(self):
        public = {"chains": {"x": [{"kind": "공시", "first_seen": "2026-11-18T10:00:00Z", "companies": ["us"]},
                                   {"kind": "보도자료", "first_seen": "2026-11-18T10:00:00Z", "companies": ["c"]},
                                   {"kind": "공시", "first_seen": "2026-11-01T10:00:00Z", "companies": ["c"]}]}}
        deals = {"rows": [{"co": "b", "date": "2026-11-19"}, {"co": "c", "date": "2026-11-10"}]}
        self.assertEqual(X.changed("2026-11-19", COS, public, deals, {}, {"000001", "999999"}), ["a", "b", "us"])

    def test_dart_list_pages(self):
        pages = {1: {"status": "000", "total_page": 2, "list": [{"stock_code": "000001"}, {"stock_code": ""}]},
                 2: {"status": "000", "total_page": 2, "list": [{"stock_code": "000002 "}]}}
        got = X.dart_periodic("k", "20261117", "20261119", fetch=lambda p, k, **q: json.dumps(pages[q["page_no"]]).encode())
        self.assertEqual(got, {"000001", "000002"})


if __name__ == "__main__":
    unittest.main()
