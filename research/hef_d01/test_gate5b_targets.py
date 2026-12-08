"""Gate 5-B 수집 대상: 이름 확인이 필요한 폐지 기업은 대상에서 빠지고, 신규 수집 데이터는 엄격 표본 편입이 막혀 있다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))


class TestGate5b(unittest.TestCase):
    def test_confirmation_and_admission_hold(self):
        d = tempfile.mkdtemp()
        P = lambda n: os.path.join(d, n)
        pd.DataFrame({"stock_code": ["100001"], "corp_code": ["00000001"], "grade": ["VERIFIED_CURRENT_LINK"]}).to_csv(P("g.csv"), index=False)
        json.dump({"x": {"stock_code": "999999"}}, open(P("info.json"), "w"))
        pd.DataFrame({"stock_code": ["200001", "200002", "200003", "200004"], "name": ["가나다", "라마바", "사아자", "차카타"],
                      "is_spac": ["False"] * 4, "end": ["2018-01-01"] * 4, "end_kind": ["X"] * 4}).to_csv(P("miss.csv"), index=False)
        pd.DataFrame({"corp_code": ["10", "20", "30", "40"], "corp_name": ["가나다", "전혀다른", "사아자홀딩스", "차카타"],
                      "stock_code": ["200001", "200002", "200003", "200004"]}).to_parquet(P("cc.parquet"))
        pd.DataFrame({"stock_code": []}).to_csv(P("pilot.csv"), index=False)
        subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "gate5b_targets.py"), P("g.csv"), P("info.json"), P("miss.csv"), P("cc.parquet"), P("pilot.csv"), P("out")],
                       check=True, capture_output=True)
        tgt = pd.read_csv(P("out/gate5b_targets.csv"), dtype=str)
        conf = pd.read_csv(P("out/gate5b_identity_confirmation_required.csv"), dtype=str)
        self.assertEqual(sorted(conf.stock_code), ["200002", "200003"])       # 이름 다름 + 표기 변형
        self.assertFalse(set(tgt.stock_code) & set(conf.stock_code))
        self.assertEqual(set(tgt.stock_code), {"100001", "200001", "200004"})
        self.assertEqual(set(tgt.strict_pit_admission), {"NOT_UNTIL_REAUDIT"})
        self.assertEqual(set(tgt.collection_gate), {"CEO_API_CALL_APPROVAL_REQUIRED"})
        s = json.load(open(P("out/gate5b_summary.json")))
        self.assertEqual((s["identity_confirmation_required"], s["dart_calls_made"]), (2, 0))


if __name__ == "__main__":
    unittest.main()
