"""M1-C 과거 재무제표 수집 (DART fnlttSinglAcntAll, 2015~). 회사×보고서마다 1회(연결 없으면 별도 1회 더).
  · 저장(git): research/m1/out/fshist/<id>.json.gz — 보고서마다 접수번호·연결/별도·응답 해시·
    표준계정(ifrs-full_/dart_) 줄의 당기·전기·누적 금액, build_cards.extract_all 결과(회사 자체 계정 포함)
  · 원본 응답 전체: research/m1/raw/fshist/<id>.jsonl.gz (git 밖, Actions 아티팩트)
  · 재개: 이미 받은 (연도, 보고서)는 건너뜀. 하루 호출 상한 max_calls 를 넘기면 저장하고 멈춤
  · 값은 '받은 날의 판'(정정 반영)이다 → Level B. 판 정보는 rcept_no 로 정정 이력과 맞춘다"""
import datetime as dt, gzip, hashlib, json, os, time
from pathlib import Path
import build_cards as bc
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
        if not (aid.startswith("ifrs-full_") or aid.startswith("dart_")):
            continue
        k = x.get("sj_div", "") + "|" + aid
        if k in out:
            continue
        out[k] = [bc.amt(x.get("thstrm_amount")), bc.amt(x.get("frmtrm_amount")), bc.amt(x.get("thstrm_add_amount"))]
    return out


def named_is(rows):
    """손익계산서 매출·영업이익을 계정명으로 (회사 자체 계정 ID 를 쓰는 회사용). build_cards.ACCOUNTS 와 같은 이름 규칙.
    {"rev": [당기(3개월 또는 연간), 당기 누적], "op": [...], "sj": "IS"|"CIS"} — 못 찾으면 키 없음"""
    import re
    out = {}
    for sj in ("IS", "CIS"):
        use = [x for x in rows if x.get("sj_div") == sj]
        for f in ("rev", "op"):
            if f in out:
                continue
            for x in use:
                nm = re.sub(r"\s", "", x.get("account_nm", ""))
                if any(nm.startswith(n) for n in bc.ACCOUNTS[f]):
                    out[f] = [bc.amt(x.get("thstrm_amount")), bc.amt(x.get("thstrm_add_amount"))]
                    out.setdefault("sj", sj)
                    break
    return out


def cur_of(rows):
    """보고 통화 (응답 currency 칸). 원화가 아니면 금액 비교·동료 비교 전에 따로 처리해야 한다 (FX_UNIT_ERROR 방지)"""
    cs = {x.get("currency") for x in rows if x.get("currency")}
    return sorted(cs)[0] if len(cs) == 1 else (sorted(cs) if cs else None)


