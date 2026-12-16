"""원천 절단 end-to-end 접두 불변 시험 (HEF-D01-G5A-CLOSEOUT-002 의무 3).

이미 판정이 끝난 fact_version 을 자르는 검사(final_sample_leak_check.truncated_keys)와 달리, 여기서는 원천 자료를 시점 t 로 자른 뒤
build_store.py 를 처음부터 다시 실행한다. 판본 판정(versioning)·지주사 알려진 날·시점별 격리(pit_flags)가 모두 잘린 원천에서 다시 계산된다.
그 저장소의 t 시점 조회가 전체 원천으로 만든 저장소의 t 시점 조회와 행 단위로 같아야 한다(미래 원천이 과거 시점 결과를 바꾸지 않음).

원천 절단 규칙 (t 는 YYYY-MM-DD, 접수일 < t 인 것만 남긴다 — 조회 경계 available_at < t 와 같다)
  filings_periodic.json   공시 목록: 접수일 < t
  fshist/*.json.gz        API 최신판 값: 그 값을 낸 접수번호의 접수일(공시 목록의 날짜, 없으면 접수번호 앞 8자리) < t
  xbrl_restored.json      XBRL 원본 복원값: 같은 기준
  company_info.json       회사 기본정보(고유번호·종목코드·결산월) — 그대로 두되, 관찰 날짜(KST)가 t 이후(같은 날 포함)인 현재 스냅샷 관찰은
                          관찰 시각(seen_at)을 지운다. 종목코드는 관찰 시각을 알려진 날로 하는 연결 근거로만 쓰이므로, t 시점에 없던 관찰이
                          이전 연결의 효력 종료(SUPERSEDED_BY_LATER_SNAPSHOT)를 통해 결과를 바꾸지 못하게 한다.
  법인-증권 연결 원장     (--link-ledger, DB-024) 알려진 날(known_at) < t 인 행만.
  법인 상장 시장 원장     (--entity-ledger, DB-024 후속) 알려진 날(known_at = 접수일) < t 인 행만.
  KRX 상장 구간           (DB-024) 시작일 <= t 인 구간만, 종료일이 t 이후면 종료일·종료 사유를 비운다(t 시점에는 아직 모르는 폐지).
                          식별 분류(krx_identity_*.csv)는 사후 QC 전용이라 그대로 둔다.
  지주사 근거 CSV         근거 기간(holding_from_period) < t 인 행만. 근거가 공시된 날은 build_store 가 잘린 공시 목록에서 다시 정한다.
                          (L1 일괄 자료는 파일 생성일이 모두 2023 년 이후라 접수일 단위로 자를 수 없다 → 기간 단위로 자른다)
  L2·G3·G4·카드·가드     그대로. 엄격 PIT 조회(value_asof·strict_value_asof·strict_listed_value_asof·entity_class_asof)가 읽지 않거나
                          (L2·카드·가드는 bulk_latest 보기·사후 QC 전용) 시점 경계로 이미 걸러지는(KRX 상장 구간) 자료다.
비교 대상 조회: value_asof, strict_value_asof, strict_listed_value_asof(KRX 있을 때), research_eligible_*, entity_class_asof(반환하는 모든 열),
  security_link_asof·filing_entities_asof(DB-024, 모든 열: 법인 키·증권 키·근거·보류 사유).
비교에서 빼는 미래 전용 운영 메타데이터(조회 결과에 나오지 않음): store_meta.built_at, security_link.valid_to·valid_to_basis·acquired_at,
  security_link_rejected, 각 단계 로그의 실행 시각. 조회 매크로는 이 열들을 출력하지 않는다.
목록 열(grades·rcepts·sources)은 정렬해 비교한다. 결과 = 조회별 (전체에만, 절단에만) 행 수. 모두 0 이어야 통과.
사용: python prefix_invariance.py --code CODE_DIR --full FULL_STORE --work WORK_DIR --out OUT_JSON
          --l2 L2 --m1 M1 --g3 G3 --g4 G4 --fv FV --hold HOLD_CSV --guards GUARDS [--krx KRX] T [T ...]
"""
import argparse
import csv
from datetime import date
import gzip
import json
import os
import shutil
import subprocess
import sys
import time

import duckdb

import security_links
from versioning import date_supported

M1_FILES = ("company_info.json", "filings_periodic.json", "xbrl_restored.json")
VALUE_COLS = ("corp_key, period_end, scope, item_std, value_kind, currency, unit, available_at, value, status, "
              "list_sort(grades) AS grades, list_sort(rcepts) AS rcepts, list_sort(sources) AS sources, latest_filed")
