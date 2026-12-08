"""pit_flags 시험 — 시점별 격리가 미래 공시에 흔들리지 않는지(G5A-REAUDIT-FIX-001 의무 1)."""
import unittest

import polars as pl

import pit_flags

VS = {"corp_key": pl.String, "period_end": pl.String, "scope": pl.String, "currency": pl.String, "item_std": pl.String,
      "value_kind": pl.String, "available_at": pl.String, "rcept_no": pl.String, "value": pl.Int64}
PS = {"corp_key": pl.String, "period_end": pl.String, "scope": pl.String, "available_at": pl.String}
A, L, E, R = "ifrs-full_Assets", "ifrs-full_Liabilities", "ifrs-full_Equity", "ifrs-full_Revenue"


def bs(corp, pe, at, a, l, e, rn, scope="CFS", cur="KRW", rev=None):
    rows = [(corp, pe, scope, cur, A, "cur_balance", at, rn, a), (corp, pe, scope, cur, L, "cur_balance", at, rn, l),
            (corp, pe, scope, cur, E, "cur_balance", at, rn, e)]
    if rev is not None:
        rows.append((corp, pe, scope, cur, R, "cur_3m", at, rn, rev))
    return rows


def frame(rows):
    return pl.DataFrame(rows, schema=VS, orient="row")


def per_of(ver):
    return ver.select(["corp_key", "period_end", "scope", "available_at"]).unique()


def run(ver):
    return pit_flags.compute(ver, per_of(ver), pl.DataFrame(schema={**VS}))


def flagged(h, t, rule=None):
    """t 시점에 격리된 (corp, period_end, scope, currency, rule). value_asof 의 available_at < t 경계와 같다."""
    r = h.filter((pl.col("flagged_from") < t) & (pl.col("flagged_until").is_null() | (pl.col("flagged_until") >= t)))
    if rule:
        r = r.filter(pl.col("rule") == rule)
    return set(map(tuple, r.select(["corp_key", "period_end", "scope", "currency", "rule"]).rows()))


