"""M1 표본 진단표 (명세 §07). 예측·오차는 계산하지 않는다 — 행 수와 탈락 사유만.
입력: research/m1/out/fshist/*.json.gz (보고서별 재무), filings_periodic.json (최초 공시일·정정), ksic_ledger.json
규칙
  · 분기 독립값: 1분기·반기·3분기 보고서의 3개월 값, 4분기 = 사업보고서 연간 − 3분기 누적
  · 시점 t(분기 말)에 쓸 수 있는 분기 = 그 보고서의 최초 공시일 < t (날짜만 있으므로 당일은 모름)
  · TTM = 연속 4개 독립 분기 합. 매출 > 0
  · 이력 = 같은 계절 TTM 로그 성장률 최소 3개 (q-4, q-8, q-12 TTM 존재)
  · 정답 = q+4h TTM, 마지막 분기 최초 공시일 ≤ 구간 정답 마감일
  · 판(version) — 2026-12-01 연구소 P0 반영: 날짜만 원본 공시일로 바꾸지 않는다.
      source_receipt_no      = 값이 실제로 온 보고서 접수번호 (fshist rcept_no)
      source_published_at    = 그 접수번호의 공시일 (접수번호 앞 8자리)
      original_published_at  = 같은 보고기간 원본 보고서 공시일
      revision_published_at  = 같은 보고기간 [기재정정] 공시일들
      available_at           = source_published_at (가진 값이 실제로 공개된 날). 시점 t 에는 available_at < t 인 값만 쓴다
      vintage_status  A1 = 원본 XBRL 로 원본 값 직접 확인 (아직 0)
                      A2 = 값의 출처가 원본 접수번호이고 그 보고기간 정정 없음 (원천·재작성 추가 검증 전 '후보')
                      A2R = 값의 출처가 원본 접수번호이나 뒤에 [기재정정] 있음 (정정이 재무 수치를 바꾸지 않았는지 확인 필요)
                      B  = 값의 출처가 정정 접수번호 → 원본 값 모름. available_at 은 정정 공시일 (원본 날짜 부여 금지)
      시점 t 에 쓰는 값은 모두 available_at < t. API 는 최신 판만 주므로 available_at < t 이면 t 이후 판이 없다
      → 그 값이 곧 t 에 알려진 값 (B 라도 시점 정확). 정정이 t 이후면 t 의 원본 값을 몰라 RESTORE_NEEDED 로 뺀다
                      U  = 출처 접수번호가 공시 이력에 없음
  · 연결/별도: 기간 안에서 섞이면 SCOPE_MISMATCH, 입력·정답 사이에 바뀌면 SCOPE_SWITCH (대체·혼합 금지)
  · 손익 값은 tools/m1/extract.py (추출기 버전 xv) 결과만 쓴다. 격리(quarantine) 보고서는 QUARANTINE 으로 빼고 값은 그대로 둔다
  · 통화: 같은 TTM 안에서 바뀌면 CUR_SWITCH, 원화 아니면 CUR_NOT_KRW (현재 환율 환산 금지 — 기간 환율 체계 전까지 보류)
  · 단위 급변: 이웃 분기(같은 범위·통화) 매출 100배 이상 차이 → UNIT_JUMP 로 둘 다 빼고 원본 대조
  · 4분기 = 연간 − 3분기 누적은 같은 범위·같은 통화일 때만 (아니면 Q4_SCOPE_OR_CUR_MISMATCH)
"""
import csv, datetime as dt, gzip, json, re
from collections import Counter, defaultdict
from pathlib import Path
O = Path("research/m1/out")
REP_Q = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}
QEND = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
RX = re.compile(r"(사업보고서|반기보고서|분기보고서)\s*\((\d{4})\.(\d{2})\)")
WINDOWS = [("개발", (2018, 1), (2019, 4), "2022-03-31"), ("보정", (2020, 1), (2022, 4), "2023-03-31"),
           ("시험", (2023, 2), (2024, 4), "2026-12-01")]


