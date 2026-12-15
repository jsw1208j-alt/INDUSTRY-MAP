"""HEF-D01 Gate 5-B 원천 수집기 (OpenDART).

원칙
- 기본 식별자: DART 고유번호(corp_code). 응답 원문 바이트를 그대로 저장하고 sha256 을 원장에 적는다.
- 판본 보존: 원문 파일은 한 번 쓰면 덮어쓰지 않는다(같은 경로가 있으면 해시가 같아야 하고, 다르면 새 판으로 따로 저장).
- 재개: 원장(G5B_COLLECTION_LEDGER.csv)에 OK/NO_DATA 로 남은 작업은 다시 부르지 않는다(중복 수집 방지).
- 키: 환경변수 DART_API_KEY 에서만 읽는다. 키는 어떤 파일·로그·예외 메시지에도 남기지 않는다.
- 상태 구분: OK(000), NO_DATA(013, 원천 미존재), RATE_LIMIT(020), AUTH(010·011·012·901), MAINTENANCE(800),
  TRANSIENT(통신 오류·5xx·900), PARSE(응답 해석 불가). RATE_LIMIT·AUTH 는 즉시 멈추고 나머지 작업은 다음 실행으로 넘긴다.
- 합성 데이터·추정 없음. 단위·통화는 원문 그대로 두고 여기서 해석하지 않는다.

사용
  python -I collect.py list  --universe U.csv --raw RAW --ledger-dir LDIR [--classes A,B] [--limit N] [--max-calls N]
  python -I collect.py doc   --receipts R.csv --raw RAW --ledger-dir LDIR [--max-calls N]
  python -I collect.py xbrl  --receipts R.csv --raw RAW --ledger-dir LDIR [--max-calls N]
  python -I collect.py xbrl_recheck --receipts R.csv ...   원본 XBRL 이 NO_DATA 였던 접수번호만 한 번 더 부른다.
      결과는 작업 종류 xbrl_recheck 로 따로 적는다(원래 xbrl 기록은 고치지 않음).
"""
import argparse, csv, datetime as dt, hashlib, json, os, sys, threading, time, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

API = "https://opendart.fss.or.kr/api/"
LEDGER_FIELDS = ["task_type", "task_key", "page", "status", "dart_status", "dart_message", "rcpt_count", "total_count",
                 "total_page", "raw_path", "sha256", "bytes", "fetched_at_utc", "attempt", "run_id"]
FAIL_FIELDS = ["task_type", "task_key", "page", "failure_class", "dart_status", "detail", "at_utc", "run_id", "retryable"]
DONE = {"OK", "NO_DATA"}
STOP = {"RATE_LIMIT", "AUTH"}


class Stop(Exception):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def classify(code):
    if code == "000":
        return "OK"
    if code in ("013", "014"):
        # 013 조회된 데이터 없음, 014 파일이 존재하지 않음: 다시 불러도 같은 답이므로 종결 상태로 기록(사유는 dart_status·메시지에 남음)
        return "NO_DATA"
    if code == "020":
        return "RATE_LIMIT"
    if code in ("010", "011", "012", "901"):
        return "AUTH"
    if code == "800":
        return "MAINTENANCE"
    if code in ("100", "101"):
        return "BAD_REQUEST"
    return "TRANSIENT"


class Client:
    """HTTP 호출. 키는 self._k 에만 있고 오류 문자열에서 지운다."""

    def __init__(self, key, max_calls, sleep=0.25, opener=None, retries=3):
        if not key:
            raise Stop("AUTH: DART_API_KEY 환경변수가 비어 있음")
        self._k = key
        self.max_calls = max_calls
        self.calls = 0
        self.sleep = sleep
        self.retries = retries
        self.open = opener or (lambda url: urllib.request.urlopen(url, timeout=90).read())
        self._lock = threading.Lock()

    def scrub(self, s):
        return str(s).replace(self._k, "***")

    def get(self, endpoint, params):
        """(바이트, 실패설명) 반환. 호출 수를 센다. 일시 오류는 지수 대기 후 재시도."""
        q = dict(params); q["crtfc_key"] = self._k
        url = API + endpoint + "?" + urllib.parse.urlencode(q)
        last = ""
        for i in range(self.retries):
            with self._lock:  # 동시 받기에서도 호출 수를 정확히 센다
                if self.calls >= self.max_calls:
                    raise Stop("BUDGET: 이번 실행 호출 상한 %d 도달" % self.max_calls)
                self.calls += 1
            try:
                b = self.open(url)
                time.sleep(self.sleep)
                return b, ""
            except urllib.error.HTTPError as e:
                last = "HTTP %s" % e.code
                if e.code < 500 and e.code != 429:
                    return None, last
            except Exception as e:  # 통신 오류. 메시지에 URL(키 포함)이 들어갈 수 있어 지운다
                last = self.scrub(type(e).__name__ + ": " + str(e))[:200]
            time.sleep(min(60, 2 ** (i + 2)))
        return None, last


