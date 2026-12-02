"""M1 v0.3.0 재설계 R1 — 재무 이력 길이별(Lite·Standard·Full) 적격 표본 측정. 예측값·오차는 계산하지 않는다.

변형(variant)
  공시본        : 각 분기 값은 그 분기 자신의 보고서에서만 (기존 진단과 같음)
  공시본+비교값  : 자기 보고서가 없는 분기(대표적으로 API 에 없는 2015년 1~3분기, 상장 전 분기)를
                  다음 해 같은 분기 보고서의 '전기' 비교 열(frmtrm_q / frmtrm_add)로 채운다. DART 호출 없음.
                  · 사용 가능 시점 = 그 비교값이 실린 보고서의 접수일 (원래 분기 공시일이 아님 → 원본 날짜 부여 금지 원칙 유지)
                  · 판 등급 C (비교 재작성값일 수 있음 — 원래 공시값과 다를 수 있다)
                  · 회계범위·통화는 비교값이 실린 보고서 것. 4분기 = 연간 − 3분기 누적은 범위·통화가 같을 때만
모형 K = 입력 조건의 같은 계절 TTM 로그 성장률 개수. Lite 1(연속 8분기) · Standard 2(12분기) · Full 3(16분기)
출력: research/m1/out/M1_HISTORY_COVERAGE.csv, M1_HISTORY_OVERLAP.csv, history_study.json
"""
import csv, json
from collections import Counter, defaultdict
from pathlib import Path
O = Path("research/m1/out")
REP_Q = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}
MODELS = (("Lite", 1), ("Standard", 2), ("Full", 3))


def _pub(rcp):
    return "%s-%s-%s" % (rcp[:4], rcp[4:6], rcp[6:8]) if rcp and len(rcp) >= 8 else None


def _val(r, field, col):
    inc = (r or {}).get("inc")
    if not inc:
        return None, "NO_EXTRACT"
    if inc["status"] == "quarantine":
        return None, "QUARANTINE"
    v = (inc.get(field) or {}).get(col)
    return v, None if v is not None else "NO_" + field.upper()


def with_comparatives(book, s, mark_jumps):
    """s(공시본 시계열)의 빈 분기를 다음 해 보고서의 전기 비교값으로 채운 새 시계열. 이미 있는 분기는 건드리지 않는다"""
    s = {k: dict(v) for k, v in s.items()}
    years = sorted({int(k[:4]) for k in book})
    for y in years:
        for code, q in REP_Q.items():
            i = y * 4 + q - 1
            if i in s and not (s[i]["rev"] is None and s[i]["bad"] in ("NO_Q3", "NO_REV", "NO_OP", "NO_EXTRACT")):
                continue                       # 쓸 수 있는 공시본 값은 그대로 (4분기가 3분기 보고서 없어 비었으면 비교값으로)
            nxt = book.get("%d_%s" % (y + 1, code))
            if not nxt or nxt.get("none"):
                continue
            bad = None
            if q < 4:
                rv, b1 = _val(nxt, "rev", "prev_q")
                if rv is None and q == 1:
                    rv, b1 = _val(nxt, "rev", "prev_cum")
                op, b2 = _val(nxt, "op", "prev_q")
                if op is None and q == 1:
                    op, b2 = _val(nxt, "op", "prev_cum")
                bad = b1 or b2
                pub, fs, cur = _pub(nxt.get("rcept_no")), nxt.get("fs"), nxt.get("cur")
                srcs = [[nxt.get("rcept_no"), pub, "prev_q"]]
            else:
                # 연간(y) − 3분기 누적(y). 누적은 (y+1) 3분기 보고서의 전기 누적, 연간은 (y+1) 사업보고서의 전기
                q3n = book.get("%d_11014" % (y + 1))
                if not q3n or q3n.get("none"):
                    continue
                ar, b1 = _val(nxt, "rev", "prev"); ao, b2 = _val(nxt, "op", "prev")
                cr, b3 = _val(q3n, "rev", "prev_cum"); co_, b4 = _val(q3n, "op", "prev_cum")
                bad = b1 or b2 or b3 or b4
                if nxt.get("fs") != q3n.get("fs") or nxt.get("cur") != q3n.get("cur"):
                    bad = "Q4_SCOPE_OR_CUR_MISMATCH"
                rv = ar - cr if not bad else None
                op = ao - co_ if not bad else None
                pub = max(x for x in (_pub(nxt.get("rcept_no")), _pub(q3n.get("rcept_no"))) if x)
                fs, cur = nxt.get("fs"), nxt.get("cur")
                srcs = [[nxt.get("rcept_no"), _pub(nxt.get("rcept_no")), "prev(FY)"], [q3n.get("rcept_no"), _pub(q3n.get("rcept_no")), "prev_cum(9M)"]]
            if bad:
                rv = op = None
            s[i] = {"rev": rv, "op": op, "pub": pub, "orig_pub": pub, "fix": False, "fs": fs, "cur": cur,
                    "vs": "C", "src": nxt.get("rcept_no"), "srcs": srcs, "bad": bad, "cmp": True}
    return mark_jumps(s)


