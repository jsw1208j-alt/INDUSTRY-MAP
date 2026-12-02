"""M1-C 과거 재무제표 수집 (DART fnlttSinglAcntAll, 2015~). 회사×보고서마다 1회(첫 회계범위가 비면 다른 범위 1회 더).
  · 장부(git): research/m1/out/fshist/<id>.json.gz — 보고서마다 접수번호·연결/별도(fs)·응답 해시·표준계정 줄·
    손익 추출(extract.income: 근거 계정 ID·이름, 경보, 격리 여부)·build_cards.extract_all 결과·추출기 버전(xv)
  · 원본(git 밖): research/m1/raw/fshist/<id>.jsonl.gz — 인증키 뺀 요청 정보, 응답 전체, 상태 코드·메시지, 수집 시각(UTC),
    응답 해시. 회사 하나가 끝날 때마다 완결된 gzip 조각으로 덧붙인다. 장기 보관은 Release m1-raw
  · 실행마다 먼저 원본 전체로 모든 레코드를 현재 추출기 버전으로 다시 만든다 (값이 있어도 건너뛰지 않음)
  · 호출: 스레드마다 자기 DART 객체, 호출 계수·간격·상한은 Budget 하나로 원자적으로 (재시도도 1회씩 차감)
  · 재개: 이미 받은 (연도, 보고서)는 건너뜀. 단 '공시는 있는데 빈 응답'(2016~)은 한 번 더 부른다
  · 연결/별도: 첫 범위가 비었을 때만 다른 범위를 받고 fs 칸에 남긴다. 시계열은 진단에서 범위별로 끊는다 (섞어 쓰지 않음)
  · 값은 '받은 날의 판'(정정 반영)이다 → Level B. 판 정보는 rcept_no 로 정정 이력과 맞춘다"""
import datetime as dt, gzip, hashlib, json, os, time
from pathlib import Path
import build_cards as bc
import extract as X
OUT = Path("research/m1/out/fshist"); RAW = Path("research/m1/raw/fshist")
REPORTS = ("11013", "11012", "11014", "11011")
DUE = {"11013": (5, 31), "11012": (8, 31), "11014": (11, 30), "11011": (4, 15)}   # 다음 해(사업보고서) 포함 대략 제출 완료 시점


def due_ok(y, r, today):
    m, d = DUE[r]
    yy = y + 1 if r == "11011" else y
    return dt.date(yy, m, d) <= today


def std_rows(rows):
    out = {}
    for x in rows:
        aid = x.get("account_id") or ""
        if not aid.startswith(("ifrs-full_", "ifrs_", "dart_")):      # ifrs_ = 옛 분류체계(2018년 이전 보고서에 많음)
            continue
        k = x.get("sj_div", "") + "|" + aid
        if k in out:
            continue
        out[k] = [bc.amt(x.get("thstrm_amount")), bc.amt(x.get("frmtrm_amount")), bc.amt(x.get("thstrm_add_amount"))]
    return out


def derive(rows, fs, reprt_code):
    """원본 응답 행 → 저장 레코드의 파생 칸 전부 (추출기 버전이 바뀌면 이걸로 전부 다시 만든다)"""
    ex = bc.extract_all(rows)
    inc = X.income(rows, reprt_code)
    return {"rcept_no": rows[0].get("rcept_no"), "fs": fs, "inc": inc, "cur": inc["cur"],
            "std": std_rows(rows), "ex": {k: v for k, v in ex.items() if not k.startswith("_")},
            "ex_prev": ex.get("_prev") or {}, "xv": X.VERSION}


def raw_rows(j):
    return j.get("rows") if j.get("rows") is not None else ((j.get("resp") or {}).get("list") or [])


def read_raw(path):
    """끝이 잘린 gzip(실행 취소로 닫히지 않은 파일)도 읽을 수 있는 데까지 읽는다 → (줄 목록, 잘림 여부)"""
    import zlib
    data = path.read_bytes()
    buf, trunc, pos = b"", False, 0
    while pos < len(data):
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            buf += d.decompress(data[pos:])
        except zlib.error:
            trunc = True; break
        if not d.eof:
            trunc = True; break
        pos = len(data) - len(d.unused_data)
    out = []
    for ln in buf.split(b"\n"):
        if ln.strip():
            try:
                out.append(json.loads(ln))
            except ValueError:
                trunc = True
    return out, trunc


