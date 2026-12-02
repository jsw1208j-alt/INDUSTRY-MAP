"""M1 R2 — 원본 XBRL 표본 시험 (HND-EFR-M1-RD-002 §3, CEO 승인 2026-12-02). 추가 DART 호출 상한 150회(재시도·목록 포함).
목적: ① 2014년 이전 XBRL이 실제로 나오는가 ② 정정 전 원본 수치를 복원할 수 있는가 ③ 2015년 전기 비교값(C)이 원래 공시값과 같은가
대상: 위험 기반 10개사 + 층화 무작위 10개사(난수 시드 기록). 회사당 최대 6회:
  list.json(2012~2014 정기보고서 접수번호) 1 · 2014 3분기·1분기 XBRL 2 · 2013 3분기 XBRL 1 · 2015 반기 원본 XBRL 1 · 정정 전 원본 XBRL 1
기록: 요청(인증키 제외)·상태·실패 사유·접수번호·zip 해시·추출 성공 여부·수치 차이. 원본 zip 은 research/m1/raw/xbrl/ (git 밖)
예측·오차 계산 없음."""
import datetime as dt, gzip, hashlib, io, json, os, random, re, zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
import build_cards as bc
from cf_backfill import Budget

O = Path("research/m1/out"); RAW = Path("research/m1/raw/xbrl")
RISK_FIXED = ["bobcat", "gsr", "chipsmedia", "hugel", "classys", "hpsp"]
CODE = {"03": "11013", "06": "11012", "09": "11014", "12": "11011"}
RX = re.compile(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)")
SEED = 20261202


def _q_bounds(y, mm, fy_start=1):
    """(분기 3개월 시작, 누적 시작, 끝) — 12월 결산 기준"""
    m = int(mm)
    end = dt.date(y, m, {3: 31, 6: 30, 9: 30, 12: 31}[m])
    qs = dt.date(y, m - 2, 1)
    return qs.isoformat(), dt.date(y, 1, 1).isoformat(), end.isoformat()