def qidx(y, q):
    return y * 4 + q - 1


def qdate(i):
    y, q = divmod(i, 4)
    m, d = QEND[q + 1]
    return dt.date(y, m, d).isoformat()


def pick(r, field, col):
    """추출기(extract.income) 결과에서. col "q"=당기(3개월 또는 연간), "cum"=당기 누적. 격리된 보고서는 (None, 사유)"""
    inc = r.get("inc")
    if not inc:
        return None, "NO_EXTRACT"
    if inc["status"] == "quarantine":
        return None, "QUARANTINE"
    v = (inc.get(field) or {}).get(col)
    return v, (None if v is not None else "NO_" + field.upper())


def filings():
    h = json.loads((O / "filings_periodic.json").read_text(encoding="utf-8"))
    out = {}
    for co, rows in h.items():
        for rcp, d, nm in rows:
            m = RX.search(nm)
            if not m:
                continue
            e = out.setdefault((co, m.group(2) + m.group(3)), {"orig": None, "orig_rcp": None, "fix": []})
            iso = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
            if "기재정정" in nm:
                e["fix"].append(iso)
            elif not nm.startswith("["):
                if e["orig"] is None or iso < e["orig"]:
                    e["orig"], e["orig_rcp"] = iso, rcp
    return out


def series(book, co, fp):
    """{q index: {"rev","op","pub","fix","fs","rcp_is_orig"}}"""
    rep = {}
    for k, r in book.items():
        if r.get("none") or "std" not in r:
            continue
        y, code = k.split("_")
        rep[(int(y), REP_Q[code])] = r
    out = {}
    for (y, q), r in rep.items():
        pe = "%d%02d" % (y, QEND[q][0])
        f = fp.get((co, pe)) or {}
        bad = None
        cur = r.get("cur")
        if q < 4:
            (rv, b1), (op, b2) = pick(r, "rev", "q"), pick(r, "op", "q")
            bad = b1 or b2
        else:
            q3 = rep.get((y, 3))
            (fy_r, b1), (fy_o, b2) = pick(r, "rev", "q"), pick(r, "op", "q")
            (c_r, b3), (c_o, b4) = (pick(q3, "rev", "cum"), pick(q3, "op", "cum")) if q3 else ((None, "NO_Q3"), (None, "NO_Q3"))
            bad = b1 or b2 or b3 or b4
            if q3 and (q3.get("fs") != r.get("fs") or q3.get("cur") != cur):
                bad = "Q4_SCOPE_OR_CUR_MISMATCH"      # 연간 − 3분기 누적은 같은 회계범위·같은 통화일 때만
            rv = fy_r - c_r if not bad else None
            op = fy_o - c_o if not bad else None
            if q3:   # 4분기 독립값은 3분기 보고서에도 기댄다 (판 등급은 둘 중 나쁜 쪽, 공개일은 늦은 쪽 — 아래에서)
                pe3 = "%d09" % y
                f3 = fp.get((co, pe3)) or {}
                f = dict(f, fix=list(f.get("fix") or []) + list(f3.get("fix") or []))
                q3_rcp = q3.get("rcept_no") or ""
                q3_vs = "U" if not f3.get("orig_rcp") else ("B" if q3_rcp != f3["orig_rcp"] else ("A2R" if f3.get("fix") else "A2"))
                q3_pub = "%s-%s-%s" % (q3_rcp[:4], q3_rcp[4:6], q3_rcp[6:8]) if len(q3_rcp) >= 8 else None
            else:
                q3_vs, q3_pub = None, None
        if bad:
            rv = op = None
        rcp = r.get("rcept_no") or ""
        src_pub = "%s-%s-%s" % (rcp[:4], rcp[4:6], rcp[6:8]) if len(rcp) >= 8 else None
        if not f.get("orig_rcp"):
            vs = "U"
        elif rcp == f["orig_rcp"]:
            vs = "A2R" if f.get("fix") else "A2"
        else:
            vs = "B"
        if q == 4 and q3_vs:
            order = ["A1", "A2", "A2R", "B", "R", "C", "U"]
            vs = max(vs, q3_vs, key=order.index)
            src_pub = max(x for x in (src_pub, q3_pub) if x) if (src_pub or q3_pub) else None
        out[qidx(y, q)] = {"rev": rv, "op": op, "pub": src_pub, "orig_pub": f.get("orig"), "fix": bool(f.get("fix")),
                           "fs": r.get("fs"), "cur": cur, "vs": vs, "src": rcp, "bad": bad,
                           # 구성 원천 전부 (R09): 4분기는 사업보고서 + 3분기 보고서
                           "srcs": [[rcp, "%s-%s-%s" % (rcp[:4], rcp[4:6], rcp[6:8]) if len(rcp) >= 8 else None]]
                                   + ([[q3_rcp, q3_pub]] if q == 4 and q3_vs else [])}
    rest = restored()
    if rest:
        for (y, q), r in rep.items():
            i = qidx(y, q)
            if i in out:
                ov = orig_version(co, y, q, r, rep, fp, rest, out[i]["fs"])
                if ov:
                    out[i]["orig_v"] = ov
    return mark_jumps(out)