def series_with_unit_error():
    """분기 시리즈; 2019-12-31 보고서만 1000배 큰 값(단위 오류), 이웃은 정상."""
    rows, base = [], 10**12
    plan = [("2018-03-31", "2018-05-15", 1), ("2018-06-30", "2018-08-14", 1), ("2018-09-30", "2018-11-14", 1),
            ("2018-12-31", "2019-03-30", 1), ("2019-03-31", "2019-05-15", 1), ("2019-06-30", "2019-08-14", 1),
            ("2019-09-30", "2019-11-14", 1), ("2019-12-31", "2020-03-30", 1000), ("2020-03-31", "2020-05-15", 1),
            ("2020-06-30", "2020-08-14", 1), ("2020-09-30", "2020-11-14", 1), ("2020-12-31", "2021-03-30", 1)]
    for i, (pe, at, k) in enumerate(plan):
        a = base * k + i * 10**9 * k
        rows += bs("C1", pe, at, a, a // 2, a - a // 2, f"{at.replace('-', '')}{i:06d}", rev=a // 4)
    return rows


class TestPitFlags(unittest.TestCase):
    def test_accounting_mismatch_flag_starts_at_filing_and_ends_at_amendment(self):
        rows = bs("C1", "2019-12-31", "2020-03-30", 1000 * 10**6, 400 * 10**6, 400 * 10**6, "R1") + \
               bs("C1", "2019-12-31", "2020-09-01", 1000 * 10**6, 400 * 10**6, 600 * 10**6, "R2")
        h = run(frame(rows))
        iv = h.filter(pl.col("rule") == "ACCOUNTING_MISMATCH").rows(named=True)
        self.assertEqual([(r["flagged_from"], r["flagged_until"]) for r in iv], [("2020-03-30", "2020-09-01")])
        self.assertEqual(flagged(h, "2020-03-30"), set())                      # 공시 당일(available_at < t 아님)은 아직 아님
        self.assertEqual(len(flagged(h, "2020-04-01")), 1)
        self.assertEqual(len(flagged(h, "2020-09-01")), 1)                      # 정정 공시일 값은 t=정정일에 아직 보이지 않음 → 격리 유지
        self.assertEqual(flagged(h, "2020-09-02"), set())

    def test_future_filings_do_not_change_past_flags(self):
        """전체 데이터와 t 이전 공시만의 데이터가 t 시점 격리 집합에서 같아야 한다 — 모든 시점에서."""
        ver = frame(series_with_unit_error() + bs("C2", "2019-12-31", "2020-03-30", 10**9, 10**8, 2 * 10**8, "X1") +
                    bs("C2", "2019-12-31", "2020-10-01", 10**9, 4 * 10**8, 6 * 10**8, "X2"))
        full = run(ver)
        self.assertGreater(full.height, 0)
        dates = sorted(set(ver["available_at"]))
        probes = dates + ["2019-01-01", "2021-12-31"]
        for cut in dates:
            part = run(ver.filter(pl.col("available_at") < cut))
            for t in [d for d in probes if d <= cut]:
                self.assertEqual(flagged(part, t), flagged(full, t), f"cut={cut} t={t}")

    def test_positive_control_batch_ledger_would_leak(self):
        """최종 상태만 보고 만든 사후 원장을 과거 시점에 소급 적용하면 표본이 바뀐다 — 시험이 누수를 잡을 힘이 있는지 보는 양성 대조.
        2020-03-30 원본은 정상, 2020-09-01 정정본에서야 불일치. t=2020-04-15 에는 정상 값이어야 한다."""
        ver = frame(bs("C1", "2019-12-31", "2020-03-30", 1000 * 10**6, 400 * 10**6, 600 * 10**6, "R1") +
                    bs("C1", "2019-12-31", "2020-09-01", 1000 * 10**6, 400 * 10**6, 300 * 10**6, "R2"))
        full = run(ver)
        t = "2020-04-15"
        causal = flagged(full, t, "ACCOUNTING_MISMATCH")
        ex_post = flagged(full, "2099-01-01", "ACCOUNTING_MISMATCH")      # 사후 원장 = 미래까지 본 최종 판정
        self.assertEqual(causal, set())
        self.assertEqual(len(ex_post), 1)
        self.assertNotEqual(causal, ex_post)                                # 사후 원장을 쓰면 t 표본이 달라진다 = 누수

    def test_scope_and_currency_are_separate_series(self):
        rows = bs("C1", "2019-12-31", "2020-03-30", 1000 * 10**6, 400 * 10**6, 400 * 10**6, "R1", scope="OFS") + \
               bs("C1", "2019-12-31", "2020-03-30", 1000 * 10**6, 400 * 10**6, 600 * 10**6, "R1", scope="CFS")
        h = run(frame(rows))
        self.assertEqual(flagged(h, "2020-04-01", "ACCOUNTING_MISMATCH"), {("C1", "2019-12-31", "OFS", "KRW", "ACCOUNTING_MISMATCH")})

    def test_non_krw_requires_exact_match(self):
        rows = bs("C1", "2019-12-31", "2020-03-30", 1000, 400, 599, "R1", cur="USD")
        h = run(frame(rows))
        self.assertEqual(len(flagged(h, "2020-04-01", "ACCOUNTING_MISMATCH")), 1)

    def test_scope_mixed_is_causal(self):
        rows = []
        for pe, at, sc in [("2018-12-31", "2019-03-30", "CFS"), ("2019-12-31", "2020-03-30", "CFS"), ("2020-12-31", "2021-03-30", "OFS")]:
            rows += bs("C1", pe, at, 1000, 500, 500, at, scope=sc)
        ver = frame(rows)
        full = run(ver)
        self.assertEqual(flagged(full, "2021-03-30", "SCOPE_MIXED"), set())
        self.assertGreater(len(flagged(full, "2021-04-01", "SCOPE_MIXED")), 0)
        self.assertEqual(flagged(run(ver.filter(pl.col("available_at") < "2021-03-30")), "2020-04-01", "SCOPE_MIXED"),
                         flagged(full, "2020-04-01", "SCOPE_MIXED"))

    def test_magnitude_flag_uses_latest_version(self):
        huge = pl.DataFrame([("C1", "2019-12-31", "CFS", A, "cur_balance", "2020-03-30", "R1", 3 * 10**15),
                             ("C1", "2019-12-31", "CFS", A, "cur_balance", "2020-09-01", "R2", 10**9)],
                            schema={k: VS[k] for k in ("corp_key", "period_end", "scope", "item_std", "value_kind", "available_at", "rcept_no", "value")}, orient="row")
        ver = frame([])
        h = pit_flags.compute(ver, pl.DataFrame(schema=PS), huge)
        iv = h.filter(pl.col("rule") == "MAGNITUDE").rows(named=True)
        self.assertEqual([(r["flagged_from"], r["flagged_until"]) for r in iv], [("2020-03-30", "2020-09-01")])


if __name__ == "__main__":
    unittest.main()
