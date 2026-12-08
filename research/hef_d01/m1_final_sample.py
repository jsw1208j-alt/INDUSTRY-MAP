"""M1 적격 연구 표본 재산정 (HEF-D01-G5A-FINAL-001 의무 6). 연구소 코드는 수정하지 않는다.

연구소 코드(INDUSTRY-MAP research/m1-data 고정 커밋 tools/m1/*, HANDARI-04-RESEARCH PR #10 e01_002_windows.py)를
그대로 돌리되, 격리 규칙을 '입력 장부'에 먼저 적용한다. 모형 학습·예측·DART 호출 없음. 값은 고치지 않는다.

적용 규칙 (입력 fshist 보고서 단위)
  R1 단위 격리   magnitude_report · unit_scan_quarantine 의 보고서 → inc.status='quarantine' (연구소 코드의 QUARANTINE 경로: 값 보존, 사용 불가)
  R2 회계 불일치 accounting_quarantine 의 (보고서, 범위=보고서 fs) → inc.status='quarantine'
  R3 지주사 매출  holding_from_period 이후 보고서의 매출(inc.rev) 제거 → 결측 (연구소 코드의 NO_REV 경로)
  R4 법인 동일성  IDENTITY_OPEN 회사는 장부에서 제외 (별도 관리, 제외 목록 보존)
  (연결·별도 전환은 연구소 코드가 SCOPE_MISMATCH·SCOPE_SWITCH 로 이미 처리, 판 근거 불확실(U)·정정 미복원은 vs·RESTORE_NEEDED 로 이미 처리)
usage: python m1_final_sample.py M1_OUT_DIR M1_CODE_DIR GUARDS HOLDING_CSV KRX_EXCL_LEDGER(open ids csv) WORK_DIR [--no-rules]
"""
import csv
import gzip
import json
import os
import shutil
import subprocess
import sys

REP = {"11013": ("03-31", "1분기보고서"), "11012": ("06-30", "반기보고서"), "11014": ("09-30", "3분기보고서"), "11011": ("12-31", "사업보고서")}


def rd(p):
    return list(csv.DictReader(open(p, encoding="utf-8")))


def load_rules(guards, holding, open_ids):
    rep_all, rep_scope = set(), set()
    for r in rd(os.path.join(guards, "magnitude_report_quarantine.csv")):
        if r["stock_code"]:
            rep_all.add((r["stock_code"], r["period_end"], r["report_type"]))
    for r in rd(os.path.join(guards, "unit_scan_quarantine.csv")):
        rep_all.add((r["stock_code"], r["period_end"], r["report_type"]))
    for r in rd(os.path.join(guards, "accounting_quarantine.csv")):
        rep_scope.add((r["stock_code"], r["period_end"], r["report_type"], r["scope"]))
    hold = {r["stock_code"]: r["holding_from_period"] for r in rd(holding)}
    return rep_all, rep_scope, hold, set(open_ids)


def apply_rules(book, stock, rules, ledger, slug):
    rep_all, rep_scope, hold, openid = rules
    n = 0
    for k, r in book.items():
        if r.get("none") or "std" not in r:
            continue
        y, code = k.split("_")
        pe = f"{y}-{REP[code][0]}"
        rt = REP[code][1]
        inc = r.get("inc")
        why = None
        if (stock, pe, rt) in rep_all:
            why = "UNIT_OR_MAGNITUDE_REPORT"
        elif (stock, pe, rt, r.get("fs")) in rep_scope:
            why = "ACCOUNTING_MISMATCH"
        if why and inc:
            inc["status"] = "quarantine"
            ledger.append((slug, stock, pe, rt, why, "QUARANTINE"))
            n += 1
        if stock in hold and pe >= hold[stock] and inc and inc.get("rev") is not None:
            inc["rev"] = None
            ledger.append((slug, stock, pe, rt, "HOLDING_REVENUE_MISSING", "REV_MISSING"))
            n += 1
    return n


