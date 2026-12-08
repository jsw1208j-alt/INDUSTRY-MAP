"""M1 표본 행렬 산정 — E01 엄격 규칙 × 1·2년 전망 × 개발·보정·독립시험 (HEF-D01 G5A-REAUDIT-FIX-001 의무 8).

HND-EFR-M1-E01-002 독립검증 스크립트(e01_002_windows.py, 값 비계산)를 확장한 것이다. 연구소 코드(tools/m1)는 수정하지 않는다.
  구간 (연구소 명세 v0.2.0 §07 제안 동결안):  개발 기점 2018Q1~2019Q4 / 보정 기점 2020Q1~2022Q4 (정답 공개 <= 2023-03-31) / 독립시험 기점 2023Q2~2024Q4 (정답 공개 <= 2026-12-01)
  규칙:   A 현행(보유판 최신, 개발 마감 2022-03-31)  /  B E01 엄격(최초 완결 공개 <= 2019-12-31, 최초판 값 보유, 보정은 개발 정답 공개 +90일 embargo, 두 h 합집합 중첩 제거)
  독립시험은 성적을 보지 않는다. 시험 구간은 입력 쪽 적격(기점 TTM·범위·W8)과 정답 4분기의 공개 여부·날짜만 센다(정답 값은 읽지 않음).
  행 단위 기록(records.csv)을 남겨 호출 쪽이 장부 규칙 적용 전후를 행 단위로 비교하고, 제외가 기점 시점에 알 수 있던 것인지 분류한다.
값·회귀·성능을 계산하지 않는다. DART 호출 없음.
usage: python e01_matrix.py <industry-map checkout> <out dir>
"""
import sys, os, json, gzip, csv, datetime as dt
from collections import Counter, defaultdict
from pathlib import Path

IM = Path(sys.argv[1]).resolve(); OUT = Path(sys.argv[2]).resolve(); OUT.mkdir(parents=True, exist_ok=True)
os.chdir(IM); sys.path.insert(0, str(IM / "tools/m1"))
import diagnostics as D

VALUE_CUTOFF = D.qidx(2022, 4)
CAL_DEADLINE = "2023-03-31"
TEST_DEADLINE = "2026-12-01"
TEST_FIRST, TEST_LAST = D.qidx(2023, 2), D.qidx(2024, 4)
fp = D.filings()
ks = json.loads((D.O / "ksic_ledger.json").read_text(encoding="utf-8"))["rows"]
books = {p.name[:-8]: json.loads(gzip.decompress(p.read_bytes())) for p in sorted((D.O / "fshist").glob("*.json.gz"))}
S = {co: D.series(b, co, fp) for co, b in books.items()}
GEN = {co for co in S if (ks.get(co) or {}).get("dec_fy", True) and (ks.get(co) or {}).get("section") != "K"}


def qn(i):
    y, q = divmod(i, 4); return f"{y}Q{q+1}"


def iso(d): return d.isoformat()


def add_days(s, n): return iso(dt.date.fromisoformat(s) + dt.timedelta(days=n))


# ---- 기업×기점×h 원장 (값 미저장) ----
REC = []   # dict per firm-origin-h
for oi in list(range(D.qidx(2018, 1), D.qidx(2022, 4) + 1)) + list(range(TEST_FIRST, TEST_LAST + 1)):
    asof = D.qdate(oi)
    for co in sorted(GEN):
        s = S[co]
        avail = [q for q, r in s.items() if q <= oi and r["pub"] and r["pub"] < asof]
        if not avail:
            continue
        q = max(avail)
        t0, why = D.ttm_at(s, q, asof)
        if not t0:
            continue
        ext = 0
        for j in (1, 2):
            tj, _ = D.ttm_at(s, q - 4 * j, asof)
            if not tj or tj["fs"] != t0["fs"]:
                break
            ext += 1
        if ext < 1:            # 주 표본 W8
            continue
        for h in (1, 2):
            tq = oi + 4 * h
            is_test = oi >= TEST_FIRST
            if not is_test and tq > VALUE_CUTOFF:
                continue            # 정답 값 판정 범위 밖 (개발·보정은 2022Q4 까지만 값을 읽는다)
            rows = [s.get(tq - k) for k in range(4)]
            if any(r is None or not r["pub"] for r in rows):
                continue
            if is_test:
                # 독립시험: 정답 값은 읽지 않는다. 정답 4분기가 모두 공개됐는지(날짜)만 본다.
                if max(r["pub"] for r in rows) > TEST_DEADLINE:
                    continue
            else:
                t1, w = D.ttm_at(s, tq)
                if not t1 or t1["fs"] != t0["fs"]:
                    continue
            pub_latest = max(r["pub"] for r in rows)                       # 보유 판이 모두 공개된 날
            firsts = [r.get("orig_pub") for r in rows]
            pub_first = max(firsts) if all(firsts) else None               # 원공시 기준 최초 완결일
            b_unknown = any(r["vs"] in ("B", "U") and not r.get("orig_v") for r in rows)  # 최초판 값 미보유
            REC.append(dict(co=co, oi=oi, h=h, tq=tq, q=q, w12=ext >= 2, pub_latest=pub_latest, pub_first=pub_first,
                            first_value_known=not b_unknown, sec=(ks.get(co) or {}).get("section"), test=is_test))


