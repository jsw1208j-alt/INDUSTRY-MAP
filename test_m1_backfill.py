"""M1 과거 재무 수집: 호출 제한기·손익 추출기·원본 재처리 (연구소 2026-12-02 검토 P0)"""
import gzip, json, sys, threading, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tools" / "m1"))
import build_cards as bc
import cf_backfill as cb
import extract as X


def row(aid, nm, q, cum=None, sj="IS", cur="KRW", rc="20240514000001"):
    return {"sj_div": sj, "account_id": aid, "account_nm": nm, "thstrm_amount": str(q),
            "thstrm_add_amount": "" if cum is None else str(cum), "currency": cur, "rcept_no": rc}


def test_cost_of_sales_listed_first_is_not_revenue():
    # v1 결함: '매출'로 시작하는 '매출원가'를 매출로 집었다
    rows = [row("ifrs-full_CostOfSales", "매출원가", 70), row("ifrs-full_Revenue", "매출액", 100),
            row("dart_OperatingIncomeLoss", "영업이익", 10)]
    o = X.income(rows, "11011")
    assert o["rev"]["q"] == 100 and o["op"]["q"] == 10 and o["status"] == "ok"


def test_old_taxonomy_and_numbered_names():
    rows = [row("ifrs_Revenue", "수익", 500), row("-표준계정코드 미사용-", "Ⅱ.매출원가", 300),
            row("dart_OperatingIncomeLoss", "영업이익(손실)", -5)]
    assert X.income(rows)["rev"]["q"] == 500
    rows = [row("-표준계정코드 미사용-", "Ⅰ.매출", 900), row("-표준계정코드 미사용-", "영업이익", 30)]
    o = X.income(rows)
    assert o["rev"]["q"] == 900 and "NAME_ONLY" in o["flags"]
    rows = [row("-표준계정코드 미사용-", "영업수익(매출과지분법손익)", 700), row("ifrs_CostOfSales", "매출원가", 300),
            row("dart_OperatingIncomeLoss", "영업이익", 80)]
    o = X.income(rows)
    assert o["rev"]["q"] == 700 and "NAME_PATTERN" in o["flags"]


def test_no_prefix_guessing():
    rows = [row("-표준계정코드 미사용-", "매출원가", 70), row("-표준계정코드 미사용-", "매출총이익", 30),
            row("dart_OperatingIncomeLoss", "영업이익", 10)]
    o = X.income(rows)
    assert o["rev"] is None and "NO_REV" in o["flags"]


def test_anomalies_are_quarantined_not_changed():
    o = X.income([row("ifrs-full_Revenue", "매출액", 0), row("dart_OperatingIncomeLoss", "영업이익", -9)])
    assert o["status"] == "quarantine" and "REV_NONPOS" in o["flags"] and o["rev"]["q"] == 0
    o = X.income([row("ifrs-full_Revenue", "매출액", 100), row("dart_OperatingIncomeLoss", "영업이익", 150)])
    assert o["status"] == "quarantine" and "OP_GT_REV" in o["flags"] and o["op"]["q"] == 150
    o = X.income([row("ifrs-full_Revenue", "매출액", 100, cum=60), row("dart_OperatingIncomeLoss", "영업이익", 5, 9)], "11014")
    assert "CUM_LT_Q" in o["flags"]
    o = X.income([row("ifrs-full_Revenue", "매출액", 100, cur="USD"), row("dart_OperatingIncomeLoss", "영업이익", 5, cur="USD")])
    assert o["cur"] == "USD" and "CUR_NOT_KRW" in o["flags"] and o["status"] == "ok"


def test_budget_is_atomic_across_threads():
    b = cb.Budget(cap=50, per_min=10 ** 9)
    hits = []
    def go(_):
        n = 0
        while True:
            try:
                b.wait(); n += 1
            except cb.Budget.Exceeded:
                return n
    with ThreadPoolExecutor(8) as ex:
        tot = sum(ex.map(go, range(8)))
    assert tot == 50 and b.calls == 50


def test_budget_exceeded_escapes_dart_retry_loop():
    # Dart.raw 는 Exception 을 잡아 재시도한다 — 상한 초과는 거기에 먹히면 안 된다
    calls = []
    d = bc.Dart("k", opener=lambda url: calls.append(url) or b'{"status":"000","list":[]}')
    d.pace = cb.Budget(cap=1, per_min=10 ** 9)
    d.get("x.json")
    try:
        d.get("x.json")
        assert False, "상한 초과가 올라와야 한다"
    except cb.Budget.Exceeded:
        pass
    assert len(calls) == 1


