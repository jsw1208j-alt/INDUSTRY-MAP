"""시점별(인과) 격리 판정 이력 — HEF-D01 G5A-REAUDIT-FIX-001 의무 1.

격리 원장(accounting·unit_scan·scope_mixed)은 전체 기간 데이터를 한꺼번에 보고 만든 '사후 품질관리(QC)' 판정이다.
그 판정을 t 시점 조회에 그대로 쓰면 t 이후에 공시된 이웃 값으로 t 시점 표본을 바꾸게 된다(미래정보 누수).
여기서는 같은 규칙을 '그 시점에 공시되어 있던 값만'으로 다시 계산한다.

방법: 한 기업의 공시 가능 시점(available_at) 하나마다 그 시점까지의 최신 판 값으로 시점 표본을 만들고 규칙을 적용한다.
시점 d 의 판정 상태가 바뀌는 곳마다 구간 [flagged_from, flagged_until] 을 남긴다.
  t 에서 격리 = flagged_from < t 이고 (flagged_until 이 없거나 flagged_until >= t)   (value_asof 의 available_at < t 와 같은 경계)
규칙(모두 fact_version 의 pit_eligible 값만 입력)
  ACCOUNTING_MISMATCH  자산 ≠ 부채+자본 중대 불일치 (범위·통화 단위)
  UNIT_SCAN            인접 기간 단위 오류 의심 (범위·통화 단위 시리즈, unit_scan.scan_series 와 decide 재사용)
  MAGNITUDE            2e15 이상 값이 최신 판에 있는 기간 (범위 '*')
  SCOPE_MIXED          연결→별도 또는 별도→연결 전환 후 1년 (범위 '*')
출력 테이블 pit_flag_history(corp_key, period_end, scope, currency, rule, flagged_from, flagged_until, detail)
scope·currency 가 '*' 이면 모든 범위·통화에 적용.
"""
import datetime as dt

import polars as pl

import unit_scan
from quarantine_guards import KRW_MATERIAL_ABS

MAGNITUDE_ABS = 2 * 10**15
ITEMS = {("ifrs-full_Assets", "cur_balance"): "assets", ("ifrs-full_Liabilities", "cur_balance"): "liabilities",
         ("ifrs-full_Equity", "cur_balance"): "equity", ("ifrs-full_Revenue", "cur_3m"): "revenue"}
RT = {"03": "1분기보고서", "06": "반기보고서", "09": "3분기보고서", "12": "사업보고서"}


def _acct_flag(a, l, e, cur):
    if a is None or l is None or e is None:
        return False
    gap = abs(a - l - e)
    if cur == "KRW":
        return gap > KRW_MATERIAL_ABS and gap > abs(a) // 1000
    return gap > 0


def _scope_mixed_periods(per_scope):
    """per_scope: {period_end: set(scope)} → 격리할 기간 집합. build_l2 규칙: 연결 있으면 연결, 아니면 별도; 이웃 기간과 선택이 다르면 전환."""
    periods = sorted(per_scope)
    sel = {p: ("CFS" if "CFS" in per_scope[p] else "OFS") for p in periods}
    switches = [p for i, p in enumerate(periods) if i and sel[p] != sel[periods[i - 1]]]
    out = set()
    for s in switches:
        sd = dt.date.fromisoformat(s)
        end = sd.replace(year=sd.year + 1)
        for p in periods:
            pd_ = dt.date.fromisoformat(p)
            if sd <= pd_ < end:
                out.add(p)
    return out


def _intervals(history):
    """history: [(event_date, set(keys))] 시간순 → [(key, from, until|None)]."""
    open_, out = {}, []
    for d, keys in history:
        for k in list(open_):
            if k not in keys:
                out.append((k, open_.pop(k), d))
        for k in keys:
            open_.setdefault(k, d)
    out.extend((k, f, None) for k, f in open_.items())
    return out


