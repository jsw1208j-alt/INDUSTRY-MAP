"""Gate 5-B 수집기 오프라인 시험 (네트워크·키 없음, 가짜 응답)."""
import csv, json, os, sys, tempfile
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import collect as C
import persist as P

KEY = "TESTKEY_abcdef123456"


def fake_server(pages=None, fail_first=0, codes=None):
    state = {"n": 0, "urls": []}
    pages = pages or {}

    def opener(url):
        state["n"] += 1
        state["urls"].append(url)
        if state["n"] <= fail_first:
            raise ConnectionError("conn reset for " + url)
        q = dict(x.split("=", 1) for x in url.split("?", 1)[1].split("&"))
        corp, page = q["corp_code"], int(q["page_no"])
        code = (codes or {}).get(corp, "000")
        if code != "000":
            return json.dumps({"status": code, "message": "m" + code}).encode()
        tp = pages.get(corp, 1)
        return json.dumps({"status": "000", "message": "정상", "page_no": page, "total_page": tp, "total_count": tp * 2,
                           "list": [{"rcept_no": "%s%02d" % (corp, page)}]}, ensure_ascii=False).encode()
    return opener, state


def uni(tmp, corps):
    p = os.path.join(tmp, "u.csv")
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["corp_code", "universe_class", "priority"])
        w.writeheader()
        for c in corps:
            w.writerow({"corp_code": c, "universe_class": "X", "priority": 1})
    return p


def run(tmp, opener, corps, max_calls=100, **kw):
    led = C.Ledger(os.path.join(tmp, "L"), "t")
    cl = C.Client(KEY, max_calls, sleep=0, opener=opener, retries=kw.get("retries", 3))
    C.time.sleep = lambda s: None
    try:
        for c in corps:
            C.do_list(cl, led, os.path.join(tmp, "raw"), c, "20261213")
    except C.Stop as e:
        return led, cl, str(e)
    return led, cl, ""


def test_pages_raw_and_hash(tmp_path):
    op, st = fake_server(pages={"00000001": 3})
    led, cl, _ = run(str(tmp_path), op, ["00000001", "00000002"])
    ok = [r for r in led.rows if r["status"] == "OK"]
    assert len(ok) == 4 and cl.calls == 4
    for r in ok:
        b = open(os.path.join(str(tmp_path), "raw", r["raw_path"]), "rb").read()
        assert C.sha(b) == r["sha256"]


def test_resume_and_no_duplicate(tmp_path):
    op, st = fake_server(pages={"00000001": 3})
    corps = ["00000001", "00000002", "00000003"]
    led, cl, stop = run(str(tmp_path), op, corps, max_calls=2)  # 중간에 끊김
    assert stop.startswith("BUDGET") and cl.calls == 2
    led2, cl2, stop2 = run(str(tmp_path), op, corps, max_calls=100)
    assert stop2 == "" and cl2.calls == 3  # 남은 p3, 00000002, 00000003 만
    keys = [(r["task_type"], r["task_key"], r["page"]) for r in C.Ledger(os.path.join(str(tmp_path), "L"), "x").rows if r["status"] == "OK"]
    assert len(keys) == len(set(keys)) == 5
    led3, cl3, _ = run(str(tmp_path), op, corps)
    assert cl3.calls == 0
    with pytest.raises(AssertionError):
        led3.add({"task_type": "list", "task_key": "00000001", "page": 1, "status": "OK"})


def test_transient_retry_and_key_scrub(tmp_path):
    op, st = fake_server(fail_first=2)
    led, cl, _ = run(str(tmp_path), op, ["00000001"])
    assert cl.calls == 3 and led.rows[-1]["status"] == "OK"
    op, st = fake_server(fail_first=99)
    led, cl, _ = run(str(tmp_path / "b"), op, ["00000009"])
    assert led.rows[-1]["status"] == "TRANSIENT"
    blob = open(os.path.join(str(tmp_path / "b"), "L", "G5B_FAILURE_LEDGER.csv"), encoding="utf-8").read() + \
        open(os.path.join(str(tmp_path / "b"), "L", "G5B_COLLECTION_LEDGER.csv"), encoding="utf-8").read()
    assert KEY not in blob and "***" in blob


