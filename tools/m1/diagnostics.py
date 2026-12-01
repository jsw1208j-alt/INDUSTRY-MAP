"""M1 표본 진단표 (명세 §07). 예측·오차는 계산하지 않는다 — 행 수와 탈락 사유만.
입력: research/m1/out/fshist/*.json.gz (보고서별 재무), filings_periodic.json (최초 공시일·정정), ksic_ledger.json
규칙
  · 분기 독립값: 1분기·반기·3분기 보고서의 3개월 값, 4분기 = 사업보고서 연간 − 3분기 누적
  · 시점 t(분기 말)에 쓸 수 있는 분기 = 그 보고서의 최초 공시일 < t (날짜만 있으므로 당일은 모름)
  · TTM = 연속 4개 독립 분기 합. 매출 > 0
  · 이력 = 같은 계절 TTM 로그 성장률 최소 3개 (q-4, q-8, q-12 TTM 존재)
  · 정답 = q+4h TTM, 마지막 분기 최초 공시일 ≤ 구간 정답 마감일
  · 판(version) 등급: 입력 4분기·이력·정답 보고서 중 하나라도 [기재정정] 이 있으면 B, 없으면 A2 후보
    (A1 = 원본 XBRL 직접 확인은 아직 0)
  · 연결/별도: 기간 안에서 섞이면 SCOPE_MISMATCH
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
REV = ("IS|ifrs-full_Revenue", "CIS|ifrs-full_Revenue")
OP = ("IS|dart_OperatingIncomeLoss", "CIS|dart_OperatingIncomeLoss")


def qidx(y, q):
    return y * 4 + q - 1


def qdate(i):
    y, q = divmod(i, 4)
    m, d = QEND[q + 1]
    return dt.date(y, m, d).isoformat()


def pick(std, keys, col):
    for k in keys:
        v = std.get(k)
        if v and v[col] is not None:
            return v[col]
    return None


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
        std = r["std"]
        pe = "%d%02d" % (y, QEND[q][0])
        f = fp.get((co, pe)) or {}
        if q < 4:
            rv, op = pick(std, REV, 0), pick(std, OP, 0)
        else:
            q3 = rep.get((y, 3))
            fy_r, fy_o = pick(std, REV, 0), pick(std, OP, 0)
            c_r = pick(q3["std"], REV, 2) if q3 else None
            c_o = pick(q3["std"], OP, 2) if q3 else None
            rv = fy_r - c_r if fy_r is not None and c_r is not None else None
            op = fy_o - c_o if fy_o is not None and c_o is not None else None
            if q3:   # 4분기 독립값은 3분기 보고서에도 기댄다
                pe3 = "%d09" % y
                f3 = fp.get((co, pe3)) or {}
                f = dict(f, fix=list(f.get("fix") or []) + list(f3.get("fix") or []))
        out[qidx(y, q)] = {"rev": rv, "op": op, "pub": f.get("orig"), "fix": bool(f.get("fix")),
                           "fs": r.get("fs"), "rcp_is_orig": r.get("rcept_no") == f.get("orig_rcp")}
    return out


def ttm_at(s, q, known=None):
    rows = [s.get(q - k) for k in range(4)]
    if any(r is None or r["rev"] is None or r["op"] is None for r in rows):
        return None, "MISSING_TTM"
    if known and any(r["pub"] is None or r["pub"] >= known for r in rows):
        return None, "PIT_UNKNOWN" if any(r["pub"] is None for r in rows) else "NOT_YET_PUBLIC"
    if len({r["fs"] for r in rows}) > 1:
        return None, "SCOPE_MISMATCH"
    rev = sum(r["rev"] for r in rows)
    if rev <= 0:
        return None, "NONPOSITIVE_REVENUE"
    return {"rev": rev, "op": sum(r["op"] for r in rows), "fix": any(r["fix"] for r in rows),
            "last_pub": max(r["pub"] for r in rows if r["pub"])}, None


def main(job=None):
    fp = filings()
    ks = json.loads((O / "ksic_ledger.json").read_text(encoding="utf-8"))["rows"]
    books = {}
    for p in sorted((O / "fshist").glob("*.json.gz")):
        books[p.name[:-8]] = json.loads(gzip.decompress(p.read_bytes()))
    S = {co: series(b, co, fp) for co, b in books.items()}
    rows, drops, origins_used = [], defaultdict(Counter), defaultdict(set)
    agg = defaultdict(lambda: Counter())
    firms = defaultdict(set)
    for name, (y0, q0), (y1, q1), cutoff in WINDOWS:
        for oi in range(qidx(y0, q0), qidx(y1, q1) + 1):
            asof = qdate(oi)                       # 분기 말 23:59 — 그날 공시는 쓰지 않는다 (pub < asof 다음날 의미로 <=? 보수적으로 <)
            nxt = (dt.date.fromisoformat(asof) + dt.timedelta(days=1)).isoformat()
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
                    hist = [ttm_at(s, q - 4 * k, nxt)[0] for k in (1, 2, 3)]
                    if any(x is None for x in hist):
                        drops[key]["HISTORY_SHORT"] += 1; continue
                    agg[key]["input_ok"] += 1
                    t1, why = ttm_at(s, q + 4 * h)
                    if not t1 or t1["last_pub"] > cutoff:
                        drops[key]["RIGHT_CENSORED" if (not t1 and why == "MISSING_TTM") or (t1 and t1["last_pub"] > cutoff) else why] += 1
                        continue
                    agg[key]["answer_ok"] += 1
                    level = "B" if (t0["fix"] or any(x["fix"] for x in hist) or t1["fix"]) else "A2"
                    agg[key]["A2" if level == "A2" else "B"] += 1
                    rows.append((name, h, sec, co, oi, q, q + 4 * h, level))
                    firms[key].add(co); origins_used[key].add(oi)
    # 개발·보정 목표기간 중첩 제거: 같은 회사·같은 h 에서 보정 행의 목표 TTM 4분기가 개발 행 목표와 겹치면 보정 행 제거
    dev_targets = defaultdict(set)
    for name, h, sec, co, oi, q, tq, lv in rows:
        if name == "개발":
            dev_targets[(co, h)].update(range(tq - 3, tq + 1))
    scorable = defaultdict(set)
    final = Counter(); final_firms = defaultdict(set)
    for r in rows:
        name, h, sec, co, oi, q, tq, lv = r
        key = (name, h, sec)
        if name == "보정" and set(range(tq - 3, tq + 1)) & dev_targets[(co, h)]:
            drops[key]["PURGED_OVERLAP"] += 1; continue
        final[key] += 1; final_firms[key].add(co); scorable[key].add(oi)
    out = []
    keys = sorted(set(agg) | set(drops), key=lambda k: (["개발", "보정", "시험"].index(k[0]), k[1], k[2]))
    for k in keys:
        a = agg[k]
        orig = sorted(scorable[k])
        blocks = len({o // (4 * k[1]) for o in orig}) if orig else 0
        out.append({"구간": k[0], "h": k[1], "업종(KSIC 대분류)": k[2], "기점 행(현존 기업)": a["origin_rows"],
                    "PIT 재현 가능": a["pit_ok"], "입력상 예측 가능": a["input_ok"], "정답 공개 완료": a["answer_ok"],
                    "중첩 제거 후 채점 가능": final[k], "채점 가능 기업 수": len(final_firms[k]),
                    "A2 후보 행": a["A2"], "B 행": a["B"], "서로 다른 기점 분기": len(orig),
                    "비중첩 시간 블록(진단)": blocks,
                    "탈락 사유": "; ".join("%s %d" % kv for kv in drops[k].most_common())})
    with open(O / "M1_DATA_DIAGNOSTICS.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
    (O / "diagnostics_summary.json").write_text(json.dumps({"firms_with_data": len(S), "rows": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("진단 행", len(out), "회사", len(S))


if __name__ == "__main__":
    main()