def test_read_raw_tolerates_truncated_tail(tmp_path):
    p = tmp_path / "a.jsonl.gz"
    good = gzip.compress(b'{"key":"2020_11011","rows":[]}\n')
    whole = gzip.compress(b'{"key":"2020_11012","rows":[]}\n' * 40)
    bad = whole[:len(whole) // 2]                     # 실행 취소로 중간에서 끊긴 조각
    p.write_bytes(good + bad)
    lines, trunc = cb.read_raw(p)
    assert trunc and [j["key"] for j in lines] == ["2020_11011"]


def test_rebuild_reprocesses_existing_and_recovers_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "RAW", tmp_path)
    rows = [row("ifrs-full_CostOfSales", "매출원가", 70, rc="R1"), row("ifrs-full_Revenue", "매출액", 100, rc="R1"),
            row("dart_OperatingIncomeLoss", "영업이익", 10, rc="R1")]
    rows2 = [dict(x, rcept_no="R2") for x in rows]
    raw = [{"key": "2020_11011", "fs": "CFS", "rows": rows},
           {"key": "2021_11011", "fs": "CFS", "resp": {"status": "000", "list": rows2}}]
    (tmp_path / "co.jsonl.gz").write_bytes(gzip.compress("".join(json.dumps(j, ensure_ascii=False) + "\n" for j in raw).encode()))
    book = {"2020_11011": {"rcept_no": "R1", "fs": "CFS", "is": {"rev": [70, None]}, "sha256": "h", "fetched": "2026-12-01"}}
    st = cb.rebuild(lambda c, create=False: book, ["co"])
    assert st["rebuilt"] == 1 and st["recovered"] == 1
    assert book["2020_11011"]["inc"]["rev"]["q"] == 100 and book["2020_11011"]["xv"] == X.VERSION
    assert book["2020_11011"]["sha256"] == "h" and "is" not in book["2020_11011"]
    assert book["2021_11011"]["inc"]["rev"]["q"] == 100 and book["2021_11011"]["recovered"]


def test_non_december_fiscal_year_not_filtered_by_fixed_due_dates():
    import datetime as dt
    today = dt.date(2026, 5, 1)
    assert not cb.due_ok_co(2026, "11013", today, True)       # 12월 결산: 5/31 전 1분기는 아직
    assert cb.due_ok_co(2026, "11013", today, False)          # 비12월: 부르고 빈 응답이면 그대로 기록