def parse_xbrl(blob, y, mm):
    """zip → {"files": [...], "facts": {scope: {"rev_q","rev_cum","op_q","op_cum"}}, "scopes_seen", "note"}"""
    z = zipfile.ZipFile(io.BytesIO(blob))
    names = z.namelist()
    inst = [n for n in names if n.lower().endswith(".xbrl")]
    out = {"files": names[:12], "facts": {}, "note": None, "flags": []}
    if not inst:
        out["note"] = "NO_INSTANCE"; return out
    if len(inst) > 1:                                    # R16 인스턴스 선택: 여러 개면 가장 큰 것, 경보
        out["flags"].append("MULTI_INSTANCE")
        inst.sort(key=lambda n: -z.getinfo(n).file_size)
    out["instance"] = inst[0]
    root = ET.fromstring(z.read(inst[0]))
    units = {}                                           # R16 unitRef → 통화 (iso4217:KRW 등)
    for u in root.iter():
        if u.tag.endswith("}unit"):
            ms = [(m.text or "").strip().split(":")[-1] for m in u.iter() if m.tag.endswith("}measure")]
            units[u.get("id")] = "/".join(ms)
    ctx = {}
    for c in root.iter():
        if not c.tag.endswith("}context"):
            continue
        cid = c.get("id"); start = end = inst_ = None; dims = []
        for e in c.iter():
            t = e.tag.split("}")[-1]
            if t == "startDate": start = (e.text or "").strip()
            elif t == "endDate": end = (e.text or "").strip()
            elif t == "instant": inst_ = (e.text or "").strip()
            elif t == "explicitMember": dims.append(((e.get("dimension") or "").split(":")[-1], (e.text or "").strip().split(":")[-1]))
        ctx[cid] = (start, end, inst_, dims)
    has_sep = any(any(m == "SeparateMember" for _, m in v[3]) for v in ctx.values())
    qs, cs, end = _q_bounds(y, mm)

    def scope(dims):
        other = [d for d in dims if d[0] != "ConsolidatedAndSeparateFinancialStatementsAxis"]
        if other:
            return None
        mem = [m for d, m in dims if d == "ConsolidatedAndSeparateFinancialStatementsAxis"]
        if mem == ["SeparateMember"]: return "OFS"
        if mem == ["ConsolidatedMember"]: return "CFS"
        return "DEFAULT_CFS" if has_sep else "DEFAULT_UNKNOWN"     # 차원 없는 기본 문맥: 별도 문맥이 따로 있으면 연결로 본다
    want = {"Revenue": "rev", "OperatingIncomeLoss": "op", "ProfitLossFromOperatingActivities": "op"}
    # 회사 자체 확장 요소(udf_IS_…)는 한국어 표준 라벨로 판정 (extract.py 와 같은 '정확 일치' 규칙). 표준 요소가 우선
    labels = {}
    for n in names:
        if re.search(r"lab[^/\\]*-ko", n, re.I):
            lx = z.read(n).decode("utf-8", "replace")
            for m in re.finditer(r'xlink:label="Label_label_([^"]+?)_ko"[^>]*>([^<]+)</', lx):
                labels.setdefault(m.group(1), m.group(2).strip())
    import extract as X
    def field_of(tag):
        local = tag.split("}")[-1]
        if local in want:
            return want[local], 1
        ns = tag.split("}")[0].lstrip("{")
        pref = [k for k, v in root.attrib.items() if v == ns]
        lab = None
        for key in labels:
            if key.endswith("_" + local):
                lab = labels[key]; break
        if lab is None:
            return None, None
        nm = X.norm(lab)
        if (nm in X.REV_NAMES or X.REV_PATTERN.match(nm)) and not any(w in nm for w in X.BAD_WORDS):
            return "rev", 2
        if nm in X.OP_NAMES:
            return "op", 2
        return None, None
    best = {}
    from decimal import Decimal, InvalidOperation
    for e in root:
        f, rank = field_of(e.tag)
        if f is None or e.get("contextRef") not in ctx:
            continue
        if e.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
            continue
        s_, e_, _, dims = ctx[e.get("contextRef")]
        sc = scope(dims)
        if sc is None or e_ != end:
            continue
        try:
            dv = Decimal((e.text or "").strip())     # R16 정밀도: float 를 거치지 않는다
        except InvalidOperation:
            out["flags"].append("BAD_NUMBER"); continue
        if dv != dv.to_integral_value():
            out["flags"].append("NON_INTEGER")
        v = int(dv)
        cur = units.get(e.get("unitRef"))
        if cur != "KRW":
            out["flags"].append("UNIT_%s" % cur)
        slot = "q" if s_ == qs else "cum" if s_ == cs else None
        if mm == "12" and s_ == cs:
            slot = "q"                                   # 연간
        if slot:
            k = (sc, f + "_" + slot)
            if k in best and best[k][0] == rank and best[k][1] != v:
                out["flags"].append("CONFLICT:%s:%s" % k)     # R16 같은 우선순위·같은 문맥 칸에 서로 다른 값
            if k not in best or rank < best[k][0]:
                best[k] = (rank, v)
            out.setdefault("units", {})[sc] = cur
    for (sc, fk), (rank, v) in best.items():
        out["facts"].setdefault(sc, {})[fk] = v
        if rank == 2:
            out.setdefault("label_based", []).append(sc + ":" + fk)
    out["scopes_seen"] = sorted(out["facts"])
    out["flags"] = sorted(set(out["flags"]))
    return out