def rebuild(book_of, cids):
    """저장된 원본 응답 전체로 모든 레코드를 현재 추출기 버전으로 다시 만든다 (DART 호출 없음).
    이미 값이 있어도 건너뛰지 않는다. 장부에 없는데 원본에 있는 보고서(중단으로 장부 저장 전에 멈춘 것)도 되살린다.
    → {"rebuilt", "recovered", "no_raw", "truncated_files"}"""
    st = {"rebuilt": 0, "recovered": 0, "no_raw": 0, "truncated_files": []}
    for cid in cids:
        rp = RAW / (cid + ".jsonl.gz")
        book = book_of(cid, create=rp.exists())       # 장부 저장 전에 멈춘 회사(원본만 있음)도 되살린다
        if book is None:
            continue
        lines, trunc = read_raw(rp) if rp.exists() else ([], False)
        if trunc:
            # 끝이 잘린 조각 뒤에 새 조각을 덧붙이면 그 뒤를 못 읽는다 → 읽힌 줄로 완결된 파일을 다시 쓴다 (잘린 원본은 Release 이전 판에 남음)
            st["truncated_files"].append(cid)
            tmp = rp.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress("".join(json.dumps(j, ensure_ascii=False) + "\n" for j in lines).encode()))
            os.replace(tmp, rp)
        last = {}
        for j in lines:
            rows = raw_rows(j)
            if rows:
                last[(j["key"], rows[0].get("rcept_no"))] = j
        bykey = {}
        for (k, rc), j in last.items():
            bykey.setdefault(k, []).append(j)
        for k, r in list(book.items()):
            if r.get("none"):
                continue
            j = last.get((k, r.get("rcept_no")))
            if j is None:
                r["xv"] = None; st["no_raw"] += 1; continue
            keep = {kk: r[kk] for kk in ("sha256", "fetched") if kk in r}
            book[k] = dict(derive(raw_rows(j), j.get("fs") or r.get("fs"), k.split("_")[1]), **keep)
            st["rebuilt"] += 1
        for k, js in bykey.items():
            if k not in book or book[k].get("none"):
                j = js[-1]
                rows = raw_rows(j)
                body_ = json.dumps(rows, ensure_ascii=False, sort_keys=True)
                book[k] = dict(derive(rows, j.get("fs"), k.split("_")[1]),
                               sha256=hashlib.sha256(body_.encode()).hexdigest(), fetched=j.get("fetched_at", "")[:10], recovered=True)
                st["recovered"] += 1
    return st


def save_atomic(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))   # 내용이 같으면 바이트도 같게
    os.replace(tmp, path)


class Budget:
    """모든 스레드가 함께 쓰는 DART 호출 제한기. 재시도까지 포함해 '실제 요청 1회 = 1 차감'을 원자적으로 하고
    상한에 닿으면 BudgetExceeded 를 낸다. 간격도 전체 기준 (워커 수와 상관없이 분당 per_min 회 이하)"""

    class Exceeded(BaseException):
        """BaseException: build_cards.Dart.raw 의 'except Exception' 재시도에 먹히지 않고 바로 올라오게"""

    def __init__(self, cap, per_min):
        import threading
        self.cap, self.interval = cap, 60.0 / per_min
        self.lock, self.next, self.calls = threading.Lock(), 0.0, 0

    def wait(self):
        with self.lock:
            if self.calls >= self.cap:
                raise Budget.Exceeded()
            self.calls += 1
            now = time.monotonic()
            at = max(now, self.next)
            self.next = at + self.interval
        if at > now:
            time.sleep(at - now)


def first_years():
    """회사별 첫 정기보고서 연도 (그 전 기간은 부르지 않는다 — 상장 전 빈 응답이 2회차 호출의 12%)"""
    import re
    rx = re.compile(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)")
    p = Path("research/m1/out/filings_periodic.json")
    if not p.exists():
        return {}
    out = {}
    for cid, rows in json.loads(p.read_text(encoding="utf-8")).items():
        ys = [int(m.group(2)) for _, _, nm in rows for m in [rx.search(nm)] if m]
        if ys:
            out[cid] = min(ys)
    return out


def due_ok_co(y, r, today, dec_fy):
    """12월 결산이 아니면 고정 제출일로 거르지 않는다 (사업연도·보고기간이 달라 날짜를 맞출 수 없음 → 부르고 빈 응답은 그대로 기록)"""
    return due_ok(y, r, today) if dec_fy else int(y) <= today.year


