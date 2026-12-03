"""정정 원본 XBRL 복원 대상 목록과 비용 대비 효과 (HND-EFR-M1-RD-003 §5). DART 호출 없음 — 이미 받은 원장으로만 계산한다.

무엇을 세는가
  · 복원 단위 = 보고서 접수번호. 가진 값이 정정본(B)에서 왔고 그 보고기간의 원본 접수번호가 따로 있을 때,
    원본 접수번호 하나를 fnlttXbrl 로 한 번 받으면 된다 (4분기는 사업보고서 + 3분기 보고서 두 건).
  · 중복 제거 = 접수번호 기준. 이미 받아 둔 XBRL 원본(xbrl_probe.json 의 성공 건)은 비용 0 으로 쓴다.
  · 효과 = 그 접수번호들이 '그 시점에 값이 있었다'고 가정(상한)했을 때 Dataset S(입력·정답 모두 U·C·R 제외) 행이 얼마나 늘어나는가.
    복원값이 정정본과 같다는 가정이 아니라, 원본 공시일에 값이 있었다는 가정만 둔다. 실제 값은 호출해서 받아봐야 안다.
  · 회사별 묶음: 그 회사의 전체 복원 후보로 효과를 구한 뒤, 효과가 줄지 않는 한 접수번호를 하나씩 빼서 최소 집합(극소, 최소 보장 아님)으로 만든다.
예측·오차는 계산하지 않는다 (행 수만).
"""
import csv, gzip, json
from collections import Counter, defaultdict
from pathlib import Path
import diagnostics as D

O = D.O
CODE = {1: "11013", 2: "11012", 3: "11014", 4: "11011"}
MODELS = (("Lite", 1), ("Standard", 2))          # RD-003: Lite·Standard 가 주 후보. Full 은 확장 후보라 제외
KIND = {1: "1분기", 2: "반기", 3: "3분기", 4: "사업"}


def rpub(rcp):
    return "%s-%s-%s" % (rcp[:4], rcp[4:6], rcp[6:8]) if rcp and len(rcp) >= 8 else None


def held_xbrl():
    d = json.loads((O / "xbrl_probe.json").read_text(encoding="utf-8"))
    got = set()
    for c in d["companies"].values():
        for st in c.get("steps", []):
            if st.get("ok") and st.get("parsed") and st.get("rcept_no"):
                got.add(st["rcept_no"])
    return got


def components(book, fp, co, i):
    """단위(분기 인덱스 i)를 이루는 보고서들: [(pe, 가진 접수번호, 원본 접수번호, 가진 공시일, 원본 공시일)]"""
    y, q = i // 4, i % 4 + 1
    out = []
    for qq in ((3, 4) if q == 4 else (q,)):
        r = book.get("%d_%s" % (y, CODE[qq]))
        if not r or r.get("none"):
            continue
        pe = "%d%02d" % (y, D.QEND[qq][0])
        f = fp.get((co, pe)) or {}
        out.append((pe, r.get("rcept_no") or "", f.get("orig_rcp") or "", rpub(r.get("rcept_no") or ""), f.get("orig")))
    return out


def counterfactual(s, book, fp, co, restored):
    """restored: 복원됐다고 보는 원본 접수번호 집합 → 값이 있었던 날(공시일)을 원본 공시일로 당긴 series"""
    s2 = {}
    for i, r in s.items():
        comps = components(book, fp, co, i)
        pubs, allb, anyb = [], True, False
        for pe, held, orig, hp, op in comps:
            if orig and held != orig:
                anyb = True
                if orig in restored and op:
                    pubs.append(op); continue
                allb = False
            pubs.append(hp)
        if anyb and r.get("vs") == "B" and pubs and all(pubs):
            r = dict(r, pub=max(pubs), vs="A1" if allb else "B")
        s2[i] = r
    return s2


def s_rows(S, ks, K):
    """Dataset S 행: 입력·정답 판 등급이 U·C·R 아님. 키 (구간, h, 회사, 기점)"""
    _, kept, _ = D.evaluate(S, ks, K)
    return {(r[0], r[1], r[3], r[4]) for r in kept if r[7] not in ("U", "C", "R") and r[8] not in ("U", "C", "R")}


def gain_of(co, s2, ks):
    return {mn: s_rows({co: s2}, ks, K) for mn, K in MODELS}