_REST = None


def restored():
    """1차 이후 복원 시험에서 받은 정정 전 원본 XBRL 값 (tools/m1/xbrl_restore.py → xbrl_restored.json). 없으면 {}"""
    global _REST
    if _REST is None:
        p = O / "xbrl_restored.json"
        _REST = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return _REST


def orig_version(co, y, q, r, rep, fp, rest, fs):
    """R15 판 저장: 정정본(B)을 이루는 보고서의 원본 값이 복원돼 있으면, 원본 공시일에 알려진 '원본 판'(A1)을 만든다.
    분기 독립값 규칙은 같다 (4분기 = 원본 연간 − 그때 알려진 3분기 누적, 같은 회계범위). 하나라도 빠지면 만들지 않는다"""
    parts, anyb = [], False
    for qq in ((3, 4) if q == 4 else (q,)):
        rr = rep.get((y, qq))
        if not rr:
            return None
        pe = "%d%02d" % (y, QEND[qq][0])
        f = fp.get((co, pe)) or {}
        held = rr.get("rcept_no") or ""
        if f.get("orig_rcp") and held != f["orig_rcp"]:
            x = rest.get("%s|%s" % (co, pe))
            if not x or x.get("hold") or x["rcept_no"] != f["orig_rcp"] or not f.get("orig"):
                return None
            v = (x["facts"] or {}).get(fs) or {}
            parts.append((qq, {"rev_q": v.get("rev_q"), "op_q": v.get("op_q"), "rev_cum": v.get("rev_cum"), "op_cum": v.get("op_cum")}, f["orig"]))
            anyb = True
        else:
            if rr.get("fs") != fs:
                return None
            (rq, _), (oq, _), (rc, _), (oc, _) = pick(rr, "rev", "q"), pick(rr, "op", "q"), pick(rr, "rev", "cum"), pick(rr, "op", "cum")
            parts.append((qq, {"rev_q": rq, "op_q": oq, "rev_cum": rc, "op_cum": oc}, "%s-%s-%s" % (held[:4], held[4:6], held[6:8]) if len(held) >= 8 else None))
    if not anyb:
        return None
    if q < 4:
        rev, op = parts[0][1]["rev_q"], parts[0][1]["op_q"]
        if rev is None and q == 1:
            rev, op = parts[0][1]["rev_cum"], parts[0][1]["op_cum"]
    else:
        q3, fy = parts[0][1], parts[1][1]
        if None in (fy["rev_q"], fy["op_q"], q3["rev_cum"], q3["op_cum"]):
            return None
        rev, op = fy["rev_q"] - q3["rev_cum"], fy["op_q"] - q3["op_cum"]
    pubs = [p_ for _, _, p_ in parts]
    if rev is None or op is None or not all(pubs) or (rev > 0 and op > rev):
        return None
    return {"rev": rev, "op": op, "pub": max(pubs), "vs": "A1"}


