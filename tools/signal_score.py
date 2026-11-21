"""'아직 조용한 연결 종목'을 미리 정한 규칙으로 스스로 채점한다 → data/signal_score.json

규칙은 config/score_rules.json 의 signal (결과를 보기 전에 고정. 바꾸면 version 을 올린다).
  - 기록(data/quiet_hist.json)에 남은 날 D 의 후보마다, D 다음 거래일 종가에서 사서 5·20·60거래일 뒤 판다고 보고
    지수 대비 초과 수익률을 방향에 맞춰 잰다(호재면 그대로, 악재면 부호를 뒤집음). 화면에 나온 뒤 실제로 살 수 있었던
    가장 이른 값에 가깝게 잡아, 기록 전날 종가에서 재는 것보다 결과가 부풀지 않게 한다.
  - 같은 종목·같은 방향은 dedupe_days 거래일에 한 번만 센다. 같은 소식이 며칠 이어져 같은 표본이 여러 번 세지지 않게.
  - 묶음: quiet(조용함) · against(반대로 가는 중 — 떨어지는 칼) · other(이미 움직임·기사에 나옴·시끄러움).
    'quiet 가 other 보다 나은가'가 이 기능이 쓸모 있는지의 질문이다.
  - 평균·맞힌 비율·95% 구간·판정(표본 부족/플러스/마이너스/구별 안 됨)을 남긴다. 판정이 '플러스'로 3개월 넘게
    유지되어야 홈 화면에 다시 올린다 (그 전에는 '시험 중' 화면에서만 보인다).

replay: 기록이 쌓이기 전 날들을 지금 규칙으로 다시 계산해 본 것 (그날까지의 사실·주가만 씀. 다만 계약 무게·
고객사 파일은 지금 것이고 그날의 '시끄러움'은 남아 있지 않아 빼고 계산한다). 규칙을 보고 만든 계산이라
판정에는 쓰지 않고 참고로만 보인다.

  python tools/signal_score.py
"""
import bisect
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead as L  # noqa: E402
import quiet_log as Q  # noqa: E402
import stats as S  # noqa: E402
import weights as W  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data/signal_score.json"
PX = ROOT / "data/prices"


class Prices:
    """종목·지수 종가 파일을 필요할 때 읽는다"""

    def __init__(self, root=PX, index=None, loader=None):
        self.root, self.cache = Path(root), {}
        self.index = index if index is not None else (W.load(self.root / "index.json", {}) or {})
        self.loader = loader

    def series(self, key):
        if key not in self.cache:
            d = self.loader(key) if self.loader else W.load(self.root / "c" / (key + ".json"), None)
            self.cache[key] = (d.get("d") or [], d.get("c") or []) if d else ([], [])
        return self.cache[key]

    def bench_of(self, cid):
        b = ((self.index.get("cos") or {}).get(cid) or {}).get("b")
        if not b:
            d, _ = self.series(cid)
            raw = self.loader(cid) if self.loader else W.load(self.root / "c" / (cid + ".json"), None)
            b = (raw or {}).get("b")
        return b

    def fwd(self, cid, day, h):
        """day 다음 거래일 종가에서 h 거래일 뒤까지 지수 대비 초과 수익률(%p). 아직 그날이 안 왔으면 None"""
        d, c = self.series(cid)
        e = bisect.bisect_right(d, day)
        if e >= len(d) or e + h >= len(d) or not c[e]:
            return None
        ret = (c[e + h] / c[e] - 1) * 100
        b = self.bench_of(cid)
        bd, bc = self.series("_" + b) if b else ([], [])
        i0, i1 = bisect.bisect_right(bd, d[e]) - 1, bisect.bisect_right(bd, d[e + h]) - 1
        if i0 < 0 or i1 < 0 or not bc[i0]:
            return None
        return ret - (bc[i1] / bc[i0] - 1) * 100

    def entry_idx(self, cid, day):
        d, _ = self.series(cid)
        return bisect.bisect_right(d, day)

    def at(self, cid, day):
        """day 까지의 종가로 만든 r5·r20·r60 (지난날 다시 계산용)"""
        d, c = self.series(cid)
        i = bisect.bisect_right(d, day) - 1
        if i < 0:
            return None
        out = {"c": c[i], "b": self.bench_of(cid)}
        for k, n in (("r5", 5), ("r20", 20), ("r60", 60)):
            out[k] = round((c[i] / c[i - n] - 1) * 100, 2) if i - n >= 0 and c[i - n] else None
        return out


def group_of(row):
    if row.get("quiet"):
        return "quiet"
    why = row.get("why") or []
    if "nopx" in why:
        return None
    return "against" if "against" in why else "other"


def score(days, px, rules):
    """days: {D: {rows: [...]}} → 묶음별 수익률 목록과 아직 날이 안 찬 개수"""
    hs, dd = rules.get("horizons") or [5, 20, 60], int(rules.get("dedupe_days") or 20)
    vals = {g: {h: [] for h in hs} for g in ("quiet", "against", "other")}
    pending = {g: {h: 0 for h in hs} for g in vals}
    last, samples = {}, {g: 0 for g in vals}
    for day in sorted(days):
        for row in (days[day] or {}).get("rows") or []:
            g = group_of(row)
            if not g or row.get("dir") not in ("up", "down"):
                continue
            key = (g, row["co"], row["dir"])
            e = px.entry_idx(row["co"], day)
            if key in last and e - last[key] < dd:
                continue
            last[key] = e
            samples[g] += 1
            sg = 1 if row["dir"] == "up" else -1
            for h in hs:
                x = px.fwd(row["co"], day, h)
                if x is None:
                    pending[g][h] += 1
                else:
                    vals[g][h].append(sg * x)
    return vals, pending, samples


