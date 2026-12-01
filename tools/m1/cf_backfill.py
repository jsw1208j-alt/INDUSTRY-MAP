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
    t0, start, done, stats = time.monotonic(), d.calls, 0, {"ok": 0, "none": 0, "err": 0}
    for cid in ids:
        p = OUT / (cid + ".json.gz")
        book = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        todo = [(y, r) for y, r in want if y + "_" + r not in book]
        if not todo:
            continue
        card = bc.load_json(bc.OUT_DIR / (cid + ".json")) or {}
        first = "OFS" if (card.get("_fin") or {}).get("fs_word") == "별도" else "CFS"
        raw = gzip.open(RAW / (cid + ".jsonl.gz"), "at", encoding="utf-8")
        for y, r in todo:
            if d.calls - start >= cap:
                break
            rec = None
            for fs in (first, "OFS" if first == "CFS" else "CFS"):
                try:
                    res = d.get("fnlttSinglAcntAll.json", corp_code=corp[cid], bsns_year=y, reprt_code=r, fs_div=fs)
                except bc.FetchError as e:
                    rec = {"err": str(e)[:120]}; stats["err"] += 1
                    break
                rows = res.get("list") or []
                if rows:
                    body = json.dumps(rows, ensure_ascii=False, sort_keys=True)
                    raw.write(json.dumps({"key": y + "_" + r, "fs": fs, "rows": rows}, ensure_ascii=False) + "\n")
                    ex = bc.extract_all(rows)
                    rec = {"rcept_no": rows[0].get("rcept_no"), "fs": fs, "sha256": hashlib.sha256(body.encode()).hexdigest(),
                           "fetched": today.isoformat(), "std": std_rows(rows),
                           "ex": {k: v for k, v in ex.items() if not k.startswith("_")},
                           "ex_prev": ex.get("_prev") or {}}
                    stats["ok"] += 1
                    break
            if rec is None:
                rec = {"none": True, "fetched": today.isoformat()}; stats["none"] += 1
            if "err" not in rec:
                book[y + "_" + r] = rec
        raw.close()
        p.write_bytes(gzip.compress(json.dumps(book, ensure_ascii=False, separators=(",", ":")).encode()))
        done += 1
        if done % 25 == 0:
            print("%d곳  호출 %d  %s  %.0f초" % (done, d.calls - start, stats, time.monotonic() - t0))
        if d.calls - start >= cap:
            print("호출 상한 %d 도달 — 저장하고 멈춤 (다음 실행에서 이어 받음)" % cap)
            break
    left = sum(1 for cid in ids for y, r in want
               if not (OUT / (cid + ".json.gz")).exists() or y + "_" + r not in json.loads(gzip.decompress((OUT / (cid + ".json.gz")).read_bytes())))
    Path("research/m1/out/fshist_progress.json").write_text(json.dumps({
        "run_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "calls": d.calls - start, "seconds": round(time.monotonic() - t0), "stats": stats,
        "companies": len(ids), "reports_wanted": len(want), "left": left}, ensure_ascii=False, indent=1))
    print("끝: 호출 %d, %s, 남은 (회사×보고서) %d, %.0f초" % (d.calls - start, stats, left, time.monotonic() - t0))
