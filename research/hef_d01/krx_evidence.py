"""KRX 상장·폐지 자료 → 종목별 상장 구간(listing intervals)과 식별 후보 근거 (HEF-D01 G5-AUDIT A08).
입력: KIND 에서 받은 신규상장기업현황·상장법인목록·상장폐지현황 (EUC-KR HTML 표 .xls). 원본은 저장소에 두지 않고 파일 해시만 남긴다.
주의: 이전상장(시장 이동)은 상장 중단이 아니다. 상장법인목록의 '상장일'은 이전상장 종목에서 이전일이다 (80/80 확인).
거래정지는 이 자료에 없다. 이 자료는 법인 동일성의 독립 입증이 아니라 '상장 지속성' 증거다."""
import hashlib
import io
import sys

import pandas as pd

WINDOW_START = "2015-01-01"   # 자료 시작 (신규상장 2015-01-15, 폐지 2015-01-07). 이전의 상장 시작일은 알 수 없다.


def norm_code(s) -> str:
    s = str(s).strip()
    return s.zfill(6) if s.isdigit() else s   # 엑셀이 앞자리 0 을 떼어낸 숫자 코드 복원


def delist_kind(reason) -> str:
    t = str(reason or "")
    if "이전상장" in t or t.startswith("유가증권시장 상장") or t.startswith("코스닥시장 상장"):
        return "MARKET_TRANSFER"
    if "피흡수합병" in t:
        return "MERGED_AWAY"
    if "완전자회사" in t:
        return "BECAME_WHOLLY_OWNED"
    if any(k in t for k in ("감사의견", "계속성", "관리종목", "미해소", "미제출", "자본잠식", "부도")):
        return "FORCED_OR_DISTRESS"
    if "신청에 의한" in t:
        return "VOLUNTARY"
    if any(k in t for k in ("해산", "존속기간", "청산")):
        return "DISSOLVED"
    return "OTHER"


def read_kind_html(path: str) -> pd.DataFrame:
    raw = open(path, "rb").read().decode("euc-kr", errors="replace")
    t = max(pd.read_html(io.StringIO(raw), header=0), key=len)
    return t.astype(object).where(t.notna(), None)


def sha16(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]


def build_intervals(nl: pd.DataFrame, li: pd.DataFrame, de: pd.DataFrame) -> pd.DataFrame:
    """종목별 상장 구간. 열: stock_code, start, end(None=현재 상장 중), start_known(False=자료 시작 이전), end_kind, end_reason."""
    ev = {}
    def add(code, date, typ, extra=None):
        ev.setdefault(code, []).append((date, typ, extra))
    for r in nl.itertuples():
        add(r.stock_code, r.상장일, "START" if r.상장유형 in ("신규상장", "재상장") else "TRANSFER")
    for r in de.itertuples():
        add(r.stock_code, r.폐지일자, "TRANSFER" if r.delist_kind == "MARKET_TRANSFER" else "END", (r.delist_kind, r.폐지사유))
    transfer_dates = {(c, d) for c, evs in ev.items() for d, t, _ in evs if t == "TRANSFER"}
    start_dates = {(c, d) for c, evs in ev.items() for d, t, _ in evs if t == "START"}
    for r in li.itertuples():
        key = (r.stock_code, r.상장일)
        if key not in transfer_dates and key not in start_dates:
            add(r.stock_code, r.상장일, "START")
        ev.setdefault(r.stock_code, [])
    rows = []
    listed_now = set(li.stock_code)
    for code, evs in ev.items():
        # 같은 날 종료+시작(스팩소멸합병 등)은 종료를 먼저 처리한다
        evs = sorted(evs, key=lambda e: (e[0], {"END": 0, "START": 1, "TRANSFER": 2}[e[1]]))
        open_start, known = None, True
        first_core = next((e for e in evs if e[1] in ("START", "END")), None)
        if first_core is None or first_core[1] == "END":
            open_start, known = WINDOW_START, False    # 자료 시작 전부터 상장 중이었다고 본다
        for d, typ, extra in evs:
            if typ == "START" and open_start is None:
                open_start, known = d, True
            elif typ == "END" and open_start is not None:
                rows.append((code, open_start, d, known, extra[0], extra[1])); open_start = None
        if open_start is not None and code in listed_now:
            rows.append((code, open_start, None, known, None, None))
    return pd.DataFrame(rows, columns=["stock_code", "start", "end", "start_known", "end_kind", "end_reason"])


