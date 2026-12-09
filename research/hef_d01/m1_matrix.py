"""M1 표본 행렬 — 장부 규칙(사후 QC) 적용 전후를 행 단위로 비교하고, 제외가 기점 시점에 알 수 있던 것인지 분류한다 (G5A-REAUDIT-FIX-001 의무 8·1).

연구소 코드는 수정하지 않는다. m1_final_sample.build 로 기본(규칙 없음)·최종(격리 원장 적용) 장부를 만들고 e01_matrix.py 를 각각 돌려
(규칙 A·B × 개발·보정·독립시험 × h=1,2) 행 기록을 얻는다. 기본에는 있고 최종에서 빠진 행마다 원인 원장 항목을 찾아 분류한다.
  PIT_KNOWN         입력 쪽 보고서에 대한 격리 판정이 시점별 판정(pit_flag_history·지주사 알려진 날)으로 기점 이전에 이미 나와 있었다 → 그 시점 표본에서도 빠진다
  INPUT_QC_ONLY     입력 쪽 보고서가 사후 원장에는 있으나 기점 시점에는 알 수 없었다(시점별 판정이 없거나 기점 이후) → 미래 정보로 표본을 정리한 것
  IDENTITY_OPEN_FIRM 법인 동일성 미확정으로 회사 전체가 빠짐 — KRX 등 사후 증거로 정한 제외(기점 시점에 알 수 없음)
  TARGET_SIDE       정답(목표) 쪽 보고서가 원인 → 결과 값 품질로 행을 거르는 결과 의존 선택. 기점 시점에 알 수 없다.
rows_pit_estimate_unconfirmed = 기본 행 − PIT_KNOWN 행. 확정 표본이 아니다(estimate_status=ESTIMATE_NOT_CONFIRMED):
  연구소 장부 코드가 시점 인식이 없어 시점 표본을 직접 만들 수 없고, 장부 규칙으로 빠진 행만 분류한 근사다.
CLOSEOUT-002 의무 7: 시점별 격리 판정은 구간 전체로 본다 — 기점 t0 에 활성(flagged_from < t0 이고 flagged_until 이 없거나 >= t0)이고,
  격리의 범위(scope)·통화(currency)가 그 M1 보고서의 범위(fs)·통화(cur)와 맞을 때('*' 는 모두)만 PIT_KNOWN.
  지주사 매출은 근거 기간 이후 보고서이면서 근거 공시일(holding_known_from) < t0 일 때만 PIT_KNOWN.
usage: python m1_matrix.py M1_OUT M1_CODE_DIR GUARDS HOLDING_CSV OPEN_CSV STORE WORK_DIR OUT_DIR
"""
import csv
import datetime as dt
import gzip
import json
import os
import shutil
import sys
from collections import Counter, defaultdict

import duckdb

import m1_final_sample as M

PRIORITY = ("PIT_KNOWN", "INPUT_QC_ONLY", "TARGET_SIDE")
ESTIMATE_STATUS = "ESTIMATE_NOT_CONFIRMED"
RULES = {"UNIT_OR_MAGNITUDE_REPORT": ("UNIT_SCAN", "MAGNITUDE"), "ACCOUNTING_MISMATCH": ("ACCOUNTING_MISMATCH",)}
REP_PE = {"11013": "03-31", "11012": "06-30", "11014": "09-30", "11011": "12-31"}


def qidx_of_period(pe):
    y, m = int(pe[:4]), int(pe[5:7])
    return y * 4 + m // 3 - 1


def origin_date(oi):
    y, qq = divmod(oi, 4)
    m = 3 * (qq + 1)
    last = {3: 31, 6: 30, 9: 30, 12: 31}[m]
    return f"{y}-{m:02d}-{last}"


