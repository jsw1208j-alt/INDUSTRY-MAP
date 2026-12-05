"""HEF-D01 파서·실행기 회귀 시험 (감사 결함 D01-F01~F06 포함)."""
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile

import polars as pl

import run_parse
from parse_bulk import assign_roles, parse_member, parse_member_name, parse_number, parse_zip

HDR_BS = "재무제표종류\t종목코드\t회사명\t시장구분\t업종\t업종명\t결산월\t결산기준일\t보고서종류\t통화\t항목코드\t항목명\t당기 1분기말\t전기말\t전전기말\t"
ROW_BS = "재무상태표-별도재무제표\t[060310]\t3S\t코스닥\t262\t전자\t12\t2022-03-31\t1분기보고서\tKRW\tifrs-full_Assets\t자산총계\t{v}\t\t\t"


def make_zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in members.items():
            zi = zipfile.ZipInfo(name.encode("cp949").decode("cp437"))
            z.writestr(zi, text.encode("cp949"))
    return buf.getvalue()


def bs_zip(v="1,000"):
    return make_zip({"2022_1분기보고서_01_재무상태표_20230718.txt": HDR_BS + "\n" + ROW_BS.format(v=v) + "\n"})


class TestNumbers(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(parse_number("28,752,831,462"), (28752831462, "OK"))
        self.assertEqual(parse_number("(1,234)"), (-1234, "OK"))
        self.assertEqual(parse_number("-1,234"), (-1234, "OK"))

    def test_missing_is_not_zero(self):
        self.assertEqual(parse_number(""), (None, "EMPTY"))
        self.assertEqual(parse_number("-"), (None, "DASH"))

    def test_F03_integer_precision(self):
        big = 2**53 + 1  # float로는 표현 불가
        v, st = parse_number(f"{big:,}")
        self.assertEqual((v, st), (big, "OK"))
        self.assertIsInstance(v, int)

    def test_decimal_not_silently_rounded(self):
        self.assertEqual(parse_number("1,234.5"), (None, "DECIMAL"))


class TestSchema(unittest.TestCase):
    def test_known_headers(self):
        h = HDR_BS.split("\t")
        cols, st = assign_roles("BS", h, 12)
        self.assertEqual(st, "OK")
        self.assertEqual([c[2] for c in cols if c[2]], ["cur_balance", "prev_fy_balance", "prev2_fy_balance"])

    def test_cf_no_space_variant(self):
        h = ["x"] * 12 + ["당기3분기", "전기3분기", "전기", "전전기"]
        cols, st = assign_roles("CF", h, 12)
        self.assertEqual(st, "OK")
        self.assertEqual(cols[0][2], "cur_cum")

    def test_F06_unknown_header_is_quarantined(self):
        raw = (HDR_BS.replace("전기말", "전기말(수정)") + "\n" + ROW_BS.format(v="5") + "\n").encode("cp949")
        r = parse_member(raw, {"member_scope": "OFS", "industry_variant": "일반"}, "BS")
        self.assertTrue(r["schema_status"].startswith("UNKNOWN_SCHEMA"))
        self.assertEqual(r["values"], [])
        self.assertEqual(len(r["quarantine"]), 1)

    def test_F06_value_in_unnamed_column(self):
        raw = (HDR_BS + "\n" + ROW_BS.format(v="5").rstrip("\t") + "\t\t\t9\n").encode("cp949")
        r = parse_member(raw, {"member_scope": "OFS", "industry_variant": "일반"}, "BS")
        self.assertIn("VALUE_IN_UNNAMED_COLUMN", [q["reason"] for q in r["quarantine"]])

    def test_F06_pl_mislabel_explicit(self):
        h = HDR_BS.replace("재무상태표", "손익").split("\t")
        cols, st = assign_roles("PL", h, 12)
        self.assertEqual(st, "HEADER_MISLABEL")
        self.assertEqual([c[2] for c in cols if c[2]], ["cur_cum", "UNVERIFIED", "UNVERIFIED"])

    def test_scope_conflict(self):
        raw = (HDR_BS + "\n" + ROW_BS.format(v="5") + "\n").encode("cp949")
        r = parse_member(raw, {"member_scope": "CFS", "industry_variant": "일반"}, "BS")
        self.assertEqual(r["quarantine"][0]["reason"], "SCOPE_CONFLICT")

    def test_member_name(self):
        m = parse_member_name("2026_3분기보고서_05_자본변동표_은행_연결_20261205.txt")
        self.assertEqual((m["member_scope"], m["industry_variant"]), ("CFS", "은행"))


class TestTraceability(unittest.TestCase):
    def test_F05_full_raw_line_kept(self):
        long_name = "가" * 3000
        raw = (HDR_BS.replace("전기말", "X") + "\n" + ROW_BS.format(v="5").replace("자산총계", long_name) + "\n").encode("cp949")
        r = parse_member(raw, {"member_scope": "OFS", "industry_variant": "일반"}, "BS")
        self.assertGreater(len(r["quarantine"][0]["raw_line"]), 3000)
        self.assertGreater(len(r["rows"][0]["raw_line"]), 3000)

    def test_value_has_position(self):
        r = parse_member((HDR_BS + "\n" + ROW_BS.format(v="7") + "\n").encode("cp949"),
                         {"member_scope": "OFS", "industry_variant": "일반"}, "BS")
        v = r["values"][0]
        self.assertEqual((v["line_no"], v["col_index"], v["header_raw"], v["value_int"]), (2, 12, "당기 1분기말", 7))


class TestCE(unittest.TestCase):
    def test_F04_ce_is_raw_only(self):
        z = make_zip({"2022_1분기보고서_05_자본변동표_20230718.txt": "재무제표종류\t종목코드\n자본변동표\t[000001]\n"})
        res = parse_zip(z, "2022_1Q_CE_20230718040314.zip", "CE")
        self.assertEqual(res["file_status"], "RAW_ONLY")
        self.assertEqual(len(res["rows"]), 1)


class TestCheckpoint(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.raw, self.out = os.path.join(self.d, "raw"), os.path.join(self.d, "out")
        os.makedirs(self.raw)
        self.ledger = os.path.join(self.out, "checkpoint_ledger.jsonl")

    def tearDown(self):
        shutil.rmtree(self.d)

    def run_one(self, name):
        os.makedirs(self.out, exist_ok=True)
        last = run_parse.load_ledger(self.ledger)
        return run_parse.process(self.raw, self.out, name, self.ledger, last)[0]

    def put(self, name, data):
        open(os.path.join(self.raw, name), "wb").write(data)

    def test_F01_key_is_hash_not_name(self):
        a = "2022_1Q_BS_20230718040056.zip"
        self.put(a, bs_zip("1"))
        self.assertEqual(self.run_one(a), "PARSED")
        self.put(a, bs_zip("2"))  # 같은 이름, 다른 내용 → 재처리
        self.assertEqual(self.run_one(a), "PARSED")
        b = "2022_1Q_BS_20230718040057.zip"  # 다른 이름, 같은 내용 → 건너뜀
        self.put(b, bs_zip("2"))
        self.assertEqual(self.run_one(b), "SKIP")

    def test_F02_missing_or_corrupt_output_reprocessed(self):
        a = "2022_1Q_BS_20230718040056.zip"
        self.put(a, bs_zip("1"))
        self.run_one(a)
        self.assertEqual(self.run_one(a), "SKIP")
        rec = run_parse.load_ledger(self.ledger)
        out = next(iter(rec.values()))["outputs"][0]["path"]
        os.remove(os.path.join(self.out, out))  # 결과 파일 삭제 → 재처리
        self.assertEqual(self.run_one(a), "PARSED")
        with open(os.path.join(self.out, out), "ab") as f:  # 결과 파일 변조 → 재처리
            f.write(b"x")
        self.assertEqual(self.run_one(a), "PARSED")

    def test_atomic_no_tmp_left(self):
        a = "2022_1Q_BS_20230718040056.zip"
        self.put(a, bs_zip("1"))
        self.run_one(a)
        leftovers = [f for _, _, fs in os.walk(self.out) for f in fs if f.endswith(".tmp")]
        self.assertEqual(leftovers, [])
        df = pl.read_parquet(os.path.join(self.out, "values", os.listdir(os.path.join(self.out, "values"))[0]))
        self.assertEqual(df.schema["value_int"], pl.Int64)


if __name__ == "__main__":
    unittest.main()