def test_no_data_and_rate_limit(tmp_path):
    op, st = fake_server(codes={"00000002": "013", "00000003": "020"})
    led, cl, stop = run(str(tmp_path), op, ["00000001", "00000002", "00000003", "00000004"])
    s = {r["task_key"]: r["status"] for r in led.rows}
    assert s == {"00000001": "OK", "00000002": "NO_DATA", "00000003": "RATE_LIMIT"}
    assert stop.startswith("RATE_LIMIT") and cl.calls == 3
    op, st = fake_server(codes={"00000001": "010"})
    led, cl, stop = run(str(tmp_path / "a"), op, ["00000001", "00000002"])
    assert stop.startswith("AUTH") and cl.calls == 1


def test_no_overwrite(tmp_path):
    r1 = C.write_raw(str(tmp_path), "list/x/p001.json", b"A")
    r2 = C.write_raw(str(tmp_path), "list/x/p001.json", b"A")
    r3 = C.write_raw(str(tmp_path), "list/x/p001.json", b"B")
    assert r1 == r2 and r3[0] != r1[0]
    assert open(os.path.join(str(tmp_path), r1[0]), "rb").read() == b"A"


def test_persist_restore_dry_run(tmp_path):
    op, st = fake_server(pages={"00000001": 2})
    run(str(tmp_path), op, ["00000001", "00000002"])
    L = os.path.join(str(tmp_path), "L")
    assert P.main(["--raw", os.path.join(str(tmp_path), "raw"), "--ledger-dir", L, "--label", "t", "--dry-run"]) == 0
    sm = P.rd(os.path.join(L, "G5B_SOURCE_MANIFEST.csv"))
    assert len(sm) == 3 and all(r["restore_verified"] == "True" for r in sm)
    assert P.main(["--raw", os.path.join(str(tmp_path), "raw"), "--ledger-dir", L, "--label", "t2", "--dry-run"]) == 0
    assert len(P.rd(os.path.join(L, "G5B_SOURCE_MANIFEST.csv"))) == 3  # 다시 묶지 않음
    # 원문 손상 검출
    p = os.path.join(str(tmp_path), "raw", sm[0]["raw_path"])
    op2, _ = fake_server()
    run(str(tmp_path), op2, ["00000003"])
    open(os.path.join(str(tmp_path), "raw", "list/00000003/p001.json"), "wb").write(b"tampered")
    assert P.main(["--raw", os.path.join(str(tmp_path), "raw"), "--ledger-dir", L, "--label", "t3", "--dry-run"]) == 1
    cp = json.load(open(os.path.join(L, "G5B_CHECKPOINT.json"), encoding="utf-8"))
    assert cp["raw_files_persisted_verified"] == 3


def test_file_missing_is_terminal_and_failures_capped(tmp_path):
    """014(파일 없음)는 한 번 기록하고 끝. 그 밖의 반복 실패는 한 실행에서 3번까지만 부른다."""
    def opener(url):
        if "rcept_no=R014" in url:
            return b'{"status":"014","message":"file missing"}'
        return b'{"status":"999","message":"odd"}'
    led = C.Ledger(str(tmp_path / "L"), "run1")
    cl = C.Client(KEY, 100, sleep=0, opener=opener, retries=1)
    raw = str(tmp_path / "raw")
    for _ in range(5):
        C.do_file(cl, led, raw, "doc", "R014")
        C.do_file(cl, led, raw, "doc", "R999")
    st = [(r["task_key"], r["status"]) for r in led.rows]
    assert st.count(("R014", "NO_DATA")) == 1
    assert st.count(("R999", "TRANSIENT")) == 3 and cl.calls == 4
    led2 = C.Ledger(str(tmp_path / "L"), "run2")  # 다음 실행에서는 다시 시도
    C.do_file(cl, led2, raw, "doc", "R999")
    assert cl.calls == 5