def classify_drop(entries, rec, pit_active):
    """entries: [(slug, stock, period_end, report_type, reason)] 그 행의 장부 슬러그 항목. rec: dict(oi,q,tq).
    pit_active(slug, stock, period_end, reason, t0) → 기점 t0 에 그 격리가 시점별 판정으로 활성인가. 반환: PRIORITY 중 하나 또는 None."""
    t0 = origin_date(rec["oi"])
    in_q = set(range(rec["q"] - 7, rec["q"] + 1))
    tg_q = set(range(rec["tq"] - 3, rec["tq"] + 1))
    found = set()
    for slug, stock, pe, rt, why, *_ in entries:
        qi = qidx_of_period(pe)
        if qi in in_q:
            found.add("PIT_KNOWN" if pit_active(slug, stock, pe, why, t0) else "INPUT_QC_ONLY")
        elif qi in tg_q:
            found.add("TARGET_SIDE")
    for p in PRIORITY:
        if p in found:
            return p
    return None


def make_pit_active(flags, hold, ctx):
    """flags: [(stock, period_end, scope, currency, rule, flagged_from, flagged_until)]
    hold: {stock: (holding_from_period, holding_known_from)}  ctx: {(slug, period_end): (scope, currency)} — M1 보고서의 범위·통화.
    보고서 범위·통화를 모르면 범위·통화가 '*' 인 격리만 맞는 것으로 본다(추정치를 PIT 쪽으로 부풀리지 않는다)."""
    idx = defaultdict(list)
    for stock, pe, sc, cur, rule, f, u in flags:
        idx[(stock, pe, rule)].append((sc, cur, f, u))

    def active(slug, stock, pe, why, t0):
        if why == "HOLDING_REVENUE_MISSING":
            h = hold.get(stock)
            return bool(h and h[1] and pe >= h[0] and h[1] < t0)
        sc0, cur0 = ctx.get((slug, pe), (None, None))
        for r in RULES.get(why, ()):
            for sc, cur, f, u in idx.get((stock, pe, r), []):
                if (sc == "*" or sc == sc0) and (cur == "*" or cur == cur0) and f < t0 and (u is None or u >= t0):
                    return True
        return False
    return active


def load_ctx(m1_out):
    ctx = {}
    d = os.path.join(m1_out, "fshist")
    for f in sorted(os.listdir(d)):
        if not f.endswith(".json.gz"):
            continue
        with gzip.open(os.path.join(d, f)) as fh:
            book = json.load(fh)
        for k, v in book.items():
            if isinstance(v, dict) and "_" in k and k.split("_")[1] in REP_PE:
                y, rc = k.split("_")
                ctx[(f[:-8], f"{y}-{REP_PE[rc]}")] = (v.get("fs"), v.get("cur"))
    return ctx


def load_pit(store, m1_out):
    con = duckdb.connect(store, read_only=True)
    flags = con.execute("""SELECT e.stock_code, h.period_end, h.scope, h.currency, h.rule, h.flagged_from, h.flagged_until
                           FROM pit_flag_history h JOIN entity e ON e.corp_code=h.corp_key""").fetchall()
    hold = {s: (p, k) for s, p, k in con.execute(
        "SELECT stock_code, holding_from_period, holding_known_from FROM entity WHERE holding_from_period IS NOT NULL").fetchall()}
    con.close()
    return make_pit_active(flags, hold, load_ctx(m1_out))


def read_records(path):
    out = defaultdict(set)
    for r in csv.DictReader(open(path, encoding="utf-8")):
        out[(r["option"], r["role"], int(r["h"]))].add((r["slug"], int(r["oi"]), int(r["q"]), int(r["tq"])))
    return out