def mark_jumps(out):
    """단위·통화 급변: 같은 회계범위·같은 표시 통화인 이웃 분기 매출이 100배 이상 차이 → 둘 다 원본 대조 대상"""
    ks = sorted(out)
    for a, b in zip(ks, ks[1:]):
        x, y_ = out[a], out[b]
        if b == a + 1 and x["rev"] and y_["rev"] and x["rev"] > 0 and y_["rev"] > 0 and x["fs"] == y_["fs"] and x["cur"] == y_["cur"]:
            if max(x["rev"], y_["rev"]) / min(x["rev"], y_["rev"]) >= 100:
                for z in (x, y_):
                    z["bad"], z["rev"], z["op"] = "UNIT_JUMP", None, None
    return out


def ttm_at(s, q, known=None):
    rows = [s.get(q - k) for k in range(4)]
    if any(r is None for r in rows):
        return None, "MISSING_TTM"
    if known:   # 가진 값(정정본)이 t 이후에 나왔고 원본 판이 t 전에 나왔으면 원본 판을 쓴다 (as-of, R15)
        rows = [dict(r, rev=r["orig_v"]["rev"], op=r["orig_v"]["op"], pub=r["orig_v"]["pub"], vs="A1", bad=None, fix=True)
                if r.get("orig_v") and (r["pub"] is None or r["pub"] >= known) and r["orig_v"]["pub"] < known else r for r in rows]
    for r in rows:      # 격리·단위 급변·4분기 계산 불가는 사유를 그대로 (결측과 구분)
        if r["bad"] in ("QUARANTINE", "UNIT_JUMP", "Q4_SCOPE_OR_CUR_MISMATCH"):
            return None, r["bad"]
    if any(r["rev"] is None or r["op"] is None for r in rows):
        return None, "MISSING_TTM"
    if known and any(r["pub"] is None or r["pub"] >= known for r in rows):
        if any(r["pub"] is None for r in rows):
            return None, "PIT_UNKNOWN"
        # 원본은 t 전에 나왔지만 가진 값(정정본)은 t 이후 → 그때 알려진 원본 값이 없다. XBRL 원본 복원(A1) 대상
        if all((r["orig_pub"] or "9") < known for r in rows):
            return None, "RESTORE_NEEDED"
        return None, "NOT_YET_PUBLIC"
    if len({r["fs"] for r in rows}) > 1:
        return None, "SCOPE_MISMATCH"
    curs = {r["cur"] for r in rows}
    if len(curs) > 1:
        return None, "CUR_SWITCH"                 # 표시 통화가 바뀐 구간: 현재 환율 환산 금지 → 보류
    if curs != {"KRW"}:
        return None, "CUR_NOT_KRW"                # 원화 아닌 표시 통화: 기간 환율 체계 전까지 보류
    rev = sum(r["rev"] for r in rows)
    if rev <= 0:
        return None, "NONPOSITIVE_REVENUE"
    order = ["A1", "A2", "A2R", "B", "R", "C", "U"]
    return {"rev": rev, "op": sum(r["op"] for r in rows), "fix": any(r["fix"] for r in rows),
            "vs": max((r["vs"] for r in rows), key=order.index), "fs": rows[0]["fs"],
            "last_pub": max(r["pub"] for r in rows if r["pub"])}, None


POLICY = {"same_day": False, "target": "origin", "purge": "calendar"}   # RD-003 §2: 기본 = 예측 기준일 기준 h년