class Ledger:
    def __init__(self, d, run_id):
        os.makedirs(d, exist_ok=True)
        self.path = os.path.join(d, "G5B_COLLECTION_LEDGER.csv")
        self.fpath = os.path.join(d, "G5B_FAILURE_LEDGER.csv")
        self.run_id = run_id
        self.rows = []
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                self.rows = list(csv.DictReader(f))
        self.done = {(r["task_type"], r["task_key"], r["page"]) for r in self.rows if r["status"] in DONE}
        self.attempts = {}
        for r in self.rows:
            k = (r["task_type"], r["task_key"], r["page"])
            self.attempts[k] = max(self.attempts.get(k, 0), int(r["attempt"] or 0))

    def exhausted(self, k, cap=3):
        """이번 실행(run_id)에서 같은 작업이 cap 번 이상 종결 없이 실패했으면 True. 묶음마다 같은 실패 작업을 되풀이 호출하지 않게 한다."""
        n = sum(1 for r in self.rows if (r["task_type"], r["task_key"], str(r["page"])) == k
                and r["run_id"] == self.run_id and r["status"] not in DONE)
        return n >= cap

    def _append(self, path, fields, row):
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            if new:
                w.writeheader()
            w.writerow(row)

    def add(self, row):
        k = (row["task_type"], row["task_key"], str(row["page"]))
        if k in self.done:
            raise AssertionError("중복 수집 시도: %s" % (k,))
        row["attempt"] = self.attempts.get(k, 0) + 1
        self.attempts[k] = row["attempt"]
        row["run_id"] = self.run_id
        row = {f: row.get(f, "") for f in LEDGER_FIELDS}
        self._append(self.path, LEDGER_FIELDS, row)
        self.rows.append(row)
        if row["status"] in DONE:
            self.done.add(k)

    def fail(self, task_type, key, page, cls, dart_status, detail):
        self._append(self.fpath, FAIL_FIELDS, {
            "task_type": task_type, "task_key": key, "page": page, "failure_class": cls, "dart_status": dart_status,
            "detail": detail, "at_utc": now(), "run_id": self.run_id,
            "retryable": "False" if cls in ("NO_DATA", "BAD_REQUEST") else "True"})