def summarize(base, final, ledger, pit_active, dropped_slugs=frozenset()):
    by_slug = defaultdict(list)
    for e in ledger:
        by_slug[e[0]].append(e)
    rows = []
    for key in sorted(base):
        b, f = base[key], final.get(key, set())
        cnt = Counter()
        for slug, oi, q, tq in b - f:
            if slug in dropped_slugs:
                cnt["IDENTITY_OPEN_FIRM"] += 1      # 회사 통째 제외(법인 동일성 미확정) — 사후 증거 기반
                continue
            c = classify_drop(by_slug.get(slug, []), {"oi": oi, "q": q, "tq": tq}, pit_active)
            cnt[c or "NO_CAUSE_FOUND"] += 1
        firms = lambda s: len({x[0] for x in s})
        rows.append(dict(option=key[0], role=key[1], h=key[2], rows_base=len(b), rows_qc=len(f), firms_base=firms(b), firms_qc=firms(f),
                         dropped=len(b - f), dropped_pit_known=cnt["PIT_KNOWN"], dropped_input_qc_only=cnt["INPUT_QC_ONLY"],
                         dropped_target_side=cnt["TARGET_SIDE"], dropped_identity_open_firm=cnt["IDENTITY_OPEN_FIRM"],
                         dropped_no_cause_found=cnt["NO_CAUSE_FOUND"],
                         rows_pit_estimate_unconfirmed=len(b) - cnt["PIT_KNOWN"], estimate_status=ESTIMATE_STATUS,
                         added_by_rules=len(f - b)))
    return rows


def main():
    m1_out, code_dir, guards, holding, open_csv, store, work, out = sys.argv[1:9]
    e01 = os.path.join(work, "e01_matrix.py")
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "e01_matrix.py"), e01)
    info = json.load(open(os.path.join(m1_out, "company_info.json")))
    open_ids = [r["stock_code"] for r in M.rd(open_csv) if r["reason_code"] == "IDENTITY_OPEN"]
    rules = M.load_rules(guards, holding, open_ids)
    recs, ledger, dropped, ims = {}, [], [], {}
    for tag, apply in (("base", False), ("final", True)):
        im, led, drp = M.build(m1_out, code_dir, work, rules, info, tag, apply)
        M.run_all(im, e01)
        recs[tag] = read_records(os.path.join(im, "e01_out", "records.csv"))
        ims[tag] = im
        if apply:
            ledger, dropped = led, drp
    dropped_slugs = {s for s, _ in dropped}
    # 동일성 미확정으로 장부에서 통째로 빠진 회사: 최종 기록에 없으므로 원인은 IDENTITY_OPEN(사후 QC)
    summary = summarize(recs["base"], recs["final"], ledger, load_pit(store, m1_out), dropped_slugs)
    cols = list(summary[0])
    with open(os.path.join(out, "m1_matrix_pit_vs_qc.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(summary)
    for tag in ("base", "final"):
        shutil.copy(os.path.join(ims[tag], "e01_out", "matrix_options.csv"), os.path.join(out, f"m1_matrix_{tag}.csv"))
        shutil.copy(os.path.join(ims[tag], "research", "m1", "out", "M1_HISTORY_COVERAGE.csv"), os.path.join(out, f"m1_coverage_{tag}.csv"))
    meta = json.load(open(os.path.join(ims["final"], "e01_out", "matrix_meta.json"), encoding="utf-8"))
    meta["pit_estimate_note"] = ("rows_pit_estimate_unconfirmed 는 확정 표본이 아니다(ESTIMATE_NOT_CONFIRMED). 연구소 장부 코드가 시점 인식이 없어 "
                                 "기본 행에서 기점 시점에 활성이던 시점별 격리(구간·범위·통화 일치) 제외만 뺀 근사다. 확정 표본은 rows_base(규칙 없음)와 rows_qc(사후 QC)뿐이다.")
    with open(os.path.join(out, "m1_matrix_meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(out, "m1_matrix_ledger.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["slug", "stock_code", "period_end", "report_type", "reason", "action"])
        w.writerows(ledger)
    with open(os.path.join(out, "m1_matrix_firms_dropped.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["slug", "stock_code", "reason"])
        w.writerows([(s, c, "IDENTITY_OPEN") for s, c in dropped])
    print(json.dumps({"ledger_entries": len(ledger), "firms_dropped": len(dropped), "rows": len(summary)}))


if __name__ == "__main__":
    main()
