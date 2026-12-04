"""M1 정정 원본 XBRL 1차 복원 시험 (HND-EFR-M1-RD-003 §5, CEO 승인 2026-12-04 "복원실험해").
대상: M1_XBRL_RESTORE_TARGETS.csv 를 행당 호출 낮은 순으로 누적 신규 호출 ≤ select_calls(94) 인 회사 묶음(42곳).
호출 상한 max_calls(100) — 재시도까지 1회씩 차감(Budget). 목록 조회는 하지 않는다(접수번호는 이미 원장에 있음).
기록: 접수번호·상태·zip 해시·파싱 결과·정정본 값과의 차이(매출·영업이익, 같은 회계범위). 원본 zip 은 research/m1/raw/xbrl/ (git 밖, Release 보관)
예측·오차는 계산하지 않는다."""
import csv, datetime as dt, gzip, hashlib, json, os, re
from collections import Counter
from pathlib import Path
import build_cards as bc
from cf_backfill import Budget
from xbrl_probe import parse_xbrl

O = Path("research/m1/out"); RAW = Path("research/m1/raw/xbrl")
CODE = {"03": "11013", "06": "11012", "09": "11014", "12": "11011"}


def selection(limit):
    rows = list(csv.DictReader(open(O / "M1_XBRL_RESTORE_TARGETS.csv", encoding="utf-8-sig")))
    pick = [r for r in rows if int(r["누적 호출"]) <= limit]
    rc = {x["접수번호"]: x for x in csv.DictReader(open(O / "M1_XBRL_RESTORE_RECEIPTS.csv", encoding="utf-8-sig"))}
    todo = []
    for b in pick:
        for r in b["접수번호"].split():
            todo.append((b["회사"], r, rc[r]["보고기간"], rc[r]["이미 보유"] == "1"))
    return pick, todo


def probe_facts():
    d = json.loads((O / "xbrl_probe.json").read_text(encoding="utf-8"))
    return {st["rcept_no"]: st["facts"] for c in d["companies"].values() for st in c.get("steps", [])
            if st.get("ok") and st.get("parsed") and st.get("rcept_no")}


def compare(book, pe, facts):
    """정정본(원장) 값 vs 원본 XBRL 값. 같은 회계범위(원장 fs)에서 매출·영업이익의 당기(q)·누적(cum)"""
    y, mm = pe[:4], pe[4:]
    rec = book.get("%s_%s" % (y, CODE[mm])) or {}
    inc = rec.get("inc") or {}
    fs = rec.get("fs")
    out = {"book_rcept": rec.get("rcept_no"), "book_fs": fs, "book_status": inc.get("status"), "fields": {}}
    f = (facts or {}).get(fs) or {}
    if not f:
        out["verdict"] = "NO_SAME_SCOPE"; out["xbrl_scopes"] = sorted(facts or {}); return out
    diffs = []
    for fld in ("rev", "op"):
        for col in ("q", "cum"):
            b = (inc.get(fld) or {}).get(col)
            x = f.get("%s_%s" % (fld, col))
            if b is None or x is None:
                continue
            out["fields"]["%s_%s" % (fld, col)] = [b, x]
            diffs.append(b != x)
    if not diffs:
        out["verdict"] = "NO_COMPARABLE_FIELD"
    else:
        out["verdict"] = "DIFF" if any(diffs) else "SAME"
    return out