def listed_at(iv: pd.DataFrame, t: str) -> set:
    m = (iv.start <= t) & (iv.end.isna() | (iv.end > t))
    return set(iv.loc[m, "stock_code"])


SPAC_PAT = r"스팩|기업인수목적"
TOL_DAYS = 120   # 첫 사업보고서가 상장 직전 결산기를 담을 수 있어 둔 여유


def latest_names(nl, li, de) -> dict:
    out = {}
    for r in nl.sort_values("상장일").itertuples():
        out[r.stock_code] = r.회사명
    for r in de.sort_values("폐지일자").itertuples():
        out[r.stock_code] = r.회사명
    for r in li.itertuples():
        out[r.stock_code] = r.회사명
    return out


def classify(sp: pd.DataFrame, iv: pd.DataFrame, names: dict, dart_names: dict) -> pd.DataFrame:
    """sp: stock_code, first_pe, last_pe (L1 관측 범위, 문자열 YYYY-MM-DD). 반환: 종목별 근거 분류."""
    g = {c: x.sort_values("start") for c, x in iv.groupby("stock_code")}
    rows = []
    for r in sp.itertuples():
        x = g.get(r.stock_code)
        if x is None:
            rows.append((r.stock_code, "NOT_LISTED_IN_KRX_WINDOW", 0, None, None, False, False, False)); continue
        listed_now = x.end.isna().any()
        n = len(x)
        first_start = x.start.iloc[0]; start_known = bool(x.start_known.iloc[0])
        last_end = None if listed_now else x.end.dropna().max()
        post = bool(last_end and r.last_pe > last_end)
        d120 = (pd.to_datetime(first_start) - pd.Timedelta(days=TOL_DAYS)).strftime("%Y-%m-%d")
        pre = bool(start_known and r.first_pe < d120)
        if n > 1:
            # 같은 날 종료+시작(스팩소멸합병 등)은 상장이 이어진 것이고, 사이에 공백이 있으면 폐지 후 재상장이다
            contiguous = bool((x.start.iloc[1:].values == x.end.iloc[:-1].values).all())
            cls = "RELISTED_CONTIGUOUS" if contiguous else "RELISTED_WITH_GAP"
        elif not listed_now:
            cls = "DELISTED_TERMINAL"
        elif (not start_known) or first_start <= r.first_pe or not pre:
            cls = "LISTED_CONTINUOUS"
        else:
            cls = "LISTED_AFTER_FIRST_OBS"
        dn, kn = dart_names.get(r.stock_code), names.get(r.stock_code)
        mism = bool(listed_now and dn and kn and dn.replace(" ", "") != kn.replace(" ", ""))
        rows.append((r.stock_code, cls, n, first_start, last_end, post, pre, mism))
    return pd.DataFrame(rows, columns=["stock_code", "krx_evidence_class", "n_intervals", "krx_first_start", "krx_last_end",
                                       "obs_after_delist", "obs_before_listing", "name_mismatch_dart"])


def coverage_by_quarter(iv: pd.DataFrame, periods: pd.DataFrame, names: dict, start="2015-12-31", end="2026-09-30") -> pd.DataFrame:
    """분기말 t 에 KRX 상장 중이던 종목 중 L1 이 (t-92일, t] 안에 결산기를 가진 비율. 이후 폐지된 종목을 따로 센다 (생존편향)."""
    pe = periods.copy(); pe["period_end"] = pd.to_datetime(pe["period_end"])
    spac = {c for c, n in names.items() if pd.Series([n]).str.contains(SPAC_PAT).iloc[0]}
    rows = []
    for t in pd.date_range(start, end, freq="QE"):
        ts = t.strftime("%Y-%m-%d")
        m = (iv.start <= ts) & (iv.end.isna() | (iv.end > ts))
        cur = iv[m]
        later_end = cur.set_index("stock_code")["end"]
        obs = set(pe.loc[(pe.period_end > t - pd.Timedelta(days=92)) & (pe.period_end <= t), "stock_code"])
        for grp, codes in (("all", set(cur.stock_code)), ("ex_spac", set(cur.stock_code) - spac)):
            dl = {c for c in codes if pd.notna(later_end.get(c))}
            sv = codes - dl
            rows.append((ts, grp, len(codes), len(codes & obs), len(dl), len(dl & obs), len(sv), len(sv & obs)))
    return pd.DataFrame(rows, columns=["quarter_end", "group", "krx_listed", "listed_with_L1", "later_delisted", "later_delisted_with_L1",
                                       "survivors", "survivors_with_L1"])