def main(job=None):
    fp = D.filings()
    ks = json.loads((O / "ksic_ledger.json").read_text(encoding="utf-8"))["rows"]
    books = {p.name[:-8]: json.loads(gzip.decompress(p.read_bytes())) for p in sorted((O / "fshist").glob("*.json.gz"))}
    S = {co: D.series(b, co, fp) for co, b in books.items()}
    have = held_xbrl()

    receipts = {}                    # 접수번호 → (회사, 보고기간, 종류)  (전체 복원 후보, 중복 제거)
    per_co = defaultdict(set)
    n_units = Counter()
    for co, s in S.items():
        for i, r in s.items():
            if r.get("vs") != "B":
                continue
            for pe, held, orig, hp, op in components(books[co], fp, co, i):
                if orig and held != orig and op and hp and op < hp:
                    receipts[orig] = (co, pe, KIND[int(pe[4:]) // 3])
                    per_co[co].add(orig)
            n_units[str(i // 4)] += 1
    all_req = sum(1 for _ in receipts)
    reuse = [x for x in receipts if x in have]

    bundles = []
    for co in sorted(per_co):
        base = gain_of(co, S[co], ks)
        full = gain_of(co, counterfactual(S[co], books[co], fp, co, per_co[co]), ks)
        if all(len(full[m]) == len(base[m]) for m, _ in MODELS):
            continue
        R = set(per_co[co])
        tot = lambda g: sum(len(g[m]) for m, _ in MODELS)
        target = tot(full)
        # 효과가 줄지 않는 한 하나씩 뺀다. 이미 가진 건(비용 0)은 마지막까지 남긴다
        for rc in sorted(R, key=lambda x: (x in have, x)):
            if rc in have:
                continue
            g = gain_of(co, counterfactual(S[co], books[co], fp, co, R - {rc}), ks)
            if tot(g) >= target:
                R = R - {rc}
        g = gain_of(co, counterfactual(S[co], books[co], fp, co, R), ks)
        new = {m: g[m] - base[m] for m, _ in MODELS}
        calls = sorted(x for x in R if x not in have)
        row = {"회사": co, "필요 접수번호 수": len(R), "이미 보유(재사용)": len(R) - len(calls), "신규 호출 수": len(calls),
               "접수번호": " ".join(sorted(R))}
        for m, _ in MODELS:
            for w in ("개발", "보정", "시험"):
                row["%s 증가 행 %s" % (m, w)] = sum(1 for k in new[m] if k[0] == w)
            row["%s 증가 행 합" % m] = len(new[m])
            row["%s 새로 생기는 기업" % m] = int(len(new[m]) > 0 and not any(k[2] == co for k in base[m]))
        row["증가 행 합(Lite+Standard)"] = sum(len(new[m]) for m, _ in MODELS)
        row["행당 호출"] = round(len(calls) / row["증가 행 합(Lite+Standard)"], 3) if calls else 0
        bundles.append(row)

    bundles.sort(key=lambda r: (r["행당 호출"], -r["증가 행 합(Lite+Standard)"], r["회사"]))
    cum, curve, seen = 0, [], set()
    for b in bundles:
        for rc in b["접수번호"].split():
            seen.add(rc)
    sel = []
    c_calls, c_rows = 0, Counter()
    for b in bundles:
        c_calls += b["신규 호출 수"]
        c_rows["rows"] += b["증가 행 합(Lite+Standard)"]
        for m, _ in MODELS:
            c_rows[m] += b["%s 증가 행 합" % m]
            c_rows[m + "_co"] += b["%s 새로 생기는 기업" % m]
        b["누적 호출"] = c_calls
        b["누적 증가 행(Lite+Standard)"] = c_rows["rows"]
    marks = [100, 300, 500, 840]
    for mk in marks + [None]:
        pick = [b for b in bundles if mk is None or b["누적 호출"] <= mk]
        curve.append({"호출 상한": mk or "전부(최소 집합)", "묶음 수": len(pick), "신규 호출": sum(b["신규 호출 수"] for b in pick),
                      "Lite 증가 행": sum(b["Lite 증가 행 합"] for b in pick), "Standard 증가 행": sum(b["Standard 증가 행 합"] for b in pick),
                      "Lite 새 기업": sum(b["Lite 새로 생기는 기업"] for b in pick), "Standard 새 기업": sum(b["Standard 새로 생기는 기업"] for b in pick),
                      "개발 행(L+S)": sum(b["Lite 증가 행 개발"] + b["Standard 증가 행 개발"] for b in pick),
                      "보정 행(L+S)": sum(b["Lite 증가 행 보정"] + b["Standard 증가 행 보정"] for b in pick),
                      "시험 행(L+S)": sum(b["Lite 증가 행 시험"] + b["Standard 증가 행 시험"] for b in pick)})

    fields = list(bundles[0]) if bundles else []
    with open(O / "M1_XBRL_RESTORE_TARGETS.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader(); w.writerows(bundles)
    need_rc = {rc for b in bundles for rc in b["접수번호"].split()}
    with open(O / "M1_XBRL_RESTORE_RECEIPTS.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["접수번호", "회사", "보고기간", "종류", "이미 보유", "최소 집합에 포함"])
        for rc, (co, pe, kd) in sorted(receipts.items(), key=lambda kv: (kv[1][0], kv[1][1])):
            w.writerow([rc, co, pe, kd, int(rc in have), int(rc in need_rc)])
    by_year = Counter(pe[:4] for rc, (co, pe, kd) in receipts.items())
    summ = {"정정본(B) 보고서에서 원본 접수번호가 따로 있는 단위 수(분기 단위, 회사×분기)": sum(n_units.values()),
            "원본 접수번호(중복 제거) 전체": all_req, "그중 이미 보유한 XBRL 원본": len(reuse),
            "원본 접수번호 전체 신규 호출(보유 제외)": all_req - len(reuse), "연도별 원본 접수번호(전체 후보)": dict(sorted(by_year.items())),
            "효과가 있는 회사 묶음": len(bundles), "최소 집합 신규 호출 합": sum(b["신규 호출 수"] for b in bundles),
            "최소 집합 접수번호(재사용 포함)": len(need_rc), "누적 곡선(행당 호출 낮은 순)": curve,
            "가정": "복원값이 원본 공시일에 있었다고만 가정한 상한. 실제 값 추출·정합성은 호출 후에야 앎. 최소 집합은 극소 집합(탐욕 제거)이라 최소 보장 아님. 효과는 Lite·Standard Dataset S 행(공시본), 행끼리 겹침"}
    (O / "xbrl_restore_plan.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summ.items() if k != "가정"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