QUERIES = {
    "value_asof": VALUE_COLS,
    "strict_value_asof": VALUE_COLS,
    "strict_listed_value_asof": VALUE_COLS,
    "research_eligible_value_asof": VALUE_COLS + ", revenue_comparability_status",
    "research_eligible_listed_value_asof": VALUE_COLS + ", revenue_comparability_status",
    "entity_class_asof": "*",
    "security_link_asof": "*",
    "filing_entities_asof": "*",
    "entity_listing_asof": "*",
    "listed_entities_asof": "*",
}


def _visible_receipt(receipt, dates, cutoff):
    if not isinstance(receipt, str) or len(receipt) != 14 or not receipt.isascii() or not receipt.isdigit():
        return False
    filed = dates.get(receipt, receipt[:8])
    if not date_supported(receipt, filed):
        return False
    try:
        return date.fromisoformat(filed) < cutoff
    except ValueError:
        return False


def truncate_sources(m1, hold, t, out):
    """원천을 t 로 잘라 out/m1, out/holding.csv 에 쓴다. 남긴·뺀 건수를 돌려준다."""
    cutoff = date.fromisoformat(t)
    om1 = os.path.join(out, "m1")
    os.makedirs(os.path.join(om1, "fshist"), exist_ok=True)
    stats = {}
    # 현재 스냅샷 관찰(seen_at)은 연결 근거다. 관찰 날짜(KST)가 t 이후(같은 날 포함)이면 t 시점에는 없던 근거이므로 관찰 시각을 지워
    #  build_store 가 근거로 쓰지 않게 한다(SNAPSHOT_WITHOUT_OBSERVATION_TIME 으로 거부). 회사 기본정보의 다른 칸은 그대로 둔다.
    with open(os.path.join(m1, "company_info.json"), encoding="utf-8") as fh:
        ci = json.load(fh)
    n_seen = n_cut = 0
    for c in (ci.values() if isinstance(ci, dict) else ci):
        if isinstance(c, dict) and c.get("seen_at"):
            n_seen += 1
            k = security_links.kst_date(c["seen_at"])
            if k is None or k >= t:
                c.pop("seen_at")
                n_cut += 1
    stats["snapshot_observations"] = [n_seen, n_seen - n_cut]
    with open(os.path.join(om1, "company_info.json"), "w", encoding="utf-8") as fh:
        json.dump(ci, fh, ensure_ascii=False)
    with open(os.path.join(m1, "filings_periodic.json"), encoding="utf-8") as fh:
        fp = json.load(fh)
    dates = {r[0]: r[1] for lst in fp.values() for r in lst}
    fpt = {slug: [r for r in lst if _visible_receipt(r[0], dates, cutoff) and date_supported(r[0], r[1])] for slug, lst in fp.items()}
    stats["filings"] = [sum(map(len, fp.values())), sum(map(len, fpt.values()))]
    with open(os.path.join(om1, "filings_periodic.json"), "w", encoding="utf-8") as fh:
        json.dump(fpt, fh, ensure_ascii=False)
    kept = total = 0
    for f in sorted(os.listdir(os.path.join(m1, "fshist"))):
        if not f.endswith(".json.gz"):
            continue
        with gzip.open(os.path.join(m1, "fshist", f)) as fh:
            d = json.load(fh)
        o = {}
        for k, v in d.items():
            if isinstance(v, dict) and ("rcept_no" in v or "std" in v):
                total += 1
                if _visible_receipt(v.get("rcept_no"), dates, cutoff):
                    o[k] = v
                    kept += 1
            else:
                o[k] = v
        with gzip.open(os.path.join(om1, "fshist", f), "wt", encoding="utf-8") as fh:
            json.dump(o, fh, ensure_ascii=False)
    stats["fshist_reports"] = [total, kept]
    with open(os.path.join(m1, "xbrl_restored.json"), encoding="utf-8") as fh:
        xr = json.load(fh)
    xt = {k: v for k, v in xr.items() if _visible_receipt(v.get("rcept_no"), dates, cutoff)}
    stats["xbrl"] = [len(xr), len(xt)]
    with open(os.path.join(om1, "xbrl_restored.json"), "w", encoding="utf-8") as fh:
        json.dump(xt, fh, ensure_ascii=False)
    with open(hold, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
        cols = rows[0].keys() if rows else ["stock_code", "holding_from_period", "holding_known_from"]
    keep = [r for r in rows if (r.get("holding_from_period") or "9999") < t]
    # 절단 holding.csv 는 다른 폴더에 쓰이므로, 상대 경로로 적힌 근거 원문 파일은 원래 holding.csv 기준 절대 경로로 바꾼다.
    #  (C009 이전에는 상대 경로 근거가 절단 저장소에서 MISSING_SOURCE_FILE 로 떨어져 거짓 차이가 났다. 원문 바이트 검증은 그대로 한다.)
    hold_dir = os.path.dirname(os.path.abspath(hold))
    for r in keep:
        src = (r.get("evidence_source_path") or "").strip()
        if src and not os.path.isabs(src):
            r["evidence_source_path"] = os.path.join(hold_dir, src)
    with open(os.path.join(out, "holding.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cols))
        w.writeheader()
        w.writerows(keep)
    stats["holding"] = [len(rows), len(keep)]
    return stats


def truncate_link_ledger(ledger, t, out):
    """DB-024: 연결 근거 원장에서 알려진 날(known_at) < t 인 행만 남긴다. 열·순서는 그대로."""
    with open(ledger, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        cols, rows = rd.fieldnames, list(rd)
    keep = [r for r in rows if (r.get("known_at") or "9999-12-31") < t]
    p = os.path.join(out, "security_link_ledger.csv")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(keep)
    return p, [len(rows), len(keep)]


def truncate_entity_ledger(ledger, t, out):
    """DB-024 후속: 법인 상장 시장 관찰 원장에서 알려진 날(known_at) < t 인 행만 남긴다. 열·순서는 그대로."""
    with open(ledger, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        cols, rows = rd.fieldnames, list(rd)
    keep = [r for r in rows if (r.get("known_at") or "9999-12-31") < t]
    p = os.path.join(out, "entity_listing_ledger.csv")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(keep)
    return p, [len(rows), len(keep)]


def truncate_krx(krx, t, out):
    """DB-024: KRX 상장 구간을 t 시점에 알 수 있던 것으로 자른다. 시작일 <= t 만, t 이후 종료는 비운다. 다른 파일은 그대로 복사."""
    o = os.path.join(out, "krx")
    os.makedirs(o, exist_ok=True)
    for f in sorted(os.listdir(krx)):
        src = os.path.join(krx, f)
        if os.path.isfile(src) and f != "krx_listing_intervals.csv":
            shutil.copy2(src, os.path.join(o, f))
    with open(os.path.join(krx, "krx_listing_intervals.csv"), encoding="utf-8-sig", newline="") as fh:
        rd = csv.DictReader(fh)
        cols, rows = rd.fieldnames, list(rd)
    keep = []
    for r in rows:
        if not r.get("start") or r["start"] > t:
            continue
        if r.get("end") and r["end"] > t:
            r = {**r, "end": ""}
            for c in ("end_kind", "end_reason"):
                if c in r:
                    r[c] = ""
        keep.append(r)
    with open(os.path.join(o, "krx_listing_intervals.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(keep)
    return o, [len(rows), len(keep), sum(1 for r in rows if r.get("end") and r["end"] > t and r.get("start") and r["start"] <= t)]


def build_truncated(code, a, t, work):
    out = os.path.join(work, f"cut_{t}")
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)
    stats = truncate_sources(a.m1, a.hold, t, out)
    krx = ledger = eledger = None
    if getattr(a, "krx", None):
        krx, stats["krx_intervals"] = truncate_krx(a.krx, t, out)
    if getattr(a, "link_ledger", None):
        ledger, stats["link_ledger"] = truncate_link_ledger(a.link_ledger, t, out)
    if getattr(a, "entity_ledger", None):
        eledger, stats["entity_ledger"] = truncate_entity_ledger(a.entity_ledger, t, out)
    store = os.path.join(out, "store.duckdb")
    cmd = [sys.executable, "-W", "ignore", os.path.join(code, "build_store.py"), store, a.l2, os.path.join(out, "m1"), a.g3, a.g4, a.fv,
           os.path.join(out, "holding.csv"), a.guards]
    if eledger:
        cmd += [krx or "-", ledger or "-", eledger]
    elif ledger:
        cmd += [krx or "-", ledger]
    elif krx:
        cmd += [krx]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"절단 저장소 생성 실패 ({t}): {r.stderr[-1500:]}")
    stats["build_seconds"] = round(time.time() - t0)
    return store, stats, out


def _has(con, name):
    return con.execute("SELECT count(*) FROM duckdb_functions() WHERE function_name=? AND function_type='table_macro'", [name]).fetchone()[0] > 0


def dump(store, t, out_dir, tag, *, require_listed=False):
    con = duckdb.connect(store, read_only=True)
    con.execute("SET memory_limit='4GB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    con.execute(f"SET temp_directory='{os.path.join(out_dir, f'tmp_{tag}')}'")
    paths = {}
    for q, cols in QUERIES.items():
        if not _has(con, q):
            if q in ("strict_listed_value_asof", "research_eligible_listed_value_asof", "listed_entities_asof") and not require_listed:
                continue
            con.close()
            raise ValueError(f"required PIT query missing: {q}")
        p = os.path.join(out_dir, f"{tag}_{q}.parquet")
        con.execute(f"COPY (SELECT {cols} FROM {q}('{t}')) TO '{p}' (FORMAT parquet)")
        paths[q] = p
    con.close()
    return paths


def compare(pa, pb, examples=5):
    """두 덤프(조회별 parquet)의 행 다중집합 차이. {조회: {only_a, only_b, rows_a, rows_b, examples}}"""
    con = duckdb.connect()
    con.execute("SET memory_limit='4GB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET temp_directory='/tmp/hef_duck_cmp'")
    res = {}
    for q in sorted(set(pa) | set(pb)):
        if q not in pa or q not in pb:
            res[q] = {"missing_in": "a" if q not in pa else "b"}
            continue
        A, B = f"read_parquet('{pa[q]}')", f"read_parquet('{pb[q]}')"
        oa = con.execute(f"SELECT count(*) FROM (SELECT * FROM {A} EXCEPT ALL SELECT * FROM {B})").fetchone()[0]
        ob = con.execute(f"SELECT count(*) FROM (SELECT * FROM {B} EXCEPT ALL SELECT * FROM {A})").fetchone()[0]
        ex = []
        if oa or ob:
            for side, (X, Y) in (("only_full", (A, B)), ("only_truncated", (B, A))):
                for r in con.execute(f"SELECT * FROM (SELECT * FROM {X} EXCEPT ALL SELECT * FROM {Y}) LIMIT {examples}").fetchall():
                    ex.append([side] + [str(x) for x in r])
        res[q] = {"only_full": oa, "only_truncated": ob, "rows_full": con.execute(f"SELECT count(*) FROM {A}").fetchone()[0],
                  "rows_truncated": con.execute(f"SELECT count(*) FROM {B}").fetchone()[0], "examples": ex}
    con.close()
    return res


def diff_total(res):
    return sum(v.get("only_full", 0) + v.get("only_truncated", 0) + (1 if "missing_in" in v else 0) for v in res.values())


def control(pa):
    """양성 대조: 전체 저장소 덤프에서 strict_value_asof 한 행을 뺀 사본과 비교하면 차이 1 이 나와야 한다."""
    q = "strict_value_asof"
    if q not in pa:
        return "SKIPPED:조회 없음"
    p = pa[q].replace(".parquet", "_ctl.parquet")
    con = duckdb.connect()
    n = con.execute(f"SELECT count(*) FROM read_parquet('{pa[q]}')").fetchone()[0]
    if n:
        con.execute(f"COPY (SELECT * FROM read_parquet('{pa[q]}') LIMIT {n - 1}) TO '{p}' (FORMAT parquet)")
    else:
        # An empty PIT sample is legitimate. Add a typed sentinel to exercise the comparator.
        con.execute(f"CREATE TEMP TABLE control_rows AS SELECT * FROM read_parquet('{pa[q]}')")
        con.execute("INSERT INTO control_rows DEFAULT VALUES")
        con.execute(f"COPY control_rows TO '{p}' (FORMAT parquet)")
    con.close()
    return diff_total(compare({q: pa[q]}, {q: p}))


def run(code, full, work, asofs, a, keep=False):
    os.makedirs(work, exist_ok=True)
    out = {"code_dir": os.path.abspath(code), "full_store": os.path.abspath(full), "asof": {}}
    for t in asofs:
        store, stats, cut = build_truncated(code, a, t, work)
        pa = dump(full, t, cut, "full", require_listed=bool(a.krx))
        pb = dump(store, t, cut, "trunc", require_listed=bool(a.krx))
        res = compare(pa, pb)
        out["asof"][t] = {"source_truncation": stats, "queries": res, "diff_rows": diff_total(res), "positive_control_diff": control(pa)}
        if not keep:
            shutil.rmtree(cut)
    out["total_diff_rows"] = sum(v["diff_rows"] for v in out["asof"].values())
    out["controls_undetected"] = [t for t, v in out["asof"].items() if v["positive_control_diff"] != 1]
    return out


def parser():
    p = argparse.ArgumentParser()
    for k in ("code", "full", "work", "out", "l2", "m1", "g3", "g4", "fv", "hold", "guards"):
        p.add_argument("--" + k, required=True)
    p.add_argument("--krx")
    p.add_argument("--link-ledger", dest="link_ledger")
    p.add_argument("--entity-ledger", dest="entity_ledger")
    p.add_argument("--keep", action="store_true")
    p.add_argument("asof", nargs="+")
    return p


def main():
    a = parser().parse_args()
    res = run(a.code, a.full, a.work, a.asof, a, a.keep)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, ensure_ascii=False)
    print(json.dumps({t: {"diff_rows": v["diff_rows"], "control": v["positive_control_diff"],
                          "rows": {q: r.get("rows_full") for q, r in v["queries"].items()}} for t, v in res["asof"].items()}, ensure_ascii=False))
    return 0 if res["total_diff_rows"] == 0 and not res["controls_undetected"] else 3


if __name__ == "__main__":
    sys.exit(main())