def evaluate(S, ks, K=3, policy=None):
    """K = 입력 조건의 같은 계절 TTM 성장률 개수 (Lite 1 · Standard 2 · Full 3). 예측·오차는 계산하지 않는다
    policy (HND-EFR-M1-RD-002 반영)
      same_day False : 기점 당일 공시는 쓰지 않는다 (공시일 < 기점일). True 면 당일 포함 (R12 민감도)
      target  "data"   : 목표 = 기점에 가진 최신 재무분기 q + 4h  (최근 재무보고기간 기준 h년)
              "origin" : 목표 = 기점 분기 oi + 4h                  (실제 예측 시점 기준 h년, R10)
      purge   "calendar": 모형·회사와 무관한 달력 엠바고 — 보정 행의 목표 TTM 이 개발 구간에서 나올 수 있는
                          가장 늦은 목표(개발 마지막 기점 + 4h)와 겹치면 제거 (C1·RD-002 공통 중첩 제거)
              "firm"    : 예전 방식(그 모형의 개발 행 기준, 회사별) — 비교용"""
    pol = dict(POLICY, **(policy or {}))
    rows, drops, origins_used = [], defaultdict(Counter), defaultdict(set)
    agg = defaultdict(lambda: Counter())
    firms = defaultdict(set)
    ready = defaultdict(dict)         # (기점, h) → {회사: 입력 판 등급} 그 시점 입력이 갖춰진 회사들 (동료 후보)
    for name, (y0, q0), (y1, q1), cutoff in WINDOWS:
        for oi in range(qidx(y0, q0), qidx(y1, q1) + 1):
            asof = qdate(oi)                       # 기점 = 분기 말일. 기본 정책: 그날 공시는 쓰지 않는다 (pub < asof)
            nxt = (dt.date.fromisoformat(asof) + dt.timedelta(days=1)).isoformat() if pol["same_day"] else asof   # 공시일 < nxt
            for co, s in S.items():
                sec = (ks.get(co) or {}).get("section") or "?"
                if not (ks.get(co) or {}).get("dec_fy", True):
                    for h in (1, 2):
                        drops[(name, h, sec)]["NON_DEC_FY"] += 1
                    continue
                avail = [q for q, r in s.items() if q <= oi and r["pub"] and r["pub"] < nxt]
                if not avail:
                    for h in (1, 2):
                        drops[(name, h, sec)]["NO_FILING_YET"] += 1
                    continue
                q = max(avail)
                for h in (1, 2):
                    key = (name, h, sec)
                    agg[key]["origin_rows"] += 1
                    t0, why = ttm_at(s, q, nxt)
                    if not t0:
                        drops[key][why] += 1; continue
                    agg[key]["pit_ok"] += 1
                    hr = [ttm_at(s, q - 4 * k, nxt) for k in range(1, K + 1)]
                    hist = [x for x, _ in hr]
                    if any(x is None for x in hist):
                        bad = [w for x, w in hr if x is None]
                        # 이력 탈락 사유를 나눠 센다: 정정본이라 그때 값 모름(RESTORE_NEEDED) / 아직 공개 전 / 결측 등
                        why_h = next((w for w in ("RESTORE_NEEDED", "NOT_YET_PUBLIC", "PIT_UNKNOWN", "QUARANTINE", "UNIT_JUMP",
                                                  "Q4_SCOPE_OR_CUR_MISMATCH", "SCOPE_MISMATCH", "CUR_SWITCH", "CUR_NOT_KRW",
                                                  "NONPOSITIVE_REVENUE") if w in bad), "SHORT")
                        drops[key]["HISTORY_" + why_h] += 1; continue
                    if len({t0["fs"]} | {x["fs"] for x in hist}) > 1:
                        drops[key]["HISTORY_SCOPE_SWITCH"] += 1; continue   # R18: 입력 TTM 들 사이 연결↔별도 전환 → 성장률이 가짜
                    agg[key]["input_ok"] += 1
                    order = ["A1", "A2", "A2R", "B", "R", "C", "U"]
                    level = max([t0["vs"]] + [x["vs"] for x in hist], key=order.index)   # 입력의 판 등급
                    ready[(oi, h)][co] = level          # 동료 후보: 그 시점 입력이 갖춰진 회사 (정답 여부는 쓰지 않음, R14)
                    tq = q + 4 * h if pol["target"] == "data" else oi + 4 * h
                    t1, why = ttm_at(s, tq)
                    if not t1 or t1["last_pub"] > cutoff:
                        drops[key]["RIGHT_CENSORED" if (not t1 and why == "MISSING_TTM") or (t1 and t1["last_pub"] > cutoff) else why] += 1
                        continue
                    if len({t0["fs"], t1["fs"]} | {x["fs"] for x in hist}) > 1:
                        drops[key]["SCOPE_SWITCH"] += 1; continue          # 연결↔별도 바뀐 구간은 성장률이 가짜 — 분리
                    agg[key]["answer_ok"] += 1
                    agg[key]["in_" + level] += 1
                    agg[key]["ans_" + t1["vs"]] += 1          # 정답 판 등급은 따로 (R08)

                    rows.append((name, h, sec, co, oi, q, tq, level, t1["vs"]))
                    firms[key].add(co); origins_used[key].add(oi)
    # 개발·보정 목표기간 중첩 제거: 같은 회사·같은 h 에서 보정 행의 목표 TTM 4분기가 개발 행 목표와 겹치면 보정 행 제거
    dev_targets = defaultdict(set)
    dev_last = {h: max(qidx(*w[2]) for w in WINDOWS if w[0] == "개발") + 4 * h for h in (1, 2)}   # 달력 엠바고 경계
    if pol["purge"] == "calendar_cross_h":
        # R17: 1년·2년이 계수를 공유하면 개발의 2년 목표도 보정 1년 행에 새어 들 수 있다 → 두 h 중 늦은 경계로
        dev_last = {h: max(dev_last.values()) for h in dev_last}
    for name, h, sec, co, oi, q, tq, lv, alv in rows:
        if name == "개발":
            dev_targets[(co, h)].update(range(tq - 3, tq + 1))
    scorable = defaultdict(set)
    final = Counter(); final_firms = defaultdict(set)
    kept = []
    for r in rows:
        name, h, sec, co, oi, q, tq, lv, alv = r
        key = (name, h, sec)
        if name == "보정":
            hit = (tq - 3 <= dev_last[h]) if pol["purge"] in ("calendar", "calendar_cross_h") else bool(set(range(tq - 3, tq + 1)) & dev_targets[(co, h)])
            if hit:
                drops[key]["PURGED_OVERLAP"] += 1; continue
        kept.append(r)
        final[key] += 1; final_firms[key].add(co); scorable[key].add(oi)
    # 시점별 동료 수 (본인 제외, 그 시점 입력이 갖춰진 회사만): ksic2 ≥10 → 아니면 대분류 ≥10 → 아니면 전체
    peer_lv = defaultdict(Counter)
    for name, h, sec, co, oi, q, tq, lv, alv in kept:
        k2 = (ks.get(co) or {}).get("ksic2")
        # 동료 적격 (R14·R18): 자기 제외 · 그 기점에 K개 성장률 입력이 시점·범위·통화 정합하게 갖춰짐(ready) ·
        # 엄격 판 · 금융업(KSIC K) 제외 · 비12월 결산은 ready 에 들어오지 않음. 정답 확보 여부는 쓰지 않는다
        pool = {c for c, g in ready[(oi, h)].items() if c != co and g not in ("U", "C", "R")
                and (ks.get(c) or {}).get("section") != "K"}
        n2 = sum(1 for c in pool if (ks.get(c) or {}).get("ksic2") == k2)
        ns = sum(1 for c in pool if (ks.get(c) or {}).get("section") == sec)
        peer_lv[(name, h, sec)]["ksic2" if n2 >= 10 else "section" if ns >= 10 else "all"] += 1
    out = []
    keys = sorted(set(agg) | set(drops), key=lambda k: (["개발", "보정", "시험"].index(k[0]), k[1], k[2]))
    for k in keys:
        a = agg[k]
        orig = sorted(scorable[k])
        blocks = len({o // (4 * k[1]) for o in orig}) if orig else 0
        out.append({"구간": k[0], "h": k[1], "업종(KSIC 대분류)": k[2], "기점 행(현존 기업)": a["origin_rows"],
                    "PIT 재현 가능": a["pit_ok"], "입력상 예측 가능": a["input_ok"], "정답 공개 완료": a["answer_ok"],
                    "중첩 제거 후 채점 가능": final[k], "채점 가능 기업 수": len(final_firms[k]),
                    "입력 판 A2": a["in_A2"], "입력 판 A2R": a["in_A2R"], "입력 판 B": a["in_B"], "입력 판 U": a["in_U"],
                    "정답 판 A2/A2R/B/U": "%d/%d/%d/%d" % (a["ans_A2"], a["ans_A2R"], a["ans_B"], a["ans_U"]),
                    "입력·정답 연결/별도 바뀜": a["scope_switch"], "서로 다른 기점 분기": len(orig),
                    "비중첩 시간 블록(진단)": blocks,
                    "동료 수준 ksic2/대분류/전체": "%d/%d/%d" % (peer_lv[k]["ksic2"], peer_lv[k]["section"], peer_lv[k]["all"]),
                    "탈락 사유": "; ".join("%s %d" % kv for kv in drops[k].most_common())})
    return out, kept, drops


def main(job=None):
    job = job or {}
    fp = filings()
    ks = json.loads((O / "ksic_ledger.json").read_text(encoding="utf-8"))["rows"]
    books = {}
    for p in sorted((O / "fshist").glob("*.json.gz")):
        books[p.name[:-8]] = json.loads(gzip.decompress(p.read_bytes()))
    S = {co: series(b, co, fp) for co, b in books.items()}
    out, rows, _ = evaluate(S, ks, 3)
    with open(O / "M1_DATA_DIAGNOSTICS.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    (O / "diagnostics_summary.json").write_text(json.dumps({"firms_with_data": len(S), "rows": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("진단 행", len(out), "회사", len(S))
    import history_study
    base = history_study.run(books, fp, ks, evaluate, series)
    # 정책 민감도 (R10 목표 정의 · R12 기점 당일 · C1 중첩 제거 방식): 표 수만 비교, 기본 산출물은 위 하나
    sens = {"기본(origin·당일제외·달력)": base}
    for tag, pol in (("_target_data", {"target": "data"}), ("_same_day", {"same_day": True}), ("_purge_firm", {"purge": "firm"}), ("_purge_cross_h", {"purge": "calendar_cross_h"})):
        sens[tag] = history_study.run(books, fp, ks, evaluate, series, pol, tag)
    pick = lambda sm: {"%s|%s|%s|h%d" % (r["변형"], r["모형"], r["구간"], r["h"]): [r["채점 가능 행"], r["Dataset S(입력·정답 모두 U·C·R 제외) 행"]]
                       for r in sm["coverage"]}
    (O / "history_policy_sensitivity.json").write_text(json.dumps({k: {"policy": v["policy"], "rows_[all,S]": pick(v)} for k, v in sens.items()},
                                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    for tag in ("_target_data", "_same_day", "_purge_firm", "_purge_cross_h"):
        for f in ("M1_HISTORY_COVERAGE%s.csv", "M1_HISTORY_OVERLAP%s.csv", "history_study%s.json"):
            (O / (f % tag)).unlink(missing_ok=True)     # 민감도는 위 요약 하나로만 남긴다


if __name__ == "__main__":
    main()