def reprocess(book_of):
    """지난 실행의 원본 응답(research/m1/raw/fshist/*.jsonl.gz)으로 named_is 를 다시 계산해 채운다 (DART 호출 없음)"""
    n = 0
    for rp in sorted(RAW.glob("*.jsonl.gz")):
        cid = rp.name[:-9]
        book = book_of(cid)
        if book is None:
            continue
        with gzip.open(rp, "rt", encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                r = book.get(j["key"])
                if r and "std" in r and ("is" not in r or "cur" not in r) and (j.get("rows") or [{}])[0].get("rcept_no") == r.get("rcept_no"):
                    r["is"] = named_is(j["rows"]); r["cur"] = cur_of(j["rows"]); n += 1
    return n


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


def main(job):
    today = dt.date.fromisoformat(job.get("today") or dt.date.today().isoformat())
    cap = int(job.get("max_calls", 12000))
    d = bc.Dart(os.environ["DART_API_KEY"], pause=0.12)
    m = bc.read_map()
    # 고유번호는 filing_history 가 받아 둔 기업개황에서 (corpCode.xml 은 크고 가끔 시간 초과)
    info = json.loads(Path("research/m1/out/company_info.json").read_text(encoding="utf-8"))
    corp = {cid: v["corp_code"] for cid, v in info.items() if v.get("corp_code")}
    ids = sorted(c for c in bc.companies(m) if c in corp)
    OUT.mkdir(parents=True, exist_ok=True); RAW.mkdir(parents=True, exist_ok=True)
    years = range(int(job.get("from_year", 2015)), today.year + 1)
    want = [(str(y), r) for y in years for r in REPORTS if due_ok(y, r, today)]
    t0, start, done, stats = time.monotonic(), d.calls, 0, {"ok": 0, "none": 0, "err": 0, "skip_prelist": 0}
    # 지난 원본으로 계정명 매출·영업이익 채우기
    cache = {}
    def book_of(cid):
        p = OUT / (cid + ".json.gz")
        if not p.exists():
            return None
        if cid not in cache:
            cache[cid] = json.loads(gzip.decompress(p.read_bytes()))
        return cache[cid]
    n = reprocess(book_of)
    for cid, b in cache.items():
        (OUT / (cid + ".json.gz")).write_bytes(gzip.compress(json.dumps(b, ensure_ascii=False, separators=(",", ":")).encode()))
    print("원본으로 다시 계산한 보고서 %d" % n)
    fy = first_years()
    import threading
    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock()
    used = [0]
    workers = int(job.get("workers", 4))
    stop_at = time.monotonic() + float(job.get("minutes", 290)) * 60      # 워크플로 제한(330분) 전에 저장하고 멈춤
    darts = [bc.Dart(os.environ["DART_API_KEY"], pause=0.12 * workers) for _ in range(workers)]   # 합쳐서 분당 약 500회 이하

    def over():
        return used[0] >= cap or time.monotonic() > stop_at

    def one(n_cid):
        n, cid = n_cid
        dd = darts[n % workers]
        if over():
            return
        p = OUT / (cid + ".json.gz")
        book = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        todo = [(y, r) for y, r in want if y + "_" + r not in book]
        local = {"ok": 0, "none": 0, "err": 0, "skip_prelist": 0}
        if cid in fy:
            pre = [(y, r) for y, r in todo if int(y) < fy[cid]]
            for y, r in pre:
                book[y + "_" + r] = {"none": True, "why": "before_first_periodic_report", "fetched": today.isoformat()}
            local["skip_prelist"] += len(pre)
            todo = [x for x in todo if x not in pre]
        card = bc.load_json(bc.OUT_DIR / (cid + ".json")) or {}
        first = "OFS" if (card.get("_fin") or {}).get("fs_word") == "별도" else "CFS"
        raw = gzip.open(RAW / (cid + ".jsonl.gz"), "at", encoding="utf-8") if todo else None
        for y, r in todo:
            if over():
                break
            rec = None
            for fs in (first, "OFS" if first == "CFS" else "CFS"):
                before = dd.calls
                try:
                    res = dd.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=y, reprt_code=r, fs_div=fs)
                except bc.FetchError as e:
                    rec = {"err": str(e)[:120]}; local["err"] += 1
                finally:
                    with lock:
                        used[0] += dd.calls - before
                if rec:
                    break
                rows = res.get("list") or []
                if rows:
                    body_ = json.dumps(rows, ensure_ascii=False, sort_keys=True)
                    raw.write(json.dumps({"key": y + "_" + r, "fs": fs, "rows": rows}, ensure_ascii=False) + "\n")
                    ex = bc.extract_all(rows)
                    rec = {"rcept_no": rows[0].get("rcept_no"), "fs": fs, "is": named_is(rows), "cur": cur_of(rows),
                           "sha256": hashlib.sha256(body_.encode()).hexdigest(),
                           "fetched": today.isoformat(), "std": std_rows(rows),
                           "ex": {k: v for k, v in ex.items() if not k.startswith("_")},
                           "ex_prev": ex.get("_prev") or {}}
                    local["ok"] += 1
                    break
            if rec is None:
                rec = {"none": True, "fetched": today.isoformat()}; local["none"] += 1
            if "err" not in rec:
                book[y + "_" + r] = rec
        if raw:
            raw.close()
        if book:
            p.write_bytes(gzip.compress(json.dumps(book, ensure_ascii=False, separators=(",", ":")).encode()))
        with lock:
            for k, v in local.items():
                stats[k] += v
            nonlocal_done[0] += 1
            if nonlocal_done[0] % 25 == 0:
                print("%d곳  호출 %d  %s  %.0f초" % (nonlocal_done[0], used[0], stats, time.monotonic() - t0), flush=True)

    nonlocal_done = [0]
    with ThreadPoolExecutor(workers) as ex_:
        list(ex_.map(one, enumerate(ids)))
    if over():
        print("호출 상한 또는 시간 예산 도달 — 저장하고 멈춤 (다음 실행에서 이어 받음)")
    left = sum(1 for cid in ids for y, r in want
               if not (OUT / (cid + ".json.gz")).exists() or y + "_" + r not in json.loads(gzip.decompress((OUT / (cid + ".json.gz")).read_bytes())))
    Path("research/m1/out/fshist_progress.json").write_text(json.dumps({
        "run_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "calls": used[0], "workers": workers, "seconds": round(time.monotonic() - t0), "stats": stats,
        "companies": len(ids), "reports_wanted": len(want), "left": left}, ensure_ascii=False, indent=1))
    print("끝: 호출 %d, %s, 남은 (회사×보고서) %d, %.0f초" % (used[0], stats, left, time.monotonic() - t0))
