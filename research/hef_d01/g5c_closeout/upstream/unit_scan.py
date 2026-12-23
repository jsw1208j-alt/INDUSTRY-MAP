"""인접 기간 단위 오류 전수 검사 (HEF-D01-G5A-FINAL-001 의무 1).

2e15 절대 기준(parse_bulk MAGNITUDE_SUSPECT)에 걸리지 않는 '기준 미만' 단위 오류를 찾는다.
값은 고치지 않는다. 의심 보고서(회사·기간·보고서종류)를 통째로 격리 목록에 올릴 뿐이다.

대상 시계열(core_long, |값|>0) — 시리즈 키는 (회사, 연결·별도 범위, 통화, 지표). 범위·통화가 다른 값끼리는 이웃이 아니다 (G5A-REAUDIT-FIX-001 의무 4).
  assets(cur_balance) · liabilities(cur_balance) · revenue(cur_3m)
이웃 정의: 같은 시리즈에서 분기 번호 차이 1..3 안에 있는 앞·뒤 보고서 각 최대 3개. 한쪽 이웃이 2개 미만이면 그쪽은 '없음'.
각 쪽 기준값 = 이웃 중앙값. 한쪽의 이웃들 사이 최대/최소 > 10 이면 그쪽은 안정적이지 않으므로 '없음' 으로 본다.
단위 이탈 판정(지표별)
  (자산 한정) 양쪽 모두 100배 이상 같은 방향으로 이탈 후 복귀(SPIKE_STRONG)도 단위 이탈과 같이 본다
  양쪽 이웃이 모두 있고 두 쪽 모두에 대해 |log10(값/기준)| 이 3 또는 6 의 ±0.5 이내이고 방향이 같다  → BOTH
  한쪽만 이웃이 있고(계열 끝) 그쪽에 대해 같은 조건 → EDGE (자산·부채만 인정; 매출 단독 EDGE 는 검토로만)
보고서 격리 조건
  자산이 단위 이탈이거나, 세 지표 중 둘 이상이 단위 이탈 → 격리(QUARANTINE)
  그 밖의 단위 이탈(매출만 등), 양쪽 모두 30배 이상 벗어났으나 10^3·10^6 대역이 아닌 경우 → 검토(REVIEW), 격리하지 않음
한계: 3개 보고서 이상 연속으로 같은 오류가 있으면 검출하지 못한다(이웃 중앙값이 오염됨). 이는 검토 목록 밖의 잔여 위험이다.
"""
import csv
import os
import sys

import numpy as np
import polars as pl

METRICS = (("assets", "cur_balance"), ("liabilities", "cur_balance"), ("revenue", "cur_3m"))
BAND_TOL = 0.5
REVIEW_MIN = 30.0
STABLE_SPREAD = 10.0
WINDOW = 3          # 분기 번호 차이
MIN_SIDE = 2        # 한쪽 이웃 최소 개수
KEY = ["stock_code", "period_end", "report_type"]


def qidx(period_end: str) -> int:
    y, m = int(period_end[:4]), int(period_end[5:7])
    return y * 4 + (m - 1) // 3


def _side(vals):
    """한쪽 이웃 값 목록 → 중앙값 또는 None(2개 미만·불안정)."""
    if len(vals) < MIN_SIDE:
        return None
    if max(vals) / min(vals) > STABLE_SPREAD:
        return None
    return float(np.median(vals))


def _band(logr: float):
    """log10 비율이 10^3 또는 10^6 대역이면 (3|6, 부호) 아니면 None."""
    a = abs(logr)
    for b in (3, 6):
        if abs(a - b) <= BAND_TOL:
            return b, 1 if logr > 0 else -1
    return None