def report(vals, pending, samples, rules):
    hs, mn = rules.get("horizons") or [5, 20, 60], int(rules.get("min_n") or 30)
    out = {}
    for g in vals:
        out[g] = {"samples": samples[g]}
        for h in hs:
            out[g]["h%d" % h] = dict(S.summary(vals[g][h], mn), pending=pending[g][h])
    diff = {}
    for h in hs:
        d, lo, hi = S.diff_ci(vals["quiet"][h], vals["other"][h])
        n = min(len(vals["quiet"][h]), len(vals["other"][h]))
        diff["h%d" % h] = {"d": S.r(d), "ci": [S.r(lo), S.r(hi)] if lo is not None else None,
                           "verdict": S.verdict(n, lo, hi, mn)}
    out["diff"] = diff
    return out


def replay(facts, graph, companies, wt, cu, px, days, qrule, rules=None):
    """지난날들을 그날까지의 사실·주가로 다시 골라 본다 → {D: {rows}}"""
    out = {}
    ids = set(companies) | set((graph.get("names") or {}))
    for day in days:
        fs = [f for f in facts if Q.f_key(f) and Q.f_key(f) <= day]
        snap = {"cos": {}, "bench": {}}
        for i in ids:
            a = px.at(i, day)
            if a and a.get("b"):
                snap["cos"][i] = a
                if a["b"] not in snap["bench"]:
                    snap["bench"][a["b"]] = px.at("_" + a["b"], day) or {}
        out[day] = {"rows": Q.compute(fs, graph, companies, snap, {}, wt, cu, day, rules=rules, qrule=qrule)}
    return out


def main(argv):
    cfg = W.load(ROOT / "config/score_rules.json", {}) or {}
    rules, q = cfg.get("signal") or {}, cfg.get("quiet") or {}
    hist = W.load(ROOT / "data/quiet_hist.json", {}) or {}
    px = Prices()
    # 고정한 날 뒤, 지금 규칙(v)으로 기록된 날만 '실전' 채점에 쓴다. 그 전 기록은 따로 보인다
    def is_live(d, v):
        return d >= (cfg.get("fixed") or "") and (v or {}).get("v", 1) >= int(cfg.get("version") or 1)
    live = {d: v for d, v in (hist.get("days") or {}).items() if is_live(d, v)}
    old = {d: v for d, v in (hist.get("days") or {}).items() if not is_live(d, v)}
    res = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "version": cfg.get("version"), "fixed": cfg.get("fixed"), "rules": rules,
           "live": dict(report(*score(live, px, rules), rules), days=len(live)),
           "before": dict(report(*score(old, px, rules), rules), days=len(old))}
    if "--no-replay" not in argv:
        month = W.load(ROOT / "data/digest_month.json", {}) or {}
        digest = W.load(ROOT / "data/digest.json", {}) or {}
        facts = [dict(f, _chain=ch) for ch, f in L.fact_list(month, digest)]
        graph = W.load(ROOT / "data/graph.json", {}) or {}
        cos = W.load(ROOT / "config/companies.json", {}) or {}
        wt, cu = W.load(ROOT / "data/weights.json", {}) or {}, W.load(ROOT / "data/customers.json", {}) or {}
        bd, _ = px.series("_KOSPI")
        first = min([Q.f_key(f) for f in facts if Q.f_key(f)] or [""])
        lim = (dt.date.today() - dt.timedelta(days=60)).isoformat()
        days = [d for d in bd if d >= max(first, lim)]
        v2 = (q.get("move_5d", 3.0), q.get("against_20d", 10.0), q.get("against_60d", 20.0))
        v1 = (q.get("move_5d", 3.0), float("inf"), float("inf"), float("inf"))     # 예전 규칙: 같은 방향 움직임만 봄
        res["replay"] = {"note": "지난날을 지금 규칙으로 다시 계산 (참고용 — 판정에 쓰지 않음)", "days": len(days),
                         "v2": report(*score(replay(facts, graph, cos, wt, cu, px, days, v2), px, rules), rules),
                         "v1": report(*score(replay(facts, graph, cos, wt, cu, px, days, v1), px, rules), rules)}
    W.save(OUT, res)
    lv = res["live"]["quiet"]["h%d" % rules.get("main", 20)]
    print("조용한 종목 채점: 고정 뒤 %d일 · 표본 %d · %s" % (res["live"]["days"], res["live"]["quiet"]["samples"], lv["verdict"]))
    if "replay" in res:
        for k in ("v1", "v2"):
            r5 = res["replay"][k]["quiet"]["h5"]
            o5 = res["replay"][k]["other"]["h5"]
            a5 = res["replay"][k]["against"]["h5"]
            print("  다시 계산 %s 5일: 조용함 n=%d 평균 %s 맞힘 %s%% | 반대로 감 n=%d 평균 %s | 나머지 n=%d 평균 %s" % (
                k, r5["n"], r5["mean"], r5["hit"], a5["n"], a5["mean"], o5["n"], o5["mean"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
