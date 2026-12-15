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


# ---- 독립감사(HND-IA-20261215-001) 지적 XBRL-IA-01~05 재현·수정 시험 ----
import subprocess, tarfile, hashlib
import verify as V
import classify_nodata as N

LF = C.LEDGER_FIELDS


def _write(p, fields, rows):
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def _persisted_set(tmp_path):
    """OK 2건을 받아 dry-run 으로 묶어 둔 원장 디렉터리를 만든다."""
    todo = [{"rcept_no": "R%03d" % i, "reprt_code": "11011"} for i in range(3)]
    opener, _ = _xbrl_opener(missing={"R002"})
    raw, L = str(tmp_path / "raw"), str(tmp_path / "L")
    led = C.Ledger(L, "r1"); cl = C.Client(KEY, 100, sleep=0, opener=opener)
    C.do_files_parallel(cl, led, raw, "xbrl", todo, 2, 0, None)
    assert P.main(["--raw", raw, "--ledger-dir", L, "--label", "t", "--dry-run"]) == 0
    return raw, L


def test_ia01_unpersisted_ok_file_fails_verify(tmp_path):
    raw, L = _persisted_set(tmp_path)
    assert V.main(["--ledger-dir", L]) == 0
    with open(os.path.join(L, "G5B_COLLECTION_LEDGER.csv"), "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=LF).writerow({"task_type": "xbrl", "task_key": "R009", "page": 1, "status": "OK",
                                                   "raw_path": "xbrl/R009/R009.zip", "sha256": "ab", "run_id": "r2"})
    assert V.main(["--ledger-dir", L]) == 1
    rep = json.load(open(os.path.join(L, "G5B_INTEGRITY_REPORT.json"), encoding="utf-8"))
    assert rep["verdict"] == "FAIL" and rep["verdict_failures"] == {"ok_raw_not_persisted": 1}


def _asset_dir(tmp_path, L):
    """dry-run 묶음을 Release 에서 내려받은 것처럼 같은 이름으로 다시 만든다."""
    am = P.rd(os.path.join(L, "G5B_ASSET_MANIFEST.csv"))
    sm = P.rd(os.path.join(L, "G5B_SOURCE_MANIFEST.csv"))
    d = tmp_path / "assets"; d.mkdir()
    return am, sm, d


def _make_asset(raw, d, name, members, tamper=None):
    p = os.path.join(str(d), name)
    with tarfile.open(p, "w:gz") as t:
        for m in members:
            src = os.path.join(raw, m)
            if tamper == m:
                src = os.path.join(str(d), "x.bin"); open(src, "wb").write(b"tampered")
            t.add(src, arcname=m)
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_ia02_full_restore_problems_fail_verify(tmp_path):
    raw, L = _persisted_set(tmp_path)
    am, sm, d = _asset_dir(tmp_path, L)
    name = am[0]["asset_name"]; members = [r["raw_path"] for r in sm]
    amp = os.path.join(L, "G5B_ASSET_MANIFEST.csv")

    def set_asset_sha(h):
        rows = P.rd(amp); rows[0]["asset_sha256"] = h; _write(amp, list(rows[0].keys()), rows)
        smp = os.path.join(L, "G5B_SOURCE_MANIFEST.csv")
        rows = P.rd(smp)
        for r in rows:
            r["asset_sha256"] = h
        _write(smp, list(rows[0].keys()), rows)

    # 정상
    set_asset_sha(_make_asset(raw, d, name, members))
    assert V.main(["--ledger-dir", L, "--full-restore", str(d)]) == 0
    # 묶음 없음
    assert V.main(["--ledger-dir", L, "--full-restore", str(tmp_path / "nowhere")]) == 1
    rep = json.load(open(os.path.join(L, "G5B_INTEGRITY_REPORT.json"), encoding="utf-8"))
    assert rep["verdict_failures"] == {"full_restore_problems": 1}
    # 묶음 안 파일 손상(묶음 해시는 매니페스트와 맞춤)
    set_asset_sha(_make_asset(raw, d, name, members, tamper=members[0]))
    assert V.main(["--ledger-dir", L, "--full-restore", str(d)]) == 1
    # 매니페스트에 있는 파일이 묶음에서 빠짐
    set_asset_sha(_make_asset(raw, d, name, members[:1]))
    assert V.main(["--ledger-dir", L, "--full-restore", str(d)]) == 1
    rep = json.load(open(os.path.join(L, "G5B_INTEGRITY_REPORT.json"), encoding="utf-8"))
    assert rep["full_restore_check"]["problems"][0][0] == "manifest_file_missing_in_asset"