def pick_companies(books, fp, ks, info):
    fy = {}
    for co, rows in fp.items():
        ys = [int(m.group(2)) for _, _, nm in rows for m in [RX.search(nm)] if m]
        if ys: fy[co] = min(ys)
    risk = [c for c in RISK_FIXED if c in books]
    why = {c: "위험: 연구소 지정" for c in risk}
    def first(cands, tag):
        for c in cands:
            if c in books and c not in risk:
                risk.append(c); why[c] = tag; return
    # 연결/별도 혼합: 장부에 CFS·OFS 둘 다 있는 회사 중 공시 이력이 가장 긴 곳
    mixed = sorted((c for c, b in books.items() if len({r.get("fs") for r in b.values() if not r.get("none")}) > 1), key=lambda c: fy.get(c, 9999))
    first(mixed, "위험: 연결/별도 혼합")
    first(sorted(c for c in books if not (ks.get(c) or {}).get("dec_fy", True)), "위험: 비12월 결산")
    fixn = Counter({c: sum(1 for _, _, nm in fp.get(c, []) if "기재정정" in nm) for c in books})
    first([c for c, _ in fixn.most_common()], "위험: 정정 공시 최다")
    dna_missing = [c for c, b in books.items() if all(not ((r.get("ex") or {}).get("dna")) for r in b.values() if not r.get("none"))]
    first(sorted(dna_missing, key=lambda c: fy.get(c, 9999)), "위험: 감가상각비 전 기간 결측")
    # 층화 무작위: 2015년 이전 상장(첫 정기보고서 ≤ 2015)인 회사를 KSIC 대분류로 층화, 시드 고정
    rng = random.Random(SEED)
    pool = sorted(c for c in books if c not in risk and fy.get(c, 9999) <= 2015)
    by = {}
    for c in pool:
        by.setdefault((ks.get(c) or {}).get("section") or "?", []).append(c)
    secs = sorted(by, key=lambda s: -len(by[s]))
    rnd = []
    while len(rnd) < 10 and any(by.values()):
        for s in secs:
            if by[s] and len(rnd) < 10:
                c = rng.choice(by[s]); by[s].remove(c); rnd.append(c); why[c] = "층화 무작위 (%s, seed %d)" % (s, SEED)
    return risk[:10], rnd, why