def blocks_runs(qs, L):
    """연속 기점 run별 floor(T_run/L) 합 (연구소 VALIDATION_PROTOCOL 정의)."""
    runs, prev = [], None
    for x in sorted(set(qs)):
        if prev is None or x != prev + 1: runs.append(0)
        runs[-1] += 1; prev = x
    return sum(n // L for n in runs)


def describe(rows, h):
    o = sorted({r["oi"] for r in rows})
    per = Counter(r["oi"] for r in rows)
    return dict(rows=len(rows), firms=len({r["co"] for r in rows}), origins=len(o),
                first=qn(o[0]) if o else "", last=qn(o[-1]) if o else "",
                K_runs=blocks_runs(o, 4 * h), K_bins=len({x // (4 * h) for x in o}),
                min_firms_per_origin=min(per.values()) if per else 0,
                w12_rows=sum(r["w12"] for r in rows))


def dev_rows(deadline, first_rule):
    out = []
    for r in REC:
        if r["test"] or not (D.qidx(2018, 1) <= r["oi"] <= D.qidx(2019, 4)):
            continue
        if first_rule:      # E01 정답 규칙: 최초 완결 공개일 기준 + 최초판 값 보유
            if r["pub_first"] is None or r["pub_first"] > deadline or not r["first_value_known"]:
                continue
            if D.qdate(r["tq"]) > deadline:
                continue
        else:               # 기존 M1: 마감일까지 공개된 최신판
            if r["pub_latest"] > deadline:
                continue
        out.append(r)
    return out


def cal_rows(dev, embargo_from=None, purge="none"):
    """보정: 기점 2020Q1~2022Q4, 정답(보유판) 공개 <= 2023-03-31.
    embargo_from: 개발에서 실제 사용한 정답의 마지막 공개일. 기점 >= 그날+90일.
    purge: 'per_h' 같은 h의 개발 목표와 달력 중첩 제거(기존 진단), 'cross_h' 두 h 합집합(R17 계수 공유), 'none'."""
    dev_last = {h: max([r["tq"] for r in dev if r["h"] == h], default=-1) for h in (1, 2)}
    cross = max(dev_last.values())
    out, lost = [], Counter()
    for r in REC:
        if r["test"] or not (D.qidx(2020, 1) <= r["oi"] <= D.qidx(2022, 4)) or r["pub_latest"] > CAL_DEADLINE:
            continue
        if embargo_from and D.qdate(r["oi"]) < add_days(embargo_from, 90):
            lost[("embargo", r["h"])] += 1; continue
        lim = dev_last[r["h"]] if purge == "per_h" else cross if purge == "cross_h" else -1
        if lim >= 0 and r["tq"] - 3 <= lim:
            lost[(purge, r["h"])] += 1; continue
        out.append(r)
    return out, lost


report = []
RECORDS = []
def emit(option, role, h, rows, note=""):
    sel = [r for r in rows if r["h"] == h]
    d = describe(sel, h)
    report.append(dict(option=option, role=role, h=h, **d, note=note))
    RECORDS.extend((option, role, h, r["co"], r["oi"], r["q"], r["tq"]) for r in sel)


def test_rows(cal_last_pub, first_rule):
    """독립시험: 기점 2023Q2~2024Q4, 보정에서 쓴 정답의 마지막 공개일 +90일 embargo, 정답 공개 <= 2026-12-01.
    first_rule(B): 최초 완결 공개일이 있고 최초판 값 보유."""
    out = []
    for r in REC:
        if not r["test"] or D.qdate(r["oi"]) < add_days(cal_last_pub, 90):
            continue
        if first_rule and (r["pub_first"] is None or not r["first_value_known"]):
            continue
        out.append(r)
    return out


# A. 현행 M1 (개발 마감 2022-03-31, 보유판 최신) — 보정은 두 h 합집합 중첩 제거 + 90일 embargo(E01 규칙)
devA = dev_rows("2022-03-31", first_rule=False)
lastA = max(r["pub_latest"] for r in devA)
calA, lostA = cal_rows(devA, lastA, "cross_h")
testA = test_rows(max([r["pub_latest"] for r in calA], default=CAL_DEADLINE), False)
# B. E01 엄격 (목표 끝·최초 완결 공개 <= 2019-12-31, 최초판 값 보유)
devB = dev_rows("2019-12-31", first_rule=True)
lastB = max([r["pub_first"] for r in devB], default="2019-12-31")
calB, lostB = cal_rows(devB, lastB, "cross_h")
testB = test_rows(max([r["pub_latest"] for r in calB], default=CAL_DEADLINE), True)
for h in (1, 2):
    for opt, dv, cl, ts, lo in (("A 현행(보유판 최신)", devA, calA, testA, lostA), ("B E01 엄격", devB, calB, testB, lostB)):
        emit(opt, "개발", h, dv)
        emit(opt, "보정", h, cl, "; ".join(f"{k[0]}h{k[1]} {v}" for k, v in sorted(lo.items())))
        emit(opt, "독립시험(정답 값 미열람)", h, ts, "정답 공개 날짜만 확인")

with open(OUT / "matrix_options.csv", "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.DictWriter(fh, fieldnames=list(report[0])); w.writeheader(); w.writerows(report)
with open(OUT / "records.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh); w.writerow(["option", "role", "h", "slug", "oi", "q", "tq"]); w.writerows(RECORDS)
(OUT / "matrix_meta.json").write_text(json.dumps(dict(
    general_firms=len(GEN), ledger_rows=len(REC), devA_last_answer_pub=lastA, devB_last_answer_pub=lastB,
    test_origins=f"{qn(TEST_FIRST)}..{qn(TEST_LAST)}", test_deadline=TEST_DEADLINE, value_cutoff=qn(VALUE_CUTOFF)), ensure_ascii=False, indent=1), encoding="utf-8")
for r in report:
    print(f"{r['option'][:22]:22s} {r['role'][:14]:14s} h{r['h']} rows={r['rows']:5d} firms={r['firms']:3d} "
          f"orig={r['origins']:2d} {r['first']}-{r['last']} K_runs={r['K_runs']} K_bins={r['K_bins']} minF={r['min_firms_per_origin']} W12={r['w12_rows']} {r['note']}")