def test_ia04_recheck_only_no_data_and_classification(tmp_path):
    raw, L = _persisted_set(tmp_path)   # R000, R001 OK / R002 NO_DATA
    rc = tmp_path / "rc.csv"
    _write(str(rc), ["corp_code", "rcept_no", "reprt_code"],
           [{"corp_code": "C1", "rcept_no": "R%03d" % i, "reprt_code": "11011"} for i in range(4)])
    seen = []

    def opener(url):
        seen.append(url.split("rcept_no=")[1].split("&")[0])
        return b'{"status":"014","message":"file missing"}'
    C.urllib.request.urlopen_backup = None
    orig = C.Client.__init__

    def init(self, key, max_calls, sleep=0.25, opener_=None, retries=3):
        orig(self, KEY, max_calls, sleep=0, opener=opener, retries=1)
    C.Client.__init__ = init
    try:
        for _ in range(2):   # 두 번 돌려도 한 번만 부름
            C.main(["xbrl_recheck", "--receipts", str(rc), "--raw", raw, "--ledger-dir", L, "--run-id", "rc"])
    finally:
        C.Client.__init__ = orig
    assert seen == ["R002"]   # NO_DATA 였던 것만, 요청 전(R003)·OK 는 부르지 않음
    rows = P.rd(os.path.join(L, "G5B_COLLECTION_LEDGER.csv"))
    assert [(r["task_type"], r["task_key"], r["status"]) for r in rows if r["task_type"] == "xbrl_recheck"] == \
        [("xbrl_recheck", "R002", "NO_DATA")]
    assert [r["status"] for r in rows if r["task_type"] == "xbrl" and r["task_key"] == "R002"] == ["NO_DATA"]
    # 분류: 같은 기간 다른 판본
    idx = tmp_path / "idx.csv"
    _write(str(idx), ["corp_code", "rcept_no", "reprt_code", "period", "report_nm", "tags", "is_original"],
           [{"corp_code": "C1", "rcept_no": "R000", "reprt_code": "11011", "period": "2020.12"},
            {"corp_code": "C1", "rcept_no": "R002", "reprt_code": "11011", "period": "2020.12", "tags": "기재정정"},
            {"corp_code": "C2", "rcept_no": "R005", "reprt_code": "11011", "period": "2021.12"}])
    rows.append({"task_type": "xbrl", "task_key": "R005", "page": "1", "status": "NO_DATA", "dart_status": "014"})
    s = N.classify(rows, str(idx), str(tmp_path / "out.csv"))
    out = {r["rcept_no"]: r for r in P.rd(str(tmp_path / "out.csv"))}
    assert out["R002"]["alt_state"] == "ALT_VERSION_OK" and out["R002"]["alt_ok_rcept_nos"] == "R000"
    assert out["R002"]["recheck_state"] == "NO_DATA" and out["R002"]["period_state"] == "PERIOD_COVERED"
    assert out["R005"]["alt_state"] == "NO_OTHER_VERSION" and out["R005"]["period_state"] == "PERIOD_NO_XBRL"
    assert s["no_data_receipts"] == 2


def _git_env(tmp_path, remote_ok=True):
    """run_request.sh 를 가짜 저장소에서 돌릴 준비: 대상 0건 요청, 원격은 실제 bare 저장소 또는 없는 경로."""
    here = os.path.dirname(os.path.abspath(__file__))
    repo = tmp_path / "repo"; (repo / "research/hef_d01").mkdir(parents=True)
    subprocess.run(["cp", "-r", here, str(repo / "research/hef_d01/g5b")], check=True)
    subprocess.run(["rm", "-rf", str(repo / "research/hef_d01/g5b/__pycache__")], check=True)
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    Ld = repo / "research/hef_d01/out/gate5b_collection"; Ld.mkdir(parents=True)
    _write(str(repo / "rc.csv"), ["corp_code", "rcept_no", "reprt_code"], [])
    req = repo / "req.json"
    req.write_text(json.dumps({"mode": "xbrl", "receipts": "rc.csv", "max_calls": 5, "label": "t"}), encoding="utf-8")
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    g("init", "-q", "-b", "br"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    g("add", "-A"); g("commit", "-q", "-m", "init")
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(bare)], check=True)
    g("remote", "add", "origin", str(bare) if remote_ok else str(tmp_path / "missing.git"))
    env = dict(os.environ, GITHUB_REF_NAME="br", GITHUB_RUN_ID="1", G5B_PUSH_SLEEP="0", RUNNER_TEMP=str(tmp_path),
               GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"), DART_API_KEY="TESTKEY_dummy_not_real")
    return repo, Ld, req, env


def test_ia03_push_failure_fails_job(tmp_path):
    repo, Ld, req, env = _git_env(tmp_path, remote_ok=False)
    r = subprocess.run(["bash", "research/hef_d01/g5b/run_request.sh", str(req)], cwd=str(repo), env=env,
                       capture_output=True, text=True)
    assert r.returncode == 1 and "push 5회 실패" in r.stdout


def test_ia05_verify_failure_fails_job_after_pushing_report(tmp_path):
    repo, Ld, req, env = _git_env(tmp_path, remote_ok=True)
    r = subprocess.run(["bash", "research/hef_d01/g5b/run_request.sh", str(req)], cwd=str(repo), env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    # 원장과 매니페스트 해시가 어긋나게 만들면 점검 실패 → 보고서는 push 되고 작업은 실패
    with open(Ld / "G5B_COLLECTION_LEDGER.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LF); w.writeheader()
        w.writerow({"task_type": "xbrl", "task_key": "R9", "page": 1, "status": "OK", "raw_path": "xbrl/R9.zip", "sha256": "ab"})
    _write(str(Ld / "G5B_SOURCE_MANIFEST.csv"), P.SM, [{"raw_path": "xbrl/R9.zip", "sha256": "cd", "asset_name": "a",
                                                       "restore_verified": "True"}])
    r = subprocess.run(["bash", "research/hef_d01/g5b/run_request.sh", str(req)], cwd=str(repo), env=env,
                       capture_output=True, text=True)
    assert r.returncode == 1 and "무결성 점검 실패" in r.stdout
    log = subprocess.run(["git", "-C", str(tmp_path / "bare.git"), "log", "--oneline", "br"], capture_output=True, text=True).stdout
    assert "무결성 점검 결과" in log
    rep = subprocess.run(["git", "-C", str(tmp_path / "bare.git"), "show",
                          "br:research/hef_d01/out/gate5b_collection/G5B_INTEGRITY_REPORT.json"], capture_output=True, text=True).stdout
    assert json.loads(rep)["verdict"] == "FAIL"