def compute(ver: pl.DataFrame, per: pl.DataFrame, huge: pl.DataFrame) -> pl.DataFrame:
    """ver: corp_key, period_end, scope, currency, item_std, value_kind, available_at, rcept_no, value (eligible, 지표 4종)
    per: corp_key, period_end, scope, available_at (eligible 전 항목의 판 존재 — 범위 선택용)
    huge: corp_key, period_end, scope, item_std, value_kind, available_at, rcept_no, value (그 키의 모든 판; 어느 판이든 2e15 이상이 있던 키만)"""
    rows = []

    def emit(corp, pe, scope, cur, rule, f, u, detail=""):
        rows.append({"corp_key": corp, "period_end": pe, "scope": scope, "currency": cur, "rule": rule,
                     "flagged_from": f, "flagged_until": u, "detail": detail})

    ver = ver.with_columns(pl.col("item_std").alias("_i"))
    # --- 회계 불일치·단위 오류: (기업, 범위, 통화) 시리즈
    for (corp, scope, cur), g in ver.group_by(["corp_key", "scope", "currency"], maintain_order=True):
        recs = sorted(((r["available_at"], r["rcept_no"] or "", r["period_end"], ITEMS[(r["item_std"], r["value_kind"])], r["value"])
                       for r in g.iter_rows(named=True) if (r["item_std"], r["value_kind"]) in ITEMS))
        cur_vals, hist_a, hist_u, i, n = {}, [], [], 0, len(recs)
        while i < n:
            d = recs[i][0]
            while i < n and recs[i][0] == d:
                _, _, pe, m, v = recs[i]
                cur_vals[(pe, m)] = v
                i += 1
            periods = sorted({pe for pe, _ in cur_vals})
            ka = {(pe,) for pe in periods if _acct_flag(cur_vals.get((pe, "assets")), cur_vals.get((pe, "liabilities")), cur_vals.get((pe, "equity")), cur)}
            hits = {}
            for m in ("assets", "liabilities", "revenue"):
                srs = sorted(((unit_scan.qidx(pe), pe, RT[pe[5:7]], abs(float(cur_vals[(pe, m)]))) for pe in periods
                              if (pe, m) in cur_vals and cur_vals[(pe, m)]), key=lambda r: (r[0], r[2]))
                for (pe, rt), info in unit_scan.scan_series(srs).items():
                    hits.setdefault(pe, {})[m] = info
            ku = {(pe,) for pe, ms in hits.items() if unit_scan.decide(ms) == "QUARANTINE"}
            hist_a.append((d, ka))
            hist_u.append((d, ku))
        for (pe,), f, u in _intervals(hist_a):
            emit(corp, pe, scope, cur, "ACCOUNTING_MISMATCH", f, u)
        for (pe,), f, u in _intervals(hist_u):
            emit(corp, pe, scope, cur, "UNIT_SCAN", f, u)
    # --- 크기 이상: 같은 키의 최신 판이 2e15 이상이면 그 기간 전체(범위·통화 '*') 격리
    if huge.height:
        for (corp,), g in huge.group_by(["corp_key"], maintain_order=True):
            recs = sorted((r["available_at"], r["rcept_no"] or "", (r["period_end"], r["scope"], r["item_std"], r["value_kind"]), r["value"])
                          for r in g.iter_rows(named=True))
            cur_vals, hist, i, n = {}, [], 0, len(recs)
            while i < n:
                d = recs[i][0]
                while i < n and recs[i][0] == d:
                    cur_vals[recs[i][2]] = recs[i][3]
                    i += 1
                hist.append((d, {(k[0],) for k, v in cur_vals.items() if v is not None and abs(v) >= MAGNITUDE_ABS}))
            for (pe,), f, u in _intervals(hist):
                emit(corp, pe, "*", "*", "MAGNITUDE", f, u)
    # --- 범위 혼합: 기업 단위
    for (corp,), g in per.group_by(["corp_key"], maintain_order=True):
        recs = sorted((r["available_at"], r["period_end"], r["scope"]) for r in g.iter_rows(named=True))
        seen, hist, i, n = {}, [], 0, len(recs)
        while i < n:
            d = recs[i][0]
            while i < n and recs[i][0] == d:
                seen.setdefault(recs[i][1], set()).add(recs[i][2])
                i += 1
            hist.append((d, {(p,) for p in _scope_mixed_periods(seen)}))
        for (pe,), f, u in _intervals(hist):
            emit(corp, pe, "*", "*", "SCOPE_MIXED", f, u)
    schema = {"corp_key": pl.String, "period_end": pl.String, "scope": pl.String, "currency": pl.String, "rule": pl.String,
              "flagged_from": pl.String, "flagged_until": pl.String, "detail": pl.String}
    return pl.DataFrame(rows, schema=schema).sort(["corp_key", "period_end", "rule", "scope", "currency", "flagged_from"])


def _q(con, sql):
    return pl.from_arrow(con.execute(sql).to_arrow_table())


def load_inputs(con):
    """저장소 연결 → compute 입력. fact_version 중 pit_eligible 값만 쓴다."""
    ors = " OR ".join(f"(item_std='{i}' AND value_kind='{k}')" for (i, k) in ITEMS)
    base = "pit_eligible AND available_at IS NOT NULL AND value IS NOT NULL"
    ver = _q(con, f"SELECT corp_key, period_end, scope, currency, item_std, value_kind, available_at, rcept_no, value FROM fact_version WHERE {base} AND currency IS NOT NULL AND ({ors})")
    per = _q(con, f"SELECT DISTINCT corp_key, period_end, scope, available_at FROM fact_version WHERE {base}")
    huge = _q(con, f"""SELECT f.corp_key, f.period_end, f.scope, f.item_std, f.value_kind, f.available_at, f.rcept_no, f.value FROM fact_version f
        WHERE f.pit_eligible AND f.available_at IS NOT NULL AND f.value IS NOT NULL
          AND EXISTS (SELECT 1 FROM fact_version h WHERE h.pit_eligible AND h.value IS NOT NULL AND abs(h.value) >= {MAGNITUDE_ABS}
                      AND h.corp_key=f.corp_key AND h.period_end=f.period_end AND h.scope=f.scope AND h.item_std=f.item_std AND h.value_kind=f.value_kind)""")
    return ver, per, huge


def build(con):
    ver, per, huge = load_inputs(con)
    h = compute(ver, per, huge)
    con.register("pit_flag_df", h.to_arrow())
    con.execute("CREATE TABLE pit_flag_history AS SELECT * FROM pit_flag_df")
    return h.height