def main(job):
    cap = int(job.get("max_calls", 100))
    pick, todo = selection(int(job.get("select_calls", 94)))
    done = json.loads((O / "xbrl_restored.json").read_text(encoding="utf-8")) if (O / "xbrl_restored.json").exists() else {}
    done_rc = {v["rcept_no"] for v in done.values()}
    if job.get("skip_done"):           # 이전 회차에서 이미 받아 파싱한 접수번호는 다시 부르지 않는다
        pick = [b for b in pick if any(r not in done_rc for r in b["접수번호"].split())]
        todo = [x for x in todo if x[1] not in done_rc]
    out_name = "xbrl_restore_%s.json" % job.get("tag", "run1")
    budget = Budget(cap, 300)
    d = bc.Dart(os.environ["DART_API_KEY"]); d.pace = budget
    RAW.mkdir(parents=True, exist_ok=True)
    books = {}
    log = []
    try:
        for co, rcp, pe, held in todo:
            if co not in books:
                books[co] = json.loads(gzip.decompress((O / "fshist" / (co + ".json.gz")).read_bytes()))
            rec = {"co": co, "rcept_no": rcp, "period": pe, "reused": held}
            path = RAW / ("%s_%s.zip" % (co, rcp))
            if held and path.exists():
                blob = path.read_bytes()
            elif held:   # zip 이 이번 작업 공간에 없으면 표본 시험(xbrl_probe.json)에서 이미 파싱한 값을 그대로 쓴다
                pr = probe_facts().get(rcp)
                if not pr:
                    rec.update(ok=False, why="reused_zip_missing"); log.append(rec); continue
                rec.update(ok=True, parsed=True, facts=pr, flags=[], note="reused_from_xbrl_probe",
                           compare=compare(books[co], pe, pr)); log.append(rec); continue
            else:
                try:
                    blob = d.raw("fnlttXbrl.xml", rcept_no=rcp, reprt_code=CODE[pe[4:]])
                except bc.FetchError as e:
                    rec.update(ok=False, why="fetch: " + str(e)[:120]); log.append(rec); continue
            rec["bytes"] = len(blob); rec["sha256"] = hashlib.sha256(blob).hexdigest()
            if blob[:2] != b"PK":
                txt = blob[:400].decode("utf-8", "replace")
                m = re.search(r"<status>(\d+)</status>.*?<message>(.*?)</message>", txt, re.S)
                rec.update(ok=False, why="status %s %s" % (m.group(1), m.group(2)) if m else "not zip: " + txt[:80])
                log.append(rec); continue
            if not held:
                path.write_bytes(blob)
            try:
                p = parse_xbrl(blob, int(pe[:4]), pe[4:])
            except Exception as e:  # noqa — 파싱 실패도 결과
                rec.update(ok=True, parsed=False, why="parse: " + str(e)[:120]); log.append(rec); continue
            rec.update(ok=True, parsed=bool(p["facts"]), facts=p["facts"], flags=p.get("flags"), note=p.get("note"),
                       label_based=p.get("label_based"), compare=compare(books[co], pe, p["facts"]))
            log.append(rec)
    except Budget.Exceeded:
        log.append({"_stopped": "call cap %d reached" % cap})
    summ = Counter()
    for r in log:
        if "_stopped" in r:
            summ["stopped_at_cap"] += 1; continue
        summ["ok" if r.get("ok") else "fail"] += 1
        if r.get("parsed"):
            summ["parsed"] += 1
            summ["verdict:" + r["compare"]["verdict"]] += 1
    (O / out_name).write_text(json.dumps({
        "run_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "cap": cap, "calls": budget.calls, "bundles": [b["회사"] for b in pick], "receipts": len(todo),
        "summary": dict(summ), "log": log}, ensure_ascii=False, indent=1), encoding="utf-8")
    build_store()
    print("복원 시험: 호출 %d/%d, 묶음 %d, 접수번호 %d, %s" % (budget.calls, cap, len(pick), len(todo), dict(summ)))


def build_store():
    """받은 원본 XBRL 값 → research/m1/out/xbrl_restored.json ("회사|보고기간" → 접수번호·원본 공시일·범위별 값). 호출 없음"""
    store = {}
    for f in sorted(O.glob("xbrl_restore_run*.json")):
        for r in json.loads(f.read_text(encoding="utf-8"))["log"]:
            if r.get("parsed"):
                store["%s|%s" % (r["co"], r["period"])] = {"rcept_no": r["rcept_no"], "facts": r["facts"], "run": f.name,
                                                          "matches_amended": (r.get("compare") or {}).get("verdict")}
    au = O / "xbrl_restore_audit.json"      # 원문 대조에서 '추출 의심'이면 쓰지 않고 보류 (원문 확인 전까지)
    for a in (json.loads(au.read_text(encoding="utf-8")) if au.exists() else []):
        k = "%s|%s" % (a["co"], a["period"])
        if a.get("판정") == "추출 의심" and k in store:
            store[k]["hold"] = "EXTRACTION_SUSPECT"
    (O / "xbrl_restored.json").write_text(json.dumps(store, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return store