def run(books, fp, ks, evaluate, series, policy=None, tag=""):
    policy = dict(__import__("diagnostics").POLICY, **(policy or {}))
    import diagnostics as D
    base = {co: series(b, co, fp) for co, b in books.items()}
    cmpv = {co: with_comparatives(books[co], s, D.mark_jumps) for co, s in base.items()}
    variants = {"공시본": base, "공시본+비교값": cmpv,
                # 크기 가늠용 가정 (실제 표본 아님): 정정본 값(B)의 원본이 XBRL 로 복원돼 원본 공시일에 쓸 수 있었다면.
                # 원본 값이 정정본과 같다고 가정하는 것이 아니라 '그 시점에 값이 있었다'만 가정 → 행 수 상한
                "가정:원본복원+비교값": {co: {i: (dict(r, pub=r["orig_pub"], vs="R") if r.get("vs") == "B" and r.get("orig_pub")
                                                   and r["orig_pub"] < (r["pub"] or "9") else r) for i, r in s.items()}
                                     for co, s in cmpv.items()}}
    # 원본 복원 비용: 정정본(B)에서 온 보고서 수 = 원본 XBRL 요청 수 (보고서당 1회, 연도별)
    need = Counter()
    for co, b in books.items():
        for k, r in b.items():
            if r.get("none"):
                continue
            y, code = k.split("_")
            pe = y + {"11013": "03", "11012": "06", "11014": "09", "11011": "12"}[code]
            f = fp.get((co, pe)) or {}
            if f.get("orig_rcp") and r.get("rcept_no") != f["orig_rcp"]:
                need[y] += 1
    filled = Counter(); by_year = defaultdict(Counter)       # R11: 연도별 시도·성공·실패 사유
    for co, s in variants["공시본+비교값"].items():
        for i, r in s.items():
            if r.get("cmp"):
                ok = r["rev"] is not None and r["op"] is not None
                filled["usable" if ok else (r["bad"] or "incomplete")] += 1
                by_year[str(i // 4)]["attempt"] += 1
                by_year[str(i // 4)]["success" if ok else "fail:" + (r["bad"] or "incomplete")] += 1
    cov, ovl, sets, detail = [], [], {}, {}
    for vn, S in variants.items():
        for mn, K in MODELS:
            out, kept, drops = evaluate(S, ks, K, policy)
            keep = {(r[0], r[1], r[3], r[4]): r for r in kept}
            sets[(vn, mn)] = keep
            for (name, h) in [(w, h) for w in ("개발", "보정", "시험") for h in (1, 2)]:
                rs = [r for k, r in keep.items() if k[0] == name and k[1] == h]
                lv = Counter(r[7] for r in rs); alv = Counter(r[8] for r in rs)
                strict = [r for r in rs if r[7] not in ("U", "C", "R") and r[8] not in ("U", "C", "R")]   # R08: 입력·정답 모두
                origins = sorted({r[4] for r in rs})
                dr = Counter()
                for k, c in drops.items():
                    if k[0] == name and k[1] == h:
                        dr.update(c)
                cov.append({"변형": vn, "모형": mn, "성장률 개수 K": K, "구간": name, "h": h,
                            "채점 가능 행": len(rs), "엄격(U 제외) 행": len(rs) - lv["U"],
                            "엄격(U·C 제외) 행": len(rs) - lv["U"] - lv["C"] - lv["R"],
                            "Dataset S(입력·정답 모두 U·C·R 제외) 행": len(strict), "Dataset S 기업 수": len({r[3] for r in strict}),
                            "정답 판 A2/A2R/B/C/R/U": "/".join(str(alv[g]) for g in ("A2", "A2R", "B", "C", "R", "U")),
                            "입력 판 A2/A2R/B/C/R/U": "/".join(str(lv[g]) for g in ("A2", "A2R", "B", "C", "R", "U")),
                            "기업 수": len({r[3] for r in rs}), "서로 다른 기점 분기": len(origins),
                            "비중첩 시간 블록": len({o // (4 * h) for o in origins}),
                            "업종(KSIC 대분류) 수": len({r[2] for r in rs}),
                            "탈락 사유 상위": "; ".join("%s %d" % kv for kv in dr.most_common(6))})
    # 모형 간 포함 관계 (같은 변형 안)
    for vn in variants:
        L, St, F = (set(sets[(vn, m)]) for m, _ in MODELS)
        for (name, h) in [(w, h) for w in ("개발", "보정", "시험") for h in (1, 2)]:
            f = lambda X: {k for k in X if k[0] == name and k[1] == h}
            l, st, fu = f(L), f(St), f(F)
            ovl.append({"변형": vn, "구간": name, "h": h, "Lite": len(l), "Standard": len(st), "Full": len(fu),
                        "세 모형 공통(=Full∩)": len(l & st & fu), "Lite 에만": len(l - st), "Standard 에만(Full 아님)": len(st - fu),
                        "Full 인데 Lite 아님(포함관계 위반)": len(fu - l), "Standard 인데 Lite 아님": len(st - l),
                        "Lite 에만 있는 기업 수": len({k[2] for k in l - st}),
                        "공통 표본 기업 수": len({k[2] for k in l & st & fu})})
    # PIT 불변식 재검사 (evaluate 와 따로): 채점 가능 행마다 입력 분기 전부 공개일 < 기점 다음날, 정답 마지막 공개일 ≤ 구간 마감,
    # 입력·정답 회계범위 하나, 통화 KRW 하나
    import datetime as dt
    cutoff = {w[0]: w[3] for w in D.WINDOWS}
    pit = Counter()
    for (vn, mn), keep in sets.items():
        K = dict(MODELS)[mn]; S = variants[vn]
        for k, r in keep.items():
            name, h, sec, co, oi, q, tq, lv, alv = r
            nxt = D.qdate(oi) if not policy.get("same_day") else (dt.date.fromisoformat(D.qdate(oi)) + dt.timedelta(days=1)).isoformat()
            inq = [q - j for j in range(4 * (K + 1))]
            ans = [tq - j for j in range(4)]
            s_ = S[co]
            pit["checked"] += 1
            if any(s_[i]["pub"] is None or s_[i]["pub"] >= nxt for i in inq):
                pit["input_after_origin"] += 1
            if max(s_[i]["pub"] for i in ans) > cutoff[name]:
                pit["answer_after_cutoff"] += 1
            if len({s_[i]["fs"] for i in inq + ans}) > 1:
                pit["scope_mixed"] += 1
            if {s_[i]["cur"] for i in inq + ans} != {"KRW"}:
                pit["non_krw"] += 1
            if any(s_[i]["rev"] is None or s_[i]["op"] is None for i in inq + ans):
                pit["missing_value"] += 1
            if tq <= q:
                pit["target_not_future"] += 1
    # 보정↔시험 목표기간 중첩 검사 (같은 회사·같은 h). 기존 진단의 정답 마감일이 막고 있는지 확인
    leak = Counter()
    for (vn, mn), keep in sets.items():
        tgt = defaultdict(set)
        for k, r in keep.items():
            if k[0] == "시험":
                tgt[(k[2], k[1])].update(range(r[6] - 3, r[6] + 1))
        for k, r in keep.items():
            if k[0] == "보정" and set(range(r[6] - 3, r[6] + 1)) & tgt[(k[2], k[1])]:
                leak[(vn, mn)] += 1
    with open(O / ("M1_HISTORY_COVERAGE%s.csv" % tag), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cov[0])); w.writeheader(); w.writerows(cov)
    with open(O / ("M1_HISTORY_OVERLAP%s.csv" % tag), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(ovl[0])); w.writeheader(); w.writerows(ovl)
    summ = {"policy": policy, "firms": len(books), "comparative_fill": dict(filled),
            "comparative_fill_by_year": {y: dict(c) for y, c in sorted(by_year.items())}, "restore_xbrl_requests_by_year": dict(sorted(need.items())), "pit_invariants": dict(pit),
            "calib_test_target_overlap_rows": {"%s|%s" % k: v for k, v in leak.items()} or "0 (모든 변형·모형)",
            "coverage": cov, "overlap": ovl}
    (O / ("history_study%s.json" % tag)).write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    print(tag or "기본", "이력 연구: 비교값 채움", dict(filled), "보정↔시험 목표 중첩", dict(leak) or 0, "PIT 재검사", dict(pit))
    return summ