def write_raw(raw_root, rel, b):
    """원문 저장. 같은 경로에 다른 내용이 있으면 덮어쓰지 않고 해시 접미사로 새 판을 만든다."""
    p = os.path.join(raw_root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    h = sha(b)
    if os.path.exists(p):
        with open(p, "rb") as f:
            if sha(f.read()) == h:
                return rel, h
        base, ext = os.path.splitext(rel)
        rel = "%s.v_%s%s" % (base, h[:12], ext)
        p = os.path.join(raw_root, rel)
    with open(p, "wb") as f:
        f.write(b)
    return rel, h


def do_list(cl, led, raw, corp, end_de):
    """반환: 이번에 실제로 호출했는지.
    정기공시(A) 전체 판본 목록 2015-01-01 ~ end_de. 최초·정정·첨부정정·첨부추가 모두(last_reprt_at=N)."""
    page, total_page, called = 1, 1, False
    while page <= total_page:
        key = (("list", corp, str(page)))
        if key in led.done:
            # 이미 받은 페이지: 총 페이지 수를 원장에서 읽어 다음 페이지로
            tp = [r["total_page"] for r in led.rows if (r["task_type"], r["task_key"], r["page"]) == key and r["status"] in DONE]
            total_page = int(tp[-1] or 1) if tp else total_page
            page += 1
            continue
        if led.exhausted(key):
            return called
        params = {"corp_code": corp, "bgn_de": "20150101", "end_de": end_de, "pblntf_ty": "A",
                  "last_reprt_at": "N", "page_no": page, "page_count": 100}
        called = True
        b, err = cl.get("list.json", params)
        if b is None:
            led.add({"task_type": "list", "task_key": corp, "page": page, "status": "TRANSIENT", "dart_message": err,
                     "fetched_at_utc": now()})
            led.fail("list", corp, page, "TRANSIENT", "", err)
            return called
        try:
            j = json.loads(b.decode("utf-8"))
            code, msg = j.get("status", ""), j.get("message", "")
        except Exception as e:
            led.add({"task_type": "list", "task_key": corp, "page": page, "status": "PARSE", "fetched_at_utc": now()})
            led.fail("list", corp, page, "PARSE", "", cl.scrub(e)[:200])
            return called
        st = classify(code)
        rel, h = write_raw(raw, "list/%s/p%03d.json" % (corp, page), b) if st in DONE else ("", "")
        led.add({"task_type": "list", "task_key": corp, "page": page, "status": st, "dart_status": code,
                 "dart_message": msg[:120], "rcpt_count": len(j.get("list", []) or []),
                 "total_count": j.get("total_count", ""), "total_page": j.get("total_page", ""),
                 "raw_path": rel, "sha256": h, "bytes": len(b) if rel else "", "fetched_at_utc": now()})
        if st not in DONE:
            led.fail("list", corp, page, st, code, msg[:200])
            if st in STOP:
                raise Stop("%s: %s" % (st, msg))
            return called
        total_page = int(j.get("total_page") or 1) if st == "OK" else 1
        page += 1
    return called


def file_params(kind, rcept_no, reprt_code=""):
    return ("document.xml", {"rcept_no": rcept_no}) if kind == "doc" else \
        ("fnlttXbrl.xml", {"rcept_no": rcept_no, "reprt_code": reprt_code})


def fetch_file(cl, kind, rcept_no, reprt_code=""):
    """네트워크만 한다(여러 건 동시 실행용). (바이트, 오류, Stop 예외) 반환."""
    try:
        b, err = cl.get(*file_params(kind, rcept_no, reprt_code))
        return b, err, None
    except Stop as e:
        return None, "", e


def record_file(led, raw, kind, rcept_no, b, err):
    """받은 결과를 원장에 적는다(한 스레드에서만 부른다). 멈춤 상태면 Stop 을 올린다."""
    if b is None:
        led.add({"task_type": kind, "task_key": rcept_no, "page": 1, "status": "TRANSIENT", "dart_message": err, "fetched_at_utc": now()})
        led.fail(kind, rcept_no, 1, "TRANSIENT", "", err)
        return
    if b[:2] == b"PK":
        rel, h = write_raw(raw, "%s/%s/%s.zip" % (kind, rcept_no[:6], rcept_no), b)
        led.add({"task_type": kind, "task_key": rcept_no, "page": 1, "status": "OK", "dart_status": "000",
                 "raw_path": rel, "sha256": h, "bytes": len(b), "fetched_at_utc": now()})
        return
    txt = b[:2000].decode("utf-8", "replace")
    import re
    m = re.search(r"<status>(\d+)</status>", txt) or re.search(r'"status"\s*:\s*"(\d+)"', txt)
    code = m.group(1) if m else ""
    mm = re.search(r"<message>(.*?)</message>", txt) or re.search(r'"message"\s*:\s*"(.*?)"', txt)
    msg = mm.group(1) if mm else ""
    st = classify(code) if code else "PARSE"
    led.add({"task_type": kind, "task_key": rcept_no, "page": 1, "status": st, "dart_status": code,
             "dart_message": msg[:120], "fetched_at_utc": now()})
    led.fail(kind, rcept_no, 1, st, code, msg[:200])
    if st in STOP:
        raise Stop("%s: %s" % (st, msg))


def do_file(cl, led, raw, kind, rcept_no, reprt_code=""):
    """원문(document.xml) 또는 원본 XBRL(fnlttXbrl.xml) ZIP 한 건. 오류 시 DART 는 JSON/XML 오류문을 돌려준다."""
    key = (kind, rcept_no, "1")
    if key in led.done or led.exhausted(key):
        return False
    b, err, stop = fetch_file(cl, kind, rcept_no, reprt_code)
    if stop:
        raise stop
    record_file(led, raw, kind, rcept_no, b, err)
    return True


def do_files_parallel(cl, led, raw, kind, todo, workers, batch_tasks, deadline, progress_every=50):
    """todo 의 접수번호를 workers 개씩 동시에 받는다. 원장 기록은 이 스레드에서 순서대로 한다.
    (seen, called, stop_reason) 반환."""
    seen = called = 0
    stop_reason = ""
    i = 0
    t0 = time.monotonic(); counts = {}; last_print = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        while i < len(todo):
            if deadline and dt.datetime.now(dt.timezone.utc) >= deadline:
                return seen, called, "DEADLINE: 실행 시간 한도 전에 멈춤"
            room = (batch_tasks - called) if batch_tasks else workers * 4
            if room <= 0:
                break
            chunk = []
            while i < len(todo) and len(chunk) < min(room, workers * 4):
                r = todo[i]; i += 1; seen += 1
                key = (kind, r["rcept_no"], "1")
                if key in led.done or led.exhausted(key):
                    continue
                chunk.append(r)
            if not chunk:
                continue
            futs = [ex.submit(fetch_file, cl, kind, r["rcept_no"], r.get("reprt_code", "")) for r in chunk]
            stop = None
            for r, f in zip(chunk, futs):
                b, err, st = f.result()
                if st:  # 호출 상한에 걸려 부르지 못한 건은 원장에 적지 않는다(다음 실행에서 다시)
                    stop = stop or st
                    continue
                called += 1
                try:
                    record_file(led, raw, kind, r["rcept_no"], b, err)
                except Stop as e:
                    stop = stop or e
                stt = led.rows[-1]["status"]; counts[stt] = counts.get(stt, 0) + 1
            if called - last_print >= progress_every:  # 진행 상황(키·URL 없음)
                last_print = called
                print("진행: %d건 호출 %s, %.0f초" % (called, json.dumps(counts, ensure_ascii=False), time.monotonic() - t0), flush=True)
            if stop:
                return seen, called, cl.scrub(stop)
    return seen, called, stop_reason


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["list", "doc", "xbrl", "xbrl_recheck"])
    ap.add_argument("--universe"); ap.add_argument("--receipts")
    ap.add_argument("--raw", required=True); ap.add_argument("--ledger-dir", required=True)
    ap.add_argument("--classes", default=""); ap.add_argument("--corp-codes", default="")
    ap.add_argument("--limit", type=int, default=0); ap.add_argument("--max-calls", type=int, default=1000)
    ap.add_argument("--batch-tasks", type=int, default=0, help="실제 호출한 작업이 이 수에 이르면 멈춤(배치)")
    ap.add_argument("--end-de", default=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y%m%d"))
    ap.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", "local"))
    ap.add_argument("--workers", type=int, default=1, help="원문·XBRL 을 동시에 받을 수(1이면 한 건씩)")
    ap.add_argument("--progress-every", type=int, default=50)
    ap.add_argument("--deadline-utc", default="", help="이 시각(UTC, ISO)이 지나면 새 작업을 시작하지 않음")
    a = ap.parse_args(argv)
    led = Ledger(a.ledger_dir, a.run_id)
    cl = Client(os.environ.get("DART_API_KEY", ""), a.max_calls)
    stop_reason, n_tasks, n_called = "", 0, 0
    try:
        if a.mode == "list":
            with open(a.universe, encoding="utf-8") as f:
                u = list(csv.DictReader(f))
            u.sort(key=lambda r: (int(r.get("priority") or 9), r["corp_code"]))
            if a.classes:
                u = [r for r in u if r["universe_class"] in a.classes.split(",")]
            if a.corp_codes:
                keep = a.corp_codes.split(","); u = [r for r in u if r["corp_code"] in keep]
            if a.limit:
                u = u[:a.limit]
            for r in u:
                if a.batch_tasks and n_called >= a.batch_tasks:
                    break
                n_tasks += 1
                n_called += bool(do_list(cl, led, a.raw, r["corp_code"], a.end_de))
        else:
            with open(a.receipts, encoding="utf-8") as f:
                rc = list(csv.DictReader(f))
            if a.mode == "xbrl_recheck":  # 원본 XBRL 마지막 상태가 NO_DATA 인 접수번호만
                lastx = {}
                for r in led.rows:
                    if r["task_type"] == "xbrl":
                        lastx[r["task_key"]] = r["status"]
                rc = [r for r in rc if lastx.get(r["rcept_no"]) == "NO_DATA"]
            if a.limit:
                rc = rc[:a.limit]
            deadline = dt.datetime.fromisoformat(a.deadline_utc.replace("Z", "+00:00")) if a.deadline_utc else None
            if a.workers > 1:
                n_tasks, n_called, stop_reason = do_files_parallel(cl, led, a.raw, a.mode, rc, a.workers, a.batch_tasks, deadline, a.progress_every)
            else:
                for r in rc:
                    if a.batch_tasks and n_called >= a.batch_tasks:
                        break
                    if deadline and dt.datetime.now(dt.timezone.utc) >= deadline:
                        raise Stop("DEADLINE: 실행 시간 한도 전에 멈춤")
                    n_tasks += 1
                    n_called += bool(do_file(cl, led, a.raw, a.mode, r["rcept_no"], r.get("reprt_code", "")))
    except Stop as e:
        stop_reason = cl.scrub(e)
    res = {"mode": a.mode, "run_id": a.run_id, "calls": cl.calls, "tasks_seen": n_tasks, "tasks_called": n_called,
           "stop_reason": stop_reason, "finished_at_utc": now()}
    print(json.dumps(res, ensure_ascii=False))
    with open(os.path.join(a.ledger_dir, "last_run.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