def build(m1_out, code_dir, work, rules, info, tag, apply):
    im = os.path.join(work, tag)
    out = os.path.join(im, "research", "m1", "out")
    if os.path.exists(im):
        shutil.rmtree(im)
    os.makedirs(out)
    os.symlink(os.path.abspath(os.path.join(code_dir, "tools")), os.path.join(im, "tools"))
    for f in os.listdir(m1_out):
        if f != "fshist":
            srcf = os.path.join(m1_out, f)
            dstf = os.path.join(out, f)
            # 쓰기 통과 방지: 원본(lab 산출물)은 절대 symlink 하지 않고 복사한다
            if os.path.isdir(srcf):
                shutil.copytree(srcf, dstf)
            else:
                shutil.copy2(srcf, dstf)
    os.makedirs(os.path.join(out, "fshist"))
    ledger, dropped = [], []
    for f in sorted(os.listdir(os.path.join(m1_out, "fshist"))):
        slug = f[:-8]
        src = os.path.join(m1_out, "fshist", f)
        stock = (info.get(slug) or {}).get("stock_code")
        if apply and stock in rules[3]:
            dropped.append((slug, stock))
            continue
        if apply and stock:
            book = json.loads(gzip.decompress(open(src, "rb").read()))
            if apply_rules(book, stock, rules, ledger, slug):
                with gzip.open(os.path.join(out, "fshist", f), "wt", encoding="utf-8") as fh:
                    json.dump(book, fh, ensure_ascii=False)
                continue
        os.symlink(os.path.abspath(src), os.path.join(out, "fshist", f))
    return im, ledger, dropped


DRIVER = r'''
import gzip, json, sys, os
sys.path.insert(0, "tools/m1")
import diagnostics as D, history_study as H
fp = D.filings()
ks = json.loads((D.O / "ksic_ledger.json").read_text(encoding="utf-8"))["rows"]
books = {p.name[:-8]: json.loads(gzip.decompress(p.read_bytes())) for p in sorted((D.O / "fshist").glob("*.json.gz"))}
H.run(books, fp, ks, D.evaluate, D.series)
'''


def run_all(im, e01_script):
    env = dict(os.environ, PYTHONHASHSEED="0")
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", DRIVER], cwd=im, capture_output=True, text=True, env=env)
    open(os.path.join(im, "history.log"), "w").write(r.stdout + r.stderr)
    if r.returncode:
        raise SystemExit("history_study 실패: " + r.stderr[-800:])
    o = os.path.join(im, "e01_out")
    r2 = subprocess.run([sys.executable, "-W", "ignore", e01_script, im, o], capture_output=True, text=True, env=env)
    open(os.path.join(im, "e01.log"), "w").write(r2.stdout + r2.stderr)
    if r2.returncode:
        raise SystemExit("e01 실패: " + r2.stderr[-800:])


def main():
    m1_out, code_dir, guards, holding, open_csv, work = sys.argv[1:7]
    e01 = os.path.join(work, "e01_002_windows.py")
    info = json.load(open(os.path.join(m1_out, "company_info.json")))
    open_ids = [r["stock_code"] for r in rd(open_csv) if r["reason_code"] == "IDENTITY_OPEN"]
    rules = load_rules(guards, holding, open_ids)
    os.makedirs(work, exist_ok=True)
    res = {}
    for tag, apply in (("base", False), ("final", True)):
        im, ledger, dropped = build(m1_out, code_dir, work, rules, info, tag, apply)
        run_all(im, e01)
        res[tag] = im
        if apply:
            with open(os.path.join(work, "m1_rules_applied.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh); w.writerow(["slug", "stock_code", "period_end", "report_type", "reason", "action"]); w.writerows(ledger)
            with open(os.path.join(work, "m1_firms_dropped.csv"), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh); w.writerow(["slug", "stock_code", "reason"]); w.writerows([(s, c, "IDENTITY_OPEN") for s, c in dropped])
    json.dump(res, open(os.path.join(work, "m1_runs.json"), "w"))
    print(json.dumps({"applied_report_actions": len(ledger), "firms_dropped": len(dropped)}))


if __name__ == "__main__":
    main()