def scan_series(rows):
    """rows: [(qidx, period_end, report_type, value>0)] 한 회사·한 지표, 시간순. 반환: {(period_end, report_type): dict}"""
    out = {}
    q = [r[0] for r in rows]
    for i, (qi, pe, rt, v) in enumerate(rows):
        left = [r[3] for r in rows[:i] if 1 <= qi - r[0] <= WINDOW][-WINDOW:]
        right = [r[3] for r in rows[i + 1:] if 1 <= r[0] - qi <= WINDOW][:WINDOW]
        ml, mr = _side(left), _side(right)
        if ml is None and mr is None:
            continue
        lr = np.log10(v / ml) if ml else None
        rr = np.log10(v / mr) if mr else None
        kind = None
        if lr is not None and rr is not None:
            bl, br = _band(lr), _band(rr)
            if bl and br and bl[1] == br[1]:
                kind = "BOTH"
            elif abs(lr) >= 2 and abs(rr) >= 2 and lr * rr > 0:
                kind = "SPIKE_STRONG"        # 10^3·10^6 대역은 아니지만 양쪽 모두 100배 이상 이탈 후 복귀
            elif abs(lr) >= np.log10(REVIEW_MIN) and abs(rr) >= np.log10(REVIEW_MIN) and lr * rr > 0:
                kind = "SPIKE_NONBAND"
        else:
            lone = lr if lr is not None else rr
            if _band(lone):
                kind = "EDGE"
            elif abs(lone) >= np.log10(REVIEW_MIN):
                kind = "EDGE_NONBAND"
        if kind:
            out[(pe, rt)] = {"kind": kind, "ratio_prev": (v / ml) if ml else None, "ratio_next": (v / mr) if mr else None, "value_abs": v}
    return out


def decide(ms):
    """한 보고서의 지표별 판정 {metric: info} → QUARANTINE | REVIEW. 자산이 단위 이탈이거나 세 지표 중 둘 이상이 단위 이탈이면 격리, 아니면 검토."""
    band = {m: i for m, i in ms.items() if i["kind"] in ("BOTH", "EDGE") or (m == "assets" and i["kind"] == "SPIKE_STRONG")}
    return "QUARANTINE" if ("assets" in band or len(band) >= 2) else "REVIEW"


def scan(selected_path: str):
    """core_long.parquet(범위·통화 열 필요) → (quarantine rows, review rows)."""
    lf = (pl.scan_parquet(selected_path)
          .filter(pl.col("value_int").is_not_null() & (pl.col("value_int") != 0))
          .filter(pl.any_horizontal([(pl.col("metric") == m) & (pl.col("role") == r) for m, r in METRICS]))
          .select("stock_code", "scope", "currency", "period_end", "report_type", "metric", pl.col("value_int").abs().cast(pl.Float64).alias("v")))
    D = (lf.group_by(["stock_code", "scope", "currency", "period_end", "report_type", "metric"]).agg(pl.col("v").max())
         .sort("stock_code", "scope", "currency", "period_end", "report_type", "metric").collect())
    hits = {}   # (stock, pe, rt) -> {metric: info}
    for (stock, scope, cur, metric), g in D.group_by(["stock_code", "scope", "currency", "metric"], maintain_order=True):
        rows = sorted(((qidx(pe), pe, rt, v) for pe, rt, v in zip(g["period_end"], g["report_type"], g["v"])), key=lambda r: (r[0], r[2]))
        for (pe, rt), info in scan_series(rows).items():
            hits.setdefault((stock, scope, cur, pe, rt), {})[metric] = info
    quarantine, review = [], []
    for (stock, scope, cur, pe, rt), ms in sorted(hits.items()):
        cls = decide(ms)
        row = {"stock_code": stock, "scope": scope, "currency": cur, "period_end": pe, "report_type": rt, "decision": cls,
               "metrics": ";".join(sorted(ms)), "kinds": ";".join(f"{m}:{ms[m]['kind']}" for m in sorted(ms)),
               "ratio_prev": _fmt(next((ms[m]["ratio_prev"] for m in ("assets", "liabilities", "revenue") if m in ms and ms[m]["ratio_prev"]), None)),
               "ratio_next": _fmt(next((ms[m]["ratio_next"] for m in ("assets", "liabilities", "revenue") if m in ms and ms[m]["ratio_next"]), None))}
        (quarantine if cls == "QUARANTINE" else review).append(row)
    return quarantine, review


def _fmt(x):
    return "" if x is None else f"{x:.6g}"


FIELDS = ["stock_code", "scope", "currency", "period_end", "report_type", "decision", "metrics", "kinds", "ratio_prev", "ratio_next"]


def write(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def main():
    sel, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    q, r = scan(sel)
    write(q, os.path.join(out, "unit_scan_quarantine.csv"))
    write(r, os.path.join(out, "unit_scan_review.csv"))
    print({"quarantine_reports": len(q), "review_reports": len(r), "quarantine_firms": len({x['stock_code'] for x in q})})


if __name__ == "__main__":
    main()
