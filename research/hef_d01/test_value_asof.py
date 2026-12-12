"""value_asof 의 같은 날 다중 정정 처리 시험 (HEF-D01 G5-AUDIT 대응: 정정공시 판본 최종본 선택)."""
import unittest

import duckdb

from build_store import VALUE_ASOF_SQL

KEYCOLS = dict(corp_key="C1", period_end="2018-12-31", scope="CFS", item_std="x", value_kind="cur_cum", currency="KRW",
               unit="KRW_base_unit")


def make(fv_rows, filings):
    con = duckdb.connect()
    con.execute("""CREATE TABLE fact_version(corp_key VARCHAR, period_end VARCHAR, scope VARCHAR, item_std VARCHAR,
        value_kind VARCHAR, currency VARCHAR, unit VARCHAR, value BIGINT, grade VARCHAR, rcept_no VARCHAR,
        source VARCHAR, pit_eligible BOOLEAN, available_at VARCHAR)""")
    for r in fv_rows:
        d = {**KEYCOLS, "source": "api_latest", "pit_eligible": True, "grade": "B", **r}
        con.execute("INSERT INTO fact_version VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [d[k] for k in ["corp_key", "period_end", "scope", "item_std", "value_kind", "currency", "unit",
                                    "value", "grade", "rcept_no", "source", "pit_eligible", "available_at"]])
    con.execute("CREATE TABLE filing(corp_code VARCHAR, period_end VARCHAR, filed_date VARCHAR, rcept_no VARCHAR, value_bearing BOOLEAN, publication_verified BOOLEAN)")
    for row in filings:
        rc, d, vb = row[:3]
        pv = row[3] if len(row) > 3 else True
        con.execute("INSERT INTO filing VALUES ('C1','2018-12-31',?,?,?,?)", [d, rc, vb, pv])
    con.execute(VALUE_ASOF_SQL)
    return con


class TestValueAsof(unittest.TestCase):
    def test_same_day_two_amendments_uses_final_rcept(self):
        # 같은 날 정정 두 건 모두 값이 있고 값이 다르다 → 접수번호가 큰 쪽(최종본)을 쓴다. CONFLICT 로 막지 않는다.
        con = make([dict(value=10, rcept_no="20190502000001", available_at="2019-05-02"),
                    dict(value=20, rcept_no="20190502000002", available_at="2019-05-02")],
                   [("20190401000000", "2019-04-01", True), ("20190502000001", "2019-05-02", True),
                    ("20190502000002", "2019-05-02", True)])
        self.assertEqual(con.execute("select value, status, rcepts from value_asof('2019-06-01')").fetchall(),
                         [(20, "OK", ["20190502000002"])])

    def test_same_day_later_amendment_without_value_blocks(self):
        # 같은 날 더 큰 접수번호의 정정이 있는데 그 판의 값이 없다 → 앞 번호 판 값을 내주지 않는다
        con = make([dict(value=10, rcept_no="20190502000001", available_at="2019-05-02")],
                   [("20190401000000", "2019-04-01", True), ("20190502000001", "2019-05-02", True),
                    ("20190502000002", "2019-05-02", True)])
        self.assertEqual(con.execute("select value, status from value_asof('2019-06-01')").fetchall(),
                         [(None, "BLOCKED_AMENDMENT_NOT_RESTORED")])

    def test_same_day_attachment_only_later_filing_does_not_block(self):
        # 값을 바꾸지 않는 첨부 공시(value_bearing=False)는 막지 않는다
        con = make([dict(value=10, rcept_no="20190502000001", available_at="2019-05-02")],
                   [("20190401000000", "2019-04-01", True), ("20190502000001", "2019-05-02", True),
                    ("20190502000002", "2019-05-02", False)])
        self.assertEqual(con.execute("select value, status from value_asof('2019-06-01')").fetchall(), [(10, "OK")])

    def test_same_rcept_two_sources_disagree_is_conflict(self):
        con = make([dict(value=10, rcept_no="20190502000001", available_at="2019-05-02", source="api_latest"),
                    dict(value=11, rcept_no="20190502000001", available_at="2019-05-02", source="xbrl_restored")],
                   [("20190502000001", "2019-05-02", True)])
        self.assertEqual(con.execute("select value, status from value_asof('2019-06-01')").fetchall(), [(None, "CONFLICT")])

    def test_before_final_amendment_date_uses_earlier_version(self):
        con = make([dict(value=10, rcept_no="20190401000000", available_at="2019-04-01", grade="A2R"),
                    dict(value=20, rcept_no="20190502000002", available_at="2019-05-02")],
                   [("20190401000000", "2019-04-01", True), ("20190502000002", "2019-05-02", True)])
        self.assertEqual(con.execute("select value, status from value_asof('2019-04-15')").fetchall(), [(10, "OK")])
        self.assertEqual(con.execute("select value, status from value_asof('2019-06-01')").fetchall(), [(20, "OK")])

    def test_unverified_publication_date_filing_does_not_block(self):
        # CLOSEOUT-004-D2: 접수일 불일치 미검증 공시(publication_verified=False)는 기존 검증본을 차단하지 않는다
        con = make([dict(value=10, rcept_no="20190502000001", available_at="2019-05-02")],
                   [("20190401000000", "2019-04-01", True, True),
                    ("20190502000001", "2019-05-02", True, True),
                    ("20190503000002", "2019-05-04", True, False)])
        self.assertEqual(con.execute("select value, status from value_asof('2019-06-01')").fetchall(), [(10, "OK")])

    def test_IA_004_03_publication_date_vs_rcept_no_reversal_not_falsely_blocked(self):
        # IA-004-03 독립감사 반례: 판본 A(공표일 4/3, 접수번호 20200401000001)가 판본 B(공표일 4/2, 접수번호 20200402000001)보다 늦게 공표됨.
        # 공표일·접수번호를 동일 행에서 선택하므로 최신 공표본 A가 잘못 차단되지 않아야 한다.
        con = make([dict(value=100, rcept_no="20200401000001", available_at="2020-04-03"),
                    dict(value=90, rcept_no="20200402000001", available_at="2020-04-02")],
                   [("20200402000001", "2020-04-02", True, True),
                    ("20200401000001", "2020-04-03", True, True)])
        self.assertEqual(con.execute("select value, status, rcepts, latest_filed from value_asof('2020-04-10')").fetchall(),
                         [(100, "OK", ["20200401000001"], "2020-04-03")])


if __name__ == "__main__":
    unittest.main()