def missing_delisted(iv: pd.DataFrame, names: dict, l1_codes: set, de: pd.DataFrame, since="2015-12-31") -> pd.DataFrame:
    """일괄본 시작(2015-12) 이후 폐지됐는데 L1 에 전혀 없는 종목 = 생존편향 보완 수집 후보 (실제 수집은 승인 후)."""
    e = iv[iv.end.notna() & (iv.end > since) & (iv.end_kind != "MARKET_TRANSFER") & ~iv.stock_code.isin(l1_codes)].copy()
    # 같은 날 새 상장이 이어진 경우(합병 후 존속)는 제외: 아직 상장 중이면 폐지가 아니다
    still = set(iv.loc[iv.end.isna(), "stock_code"])
    e = e[~e.stock_code.isin(still)]
    e["name"] = e.stock_code.map(names)
    e["is_spac"] = e["name"].fillna("").str.contains(SPAC_PAT)
    return e[["stock_code", "name", "is_spac", "start", "start_known", "end", "end_kind", "end_reason"]].sort_values("end")


def review_candidates(cand: pd.DataFrame, cl: pd.DataFrame) -> pd.DataFrame:
    """식별 후보(identity_needs_krx.csv)에 KRX 근거와 제안 등급을 붙인다. 기존 등급은 바꾸지 않는다."""
    c = cand.merge(cl, on="stock_code", how="left")
    def prop(r):
        k = r.krx_evidence_class
        if k == "LISTED_CONTINUOUS" and not r.name_mismatch_dart:
            return "KRX_CONTINUITY_SUPPORTED", "현재 상장·KRX 종목명=DART 현재명·관측 시작 이후 폐지/재상장 없음"
        if k == "DELISTED_TERMINAL":
            if r.obs_after_delist:
                return "KRX_DELISTED_WITH_POST_OBS", "상장폐지 확인. 폐지 후에도 L1 결산기 있음(비상장 공시) → 상장 유니버스에서 제외"
            return "KRX_DELISTED_CONSISTENT", "상장폐지 확인. L1 관측이 폐지일 이전에 끝남"
        if k in ("RELISTED_CONTIGUOUS", "RELISTED_WITH_GAP"):
            return "REVIEW_RELISTED", "폐지·재상장 이력(스팩합병 포함). 법인 동일성은 공시로 확인 필요"
        if k == "LISTED_AFTER_FIRST_OBS":
            return "REVIEW_PRE_LISTING_OBS", "상장일보다 앞선 L1 관측 있음(비상장 공시 시기)"
        if k == "NOT_LISTED_IN_KRX_WINDOW":
            return "UNRESOLVED_NOT_LISTED", "KRX 자료 기간(2015-01~) 상장 이력 없음. 비상장 공시법인이거나 2015 이전 폐지"
        return "UNRESOLVED", "근거 없음"
    pr = c.apply(prop, axis=1, result_type="expand"); c["krx_proposed_grade"], c["krx_rationale"] = pr[0], pr[1]
    return c


def l1_inputs(l1: str, tmp: str):
    """L1 values 에서 종목별 관측 범위와 (종목, 결산기) 목록만 뽑는다 (열 선택으로 메모리 절약)."""
    import duckdb
    c = duckdb.connect(config={"memory_limit": "3GB", "threads": 2, "preserve_insertion_order": False})
    src = f"{l1}/values/*.parquet"
    ok = "stock_code similar to '[0-9A-Z]{6}'"
    c.execute(f"""copy (select stock_code, min(cast(period_end as date)) first_pe, max(cast(period_end as date)) last_pe
                   from read_parquet('{src}') where {ok} group by 1) to '{tmp}/l1_span.parquet' (format parquet)""")
    c.execute(f"""copy (select distinct stock_code, cast(period_end as date) period_end
                   from read_parquet('{src}') where {ok}) to '{tmp}/l1_periods.parquet' (format parquet)""")
    c.close()
    return f"{tmp}/l1_span.parquet", f"{tmp}/l1_periods.parquet"