def main(job):
    cap = int(job.get("max_calls", 150))
    budget = Budget(cap, 300)
    d = bc.Dart(os.environ["DART_API_KEY"]); d.pace = budget
    fp = json.loads((O / "filings_periodic.json").read_text(encoding="utf-8"))
    ks = json.loads((O / "ksic_ledger.json").read_text(encoding="utf-8"))["rows"]
    info = json.loads((O / "company_info.json").read_text(encoding="utf-8"))
    books = {p.name[:-8]: json.loads(gzip.decompress(p.read_bytes())) for p in sorted((O / "fshist").glob("*.json.gz"))}
    risk, rnd, why = pick_companies(books, fp, ks, info)
    RAW.mkdir(parents=True, exist_ok=True)
    log, res = [], {}

    def call_xbrl(co, rcp, code, y, mm, purpose):
        rec = {"co": co, "purpose": purpose, "rcept_no": rcp, "reprt_code": code, "period": "%d.%s" % (y, mm)}
        try:
            blob = d.raw("fnlttXbrl.xml", rcept_no=rcp, reprt_code=code)
        except Budget.Exceeded:
            raise
        except bc.FetchError as e:
            rec.update(ok=False, why="fetch: " + str(e)[:120]); log.append(rec); return rec
        rec["bytes"] = len(blob); rec["sha256"] = hashlib.sha256(blob).hexdigest()
        if blob[:2] != b"PK":
            txt = blob[:400].decode("utf-8", "replace")
            m = re.search(r"<status>(\d+)</status>.*?<message>(.*?)</message>", txt, re.S)
            rec.update(ok=False, why="status %s %s" % (m.group(1), m.group(2)) if m else "not zip: " + txt[:80])
            log.append(rec); return rec
        (RAW / ("%s_%s.zip" % (co, rcp))).write_bytes(blob)
        try:
            p = parse_xbrl(blob, y, mm)
        except Exception as e:  # noqa — 파싱 실패도 결과로 기록
            rec.update(ok=True, parsed=False, why="parse: " + str(e)[:120]); log.append(rec); return rec
        rec.update(ok=True, parsed=bool(p["facts"]), facts=p["facts"], files=p["files"], note=p["note"])
        log.append(rec); return rec

    try:
        for co in risk + rnd:
            corp = info[co]["corp_code"]; r = {"why": why[co], "steps": []}; res[co] = r
            # ① 2012~2014 정기보고서 목록
            try:
                lst = d.get("list.json", corp_code=corp, bgn_de="20120101", end_de="20141231", pblntf_ty="A",
                            last_reprt_at="N", page_no=1, page_count=100)
                old = [[x["rcept_no"], x["rcept_dt"], x["report_nm"].strip()] for x in lst.get("list", [])]
                r["list_2012_2014"] = {"status": lst.get("status"), "n": len(old), "total_page": lst.get("total_page"), "rows": old}
            except bc.FetchError as e:
                old = []; r["list_2012_2014"] = {"err": str(e)[:120]}
            orig = {}
            for rcp, _, nm in old:
                m = RX.search(nm)
                if m and not nm.startswith("["):
                    orig.setdefault((int(m.group(2)), m.group(3)), rcp)
            # ② 2014 3분기·1분기, 2013 3분기
            for (y, mm) in ((2014, "09"), (2014, "03"), (2013, "09")):
                if (y, mm) in orig:
                    r["steps"].append(call_xbrl(co, orig[(y, mm)], CODE[mm], y, mm, "pre2015"))
                else:
                    r["steps"].append({"purpose": "pre2015", "period": "%d.%s" % (y, mm), "ok": False, "why": "no_filing_in_list"})
            # ③ 2015 반기 원본 → 2016 반기 보고서 전기 비교값(C)과 대조
            f15 = [(rcp, nm) for rcp, _, nm in fp.get(co, []) if "(2015.06)" in nm and not nm.startswith("[")]
            if f15:
                st = call_xbrl(co, sorted(f15)[0][0], "11012", 2015, "06", "c_vs_original")
                b16 = (books[co].get("2016_11012") or {})
                inc = b16.get("inc") or {}
                st["compare"] = {"book_fs": b16.get("fs"), "c_rev_prev_q": (inc.get("rev") or {}).get("prev_q"),
                                 "c_op_prev_q": (inc.get("op") or {}).get("prev_q"), "c_from": b16.get("rcept_no")}
                r["steps"].append(st)
            # ④ 정정 전 원본 (2016~2019 B 보고서 하나)
            fixed = []
            for k, rec in sorted(books[co].items()):
                if rec.get("none") or not ("2016" <= k[:4] <= "2019"):
                    continue
                y, code = k.split("_"); mm = {v: kk for kk, v in CODE.items()}[code]
                ors = [rcp for rcp, _, nm in fp.get(co, []) if "(%s.%s)" % (y, mm) in nm and not nm.startswith("[")]
                if ors and rec.get("rcept_no") not in ors:
                    fixed.append((k, sorted(ors)[0], int(y), mm, code, rec))
            if fixed:
                k, rcp, y, mm, code, rec = fixed[0]
                st = call_xbrl(co, rcp, code, y, mm, "restore_original")
                inc = rec.get("inc") or {}
                st["compare"] = {"book_key": k, "book_rcept": rec.get("rcept_no"), "book_fs": rec.get("fs"),
                                 "b_rev_q": (inc.get("rev") or {}).get("q"), "b_op_q": (inc.get("op") or {}).get("q")}
                r["steps"].append(st)
            else:
                r["steps"].append({"purpose": "restore_original", "ok": False, "why": "no_B_report_2016_2019"})
    except Budget.Exceeded:
        res["_stopped"] = "call cap %d reached" % cap
    summ = Counter()
    for rec in log:
        summ[rec["purpose"] + (":ok" if rec.get("ok") else ":fail")] += 1
        if rec.get("parsed"): summ[rec["purpose"] + ":parsed"] += 1
    (O / "xbrl_probe.json").write_text(json.dumps({
        "run_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "seed": SEED, "cap": cap, "calls": budget.calls, "risk": risk, "random": rnd, "summary": dict(summ),
        "companies": res}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("XBRL 표본 시험: 호출 %d/%d, %s" % (budget.calls, cap, dict(summ)))