def test_daily_usage_counts_kst_day(tmp_path):
    import daily_usage as D
    p = tmp_path / "runs.jsonl"
    p.write_text('{"finished_at_utc":"2026-12-13T14:59:00Z","calls":5}\n'
                 '{"finished_at_utc":"2026-12-13T15:01:00Z","calls":7}\n'
                 '{"finished_at_utc":"2026-12-14T14:00:00Z","calls":3}\n', encoding="utf-8")
    assert D.used_on(str(p), D.dt.date(2026, 12, 13)) == 5   # 12/13 23:59 KST
    assert D.used_on(str(p), D.dt.date(2026, 12, 14)) == 10  # 12/14 00:01, 23:00 KST


def _xbrl_opener(missing=()):
    import io, threading, zipfile
    lock = threading.Lock(); seen = []

    def opener(url):
        q = dict(x.split("=", 1) for x in url.split("?", 1)[1].split("&"))
        with lock:
            seen.append(q["rcept_no"])
        if q["rcept_no"] in missing:
            return b'{"status":"014","message":"file missing"}'
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.xbrl", "<x>%s</x>" % q["rcept_no"])
        return buf.getvalue()
    return opener, seen


def test_parallel_files_budget_and_resume(tmp_path):
    """동시 받기: 호출 상한을 넘지 않고, 원장에 한 번씩만 적히며, 다음 실행은 끝난 건을 건너뛴다."""
    C.time.sleep = lambda s: None
    todo = [{"rcept_no": "R%03d" % i, "reprt_code": "11011"} for i in range(30)]
    opener, seen = _xbrl_opener(missing={"R003", "R017"})
    raw, L = str(tmp_path / "raw"), str(tmp_path / "L")
    led = C.Ledger(L, "r1"); cl = C.Client(KEY, 13, sleep=0, opener=opener)
    s, called, stop = C.do_files_parallel(cl, led, raw, "xbrl", todo, 4, 0, None)
    assert cl.calls == 13 and called == 13 and stop.startswith("BUDGET")
    assert len(led.rows) == 13 and len({r["task_key"] for r in led.rows}) == 13
    assert all(KEY not in r["dart_message"] for r in led.rows)
    led2 = C.Ledger(L, "r2"); cl2 = C.Client(KEY, 100, sleep=0, opener=opener)
    s, called, stop = C.do_files_parallel(cl2, led2, raw, "xbrl", todo, 4, 0, None)
    assert called == 17 and stop == ""
    st = {}
    for r in led2.rows:
        st[r["task_key"]] = r["status"]
    assert len(st) == 30 and st["R003"] == "NO_DATA" and st["R017"] == "NO_DATA"
    assert sum(1 for v in st.values() if v == "OK") == 28
    assert len(seen) == 30  # 같은 건을 두 번 부르지 않음


def test_parallel_batch_and_deadline(tmp_path):
    import datetime as dt
    C.time.sleep = lambda s: None
    todo = [{"rcept_no": "R%03d" % i, "reprt_code": "11011"} for i in range(30)]
    opener, _ = _xbrl_opener()
    led = C.Ledger(str(tmp_path / "L"), "r1"); cl = C.Client(KEY, 100, sleep=0, opener=opener)
    s, called, stop = C.do_files_parallel(cl, led, str(tmp_path / "raw"), "xbrl", todo, 4, 10, None)
    assert called == 10 and stop == ""
    past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)
    s, called, stop = C.do_files_parallel(cl, led, str(tmp_path / "raw"), "xbrl", todo, 4, 10, past)
    assert called == 0 and stop.startswith("DEADLINE")