def main(d: str, l1: str, ident_dir: str, out: str):
    import json
    import os
    import tempfile
    tmp = tempfile.mkdtemp()
    span_pq, periods_pq = l1_inputs(l1, tmp)
    dart_names_csv = os.path.join(ident_dir, "identity_grades.csv")
    nl = read_kind_html(f"{d}/new_listing.xls"); li = read_kind_html(f"{d}/listed.xls"); de = read_kind_html(f"{d}/delisted.xls")
    for x in (nl, li, de):
        x["stock_code"] = x["종목코드"].map(norm_code)
    de["delist_kind"] = de["폐지사유"].map(delist_kind)
    iv = build_intervals(nl, li, de)
    names = latest_names(nl, li, de)
    sp = pd.read_parquet(span_pq); sp["first_pe"] = sp["first_pe"].astype(str); sp["last_pe"] = sp["last_pe"].astype(str)
    dn = pd.read_csv(dart_names_csv, dtype=str).set_index("stock_code")["dart_name"].to_dict()
    cl = classify(sp, iv, names, dn)
    os.makedirs(out, exist_ok=True)
    iv2 = iv.copy(); iv2["name"] = iv2.stock_code.map(names)
    iv2.to_csv(f"{out}/krx_listing_intervals.csv", index=False, encoding="utf-8")
    cl.sort_values("stock_code").to_csv(f"{out}/krx_identity_classes.csv", index=False, encoding="utf-8")
    md = missing_delisted(iv, names, set(sp.stock_code), de)
    md.to_csv(f"{out}/krx_missing_delisted.csv", index=False, encoding="utf-8")
    cand = pd.read_csv(os.path.join(os.path.dirname(dart_names_csv), "identity_needs_krx.csv"), dtype=str)
    rv = review_candidates(cand, cl)
    rv.to_csv(f"{out}/krx_identity_review.csv", index=False, encoding="utf-8")
    cov = coverage_by_quarter(iv, pd.read_parquet(periods_pq), names)
    cov.to_csv(f"{out}/krx_survivorship_by_quarter.csv", index=False, encoding="utf-8")
    now_listed = listed_at(iv, "2026-12-06")
    summ = {"sources": {n: sha16(f"{d}/{n}.xls") for n in ("new_listing", "listed", "delisted")},
            "rows": {"new_listing": len(nl), "listed": len(li), "delisted": len(de)},
            "window": {"new_listing": [nl.상장일.min(), nl.상장일.max()], "delisted": [de.폐지일자.min(), de.폐지일자.max()]},
            "intervals": len(iv), "intervals_start_unknown": int((~iv.start_known).sum()),
            "validation_today_listed_equals_krx_list": [len(now_listed), len(set(li.stock_code)), now_listed == set(li.stock_code)],
            "delist_kinds": de.delist_kind.value_counts().to_dict(),
            "l1_classes": cl.krx_evidence_class.value_counts().to_dict(),
            "missing_delisted": {"total": len(md), "ex_spac": int((~md.is_spac).sum()), "by_kind_ex_spac": md[~md.is_spac].end_kind.value_counts().to_dict()},
            "candidates": {"n": len(rv), "proposed": rv.krx_proposed_grade.value_counts().to_dict(),
                           "prior_x_proposed": {f"{a}|{b}": int(n) for (a, b), n in rv.groupby(["grade", "krx_proposed_grade"]).size().items()}},
            "l1_obs_after_delist": int(cl.obs_after_delist.sum()), "l1_obs_before_listing": int(cl.obs_before_listing.sum()),
            "l1_name_mismatch_dart": int(cl.name_mismatch_dart.sum()),
            "note": "거래정지·상장 전 비상장 공시 이력은 이 자료에 없다. 법인 동일성의 독립 입증이 아니라 상장 지속성 증거."}
    json.dump(summ, open(f"{out}/krx_summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summ, ensure_ascii=False))


if __name__ == "__main__":
    # 사용: python krx_evidence.py KRX_IN_DIR L1_DIR IDENTITY_DIR OUT_DIR   (IDENTITY_DIR: identity_grades.csv, identity_needs_krx.csv)
    main(*sys.argv[1:5])