def periodic_filed():
    """{(회사, 'YYYYMM')} — 그 보고기간 정기보고서가 실제로 공시됐는지 (빈 응답이 '진짜 없음'인지 판단용)"""
    import re
    rx = re.compile(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)")
    p = Path("research/m1/out/filings_periodic.json")
    if not p.exists():
        return set()
    return {(co, m.group(2) + m.group(3)) for co, rows in json.loads(p.read_text(encoding="utf-8")).items()
            for _, _, nm in rows for m in [rx.search(nm)] if m}


PE = {"11013": "03", "11012": "06", "11014": "09", "11011": "12"}


def main(job):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    today = dt.date.fromisoformat(job.get("today") or dt.date.today().isoformat())
    cap = int(job.get("max_calls", 11000))
    m = bc.read_map()
    # 고유번호는 filing_history 가 받아 둔 기업개황에서 (corpCode.xml 은 크고 가끔 시간 초과)
    info = json.loads(Path("research/m1/out/company_info.json").read_text(encoding="utf-8"))
    corp = {cid: v["corp_code"] for cid, v in info.items() if v.get("corp_code")}
    dec = {cid: (v.get("acc_mt") or "12") == "12" for cid, v in info.items()}
    ids = sorted(c for c in bc.companies(m) if c in corp)
    OUT.mkdir(parents=True, exist_ok=True); RAW.mkdir(parents=True, exist_ok=True)
    years = range(int(job.get("from_year", 2015)), today.year + 1)
    t0 = time.monotonic()
    stats = {"ok": 0, "none": 0, "err": 0, "skip_prelist": 0, "retry_empty": 0, "recovered_on_retry": 0}
    errs = {}

    # 1) 추출기 버전으로 전부 다시 만들기 (원본만 사용, DART 호출 없음)
    cache = {}
    def book_of(cid, create=False):
        p = OUT / (cid + ".json.gz")
        if cid not in cache:
            if p.exists():
                cache[cid] = json.loads(gzip.decompress(p.read_bytes()))
            elif create:
                cache[cid] = {}
            else:
                return None
        return cache[cid]
    rb = rebuild(book_of, ids)
    for cid, b in cache.items():
        if b:
            save_atomic(OUT / (cid + ".json.gz"), b)
    print("추출기 %s 로 다시 만듦: %s" % (X.VERSION, rb), flush=True)
    if job.get("rebuild_only"):
        Path("research/m1/out/fshist_rebuild.json").write_text(json.dumps(dict(rb, version=X.VERSION), ensure_ascii=False, indent=1))
        return

    fy, filed = first_years(), periodic_filed()
    budget = Budget(cap, int(job.get("per_min", 500)))
    local_d = threading.local()

    def dart():
        if not hasattr(local_d, "d"):
            d = bc.Dart(os.environ["DART_API_KEY"])
            d.pace = budget                     # 스레드마다 자기 객체, 호출 계수·간격은 전체 공유
            local_d.d = d
        return local_d.d

    lock = threading.Lock()
    stop_at = time.monotonic() + float(job.get("minutes", 290)) * 60      # 워크플로 제한(330분) 전에 저장하고 멈춤
    halted = threading.Event()

    def over():
        return halted.is_set() or budget.calls >= cap or time.monotonic() > stop_at

    def one(cid):
        if over():
            return
        p = OUT / (cid + ".json.gz")
        book = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        want = [(str(y), r) for y in years for r in REPORTS if due_ok_co(y, r, today, dec.get(cid, True))]
        todo = []
        for y, r in want:
            rec = book.get(y + "_" + r)
            if rec is None:
                todo.append((y, r, False))
            elif rec.get("none") and rec.get("why") != "before_first_periodic_report" and int(y) >= 2016 \
                    and (cid, y + PE[r]) in filed and int(rec.get("attempts", 1)) < 2:
                todo.append((y, r, True))           # 공시는 있는데 빈 응답 → 일시 오류일 수 있어 한 번 더
        local = dict.fromkeys(stats, 0)
        if cid in fy:
            pre = [(y, r, rt) for y, r, rt in todo if int(y) < fy[cid] and not rt]
            for y, r, _ in pre:
                book[y + "_" + r] = {"none": True, "why": "before_first_periodic_report", "fetched": today.isoformat()}
            local["skip_prelist"] += len(pre)
            todo = [x for x in todo if x not in pre]
        card = bc.load_json(bc.OUT_DIR / (cid + ".json")) or {}
        first = "OFS" if (card.get("_fin") or {}).get("fs_word") == "별도" else "CFS"
        new_raw = []
        try:
            for y, r, retry in todo:
                if over():
                    break
                key = y + "_" + r
                rec, tried = None, []
                for fs in (first, "OFS" if first == "CFS" else "CFS"):
                    params = {"corp_code": corp[cid], "bsns_year": y, "reprt_code": r, "fs_div": fs}
                    try:
                        res = dart().get("fnlttSinglAcntAll.json", **params)
                    except Budget.Exceeded:
                        halted.set(); rec = {"err": "budget"}; break
                    except (bc.FetchError, ValueError) as e:
                        # ValueError: 응답 본문이 중간에 잘린 JSON (4회차에서 발생 — 전체 실행이 죽었음) → 이 보고서만 오류, 다음 실행에서 다시
                        tag = ("bad_json: " if isinstance(e, ValueError) else "") + str(e)[:150]
                        rec = {"err": tag}; local["err"] += 1
                        errs[tag[:40]] = errs.get(tag[:40], 0) + 1
                        break
                    at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                    body_ = json.dumps(res, ensure_ascii=False, sort_keys=True)
                    rows = res.get("list") or []
                    # 원본: 인증키 뺀 요청 정보 + 응답 전체 + 상태 + 시각 + 해시
                    new_raw.append({"key": key, "fs": fs, "endpoint": "fnlttSinglAcntAll.json", "params": params,
                                    "status": res.get("status"), "message": res.get("message"), "fetched_at": at,
                                    "body_sha256": hashlib.sha256(body_.encode()).hexdigest(), "resp": res})
                    tried.append([fs, res.get("status")])
                    if rows:
                        rb_ = json.dumps(rows, ensure_ascii=False, sort_keys=True)
                        rec = dict(derive(rows, fs, r), sha256=hashlib.sha256(rb_.encode()).hexdigest(), fetched=today.isoformat())
                        local["ok"] += 1
                        if retry:
                            local["recovered_on_retry"] += 1
                        break
                if rec is None:
                    prev = book.get(key) or {}
                    rec = {"none": True, "why": "empty", "tried": tried, "fetched": today.isoformat(),
                           "attempts": int(prev.get("attempts", 1)) + 1 if retry else 1}
                    local["none"] += 1
                if retry:
                    local["retry_empty"] += 1
                if "err" not in rec:
                    book[key] = rec
        finally:
            # 회사 단위 저장: 원본은 완결된 gzip 조각으로 덧붙이고(끝 잘림 없음), 장부는 임시 파일 → 교체
            if new_raw:
                blob = gzip.compress("".join(json.dumps(j, ensure_ascii=False) + "\n" for j in new_raw).encode())
                with open(RAW / (cid + ".jsonl.gz"), "ab") as fh:
                    fh.write(blob); fh.flush(); os.fsync(fh.fileno())
            if book:
                save_atomic(p, book)
            with lock:
                for k, v in local.items():
                    stats[k] += v
                done[0] += 1
                if done[0] % 25 == 0:
                    print("%d곳  호출 %d  %s  %.0f초" % (done[0], budget.calls, stats, time.monotonic() - t0), flush=True)

    done = [0]
    workers = int(job.get("workers", 4))
    def safe(cid):
        # 한 회사의 예상 못 한 오류가 전체 수집을 멈추지 않게 (회사 단위 저장은 one 의 finally 에서 이미 끝남)
        try:
            one(cid)
        except Budget.Exceeded:
            halted.set()
        except Exception as e:  # noqa
            with lock:
                errs["company:" + type(e).__name__] = errs.get("company:" + type(e).__name__, 0) + 1
            print("회사 오류 %s: %r" % (cid, e), flush=True)

    with ThreadPoolExecutor(workers) as ex_:
        list(ex_.map(safe, ids))
    if over():
        print("호출 상한 또는 시간 예산 도달 — 저장하고 멈춤 (다음 실행에서 이어 받음)")
    left = 0
    for cid in ids:
        pth = OUT / (cid + ".json.gz")
        bk = json.loads(gzip.decompress(pth.read_bytes())) if pth.exists() else {}
        left += sum(1 for y in years for r in REPORTS if due_ok_co(y, r, today, dec.get(cid, True)) and str(y) + "_" + r not in bk)
    Path("research/m1/out/fshist_progress.json").write_text(json.dumps({
        "run_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "extractor": X.VERSION, "rebuild": rb, "calls": budget.calls, "cap": cap, "workers": workers,
        "seconds": round(time.monotonic() - t0), "stats": stats, "errors": errs,
        "companies": len(ids), "left": left}, ensure_ascii=False, indent=1))
    print("끝: 호출 %d, %s, 남은 (회사×보고서) %d, %.0f초" % (budget.calls, stats, left, time.monotonic() - t0))