def test_truncated_raw_is_repaired_so_later_appends_stay_readable(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "RAW", tmp_path)
    rows = [row("ifrs-full_Revenue", "매출액", 100, rc="R1"), row("dart_OperatingIncomeLoss", "영업이익", 10, rc="R1")]
    good = gzip.compress((json.dumps({"key": "2020_11011", "fs": "CFS", "rows": rows}, ensure_ascii=False) + "\n").encode())
    cut = gzip.compress(b'{"key":"2020_11012"' * 50)
    (tmp_path / "co.jsonl.gz").write_bytes(good + cut[:len(cut) // 2])
    cb.rebuild(lambda c, create=False: {}, ["co"])
    with open(tmp_path / "co.jsonl.gz", "ab") as fh:            # 다음 실행이 덧붙이는 조각
        fh.write(gzip.compress(b'{"key":"2021_11011","rows":[]}\n'))
    lines, trunc = cb.read_raw(tmp_path / "co.jsonl.gz")
    assert not trunc and [j["key"] for j in lines] == ["2020_11011", "2021_11011"]


def test_xbrl_label_based_revenue_and_standard_priority():
    import io, zipfile
    import xbrl_probe as P
    inst = '''<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:ifrs="i" xmlns:dart="d" xmlns:entity001="e" xmlns:xbrldi="z">
<xbrli:context id="q"><xbrli:entity><xbrli:identifier>1</xbrli:identifier><xbrli:segment><xbrldi:explicitMember dimension="ifrs:ConsolidatedAndSeparateFinancialStatementsAxis">ifrs:SeparateMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2014-07-01</xbrli:startDate><xbrli:endDate>2014-09-30</xbrli:endDate></xbrli:period></xbrli:context>
<entity001:udf_IS_1_Abstract contextRef="q" unitRef="KRW" decimals="0">409</entity001:udf_IS_1_Abstract>
<entity001:udf_IS_2_Abstract contextRef="q" unitRef="KRW" decimals="0">300</entity001:udf_IS_2_Abstract>
<dart:OperatingIncomeLoss contextRef="q" unitRef="KRW" decimals="0">20</dart:OperatingIncomeLoss>
</xbrli:xbrl>'''
    lab = '''<x><link:label xlink:label="Label_label_entity001_udf_IS_1_Abstract_ko" xml:lang="ko">매출액</link:label>
<link:label xlink:label="Label_label_entity001_udf_IS_2_Abstract_ko" xml:lang="ko">매출원가</link:label></x>'''
    b = io.BytesIO(); z = zipfile.ZipFile(b, "w")
    z.writestr("e_2014-09-30.xbrl", inst); z.writestr("labels\\\\lab_e-ko_2014.xml", lab); z.close()
    p = P.parse_xbrl(b.getvalue(), 2014, "09")
    assert p["facts"]["OFS"] == {"rev_q": 409, "op_q": 20} and p["label_based"] == ["OFS:rev_q"]


def test_xbrl_flags_unit_conflict_and_precision():
    import io, zipfile
    import xbrl_probe as P
    inst = '''<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:ifrs-full="i" xmlns:dart="d" xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
<xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
<xbrli:context id="q"><xbrli:entity><xbrli:identifier>1</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-03-31</xbrli:endDate></xbrli:period></xbrli:context>
<ifrs-full:Revenue contextRef="q" unitRef="USD" decimals="0">12345678901234567890</ifrs-full:Revenue>
<ifrs-full:Revenue contextRef="q" unitRef="USD" decimals="0">5</ifrs-full:Revenue>
</xbrli:xbrl>'''
    b = io.BytesIO(); z = zipfile.ZipFile(b, "w"); z.writestr("a.xbrl", inst); z.close()
    p = P.parse_xbrl(b.getvalue(), 2024, "03")
    v = next(iter(p["facts"].values()))["rev_q"]
    assert v == 12345678901234567890                     # float 반올림 손실 없음
    assert "UNIT_USD" in p["flags"] and any(f.startswith("CONFLICT") for f in p["flags"])


def test_truncated_json_response_is_an_error_not_a_crash(tmp_path, monkeypatch):
    import datetime as dt, os
    monkeypatch.chdir(tmp_path)
    (tmp_path / "research/m1/out").mkdir(parents=True)
    (tmp_path / "research/m1/out/company_info.json").write_text(json.dumps({"co": {"corp_code": "1", "acc_mt": "12"}}))
    monkeypatch.setattr(cb, "OUT", tmp_path / "research/m1/out/fshist"); monkeypatch.setattr(cb, "RAW", tmp_path / "raw")
    monkeypatch.setattr(bc, "read_map", lambda: {}); monkeypatch.setattr(bc, "companies", lambda m: ["co"])
    monkeypatch.setattr(bc, "load_json", lambda p: {})
    monkeypatch.setattr(cb, "first_years", lambda: {})
    monkeypatch.setenv("DART_API_KEY", "k")
    monkeypatch.setattr(bc.Dart, "raw", lambda self, ep, **kw: (self.pace.wait(), b'{"status":"000","list":[{"rcept')[1])
    cb.main({"today": "2016-06-01", "from_year": 2016, "max_calls": 5, "workers": 2, "per_min": 10 ** 6, "minutes": 1})
    prog = json.loads((tmp_path / "research/m1/out/fshist_progress.json").read_text())
    assert prog["stats"]["err"] >= 1 and any(k.startswith("bad_json") for k in prog["errors"])


def test_xbrl_restore_compare():
    import xbrl_restore as X
    book = {"2017_11014": {"rcept_no": "B", "fs": "CFS", "inc": {"status": "ok", "rev": {"q": 100, "cum": 300}, "op": {"q": 10, "cum": 30}}}}
    assert X.compare(book, "201709", {"CFS": {"rev_q": 100, "rev_cum": 300, "op_q": 10, "op_cum": 30}})["verdict"] == "SAME"
    assert X.compare(book, "201709", {"CFS": {"rev_q": 100, "rev_cum": 300, "op_q": 12, "op_cum": 30}})["verdict"] == "DIFF"
    assert X.compare(book, "201709", {"OFS": {"rev_q": 100}})["verdict"] == "NO_SAME_SCOPE"     # 범위가 다르면 비교하지 않는다
    assert X.compare(book, "201709", {"CFS": {"other": 1}})["verdict"] == "NO_COMPARABLE_FIELD"
