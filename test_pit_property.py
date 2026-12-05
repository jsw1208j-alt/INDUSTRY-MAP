"""무작위 미래 정보 주입 시험 · 정상 계산 가능성 · 결측 방어 (CEO 승인 HEF-T01-PLN-001 §2 조건 5·6, §4)

합성 세계(회사 재무 판본·주식 수 이력·가격 기준 원장·시점 가격 원장·구성 판본 원장·그래프)를 시드로 만들고,
무작위 기준일 t 에서 제품 함수의 결과를 잰 뒤, t 이후 정보만 무작위로 덧붙이고 다시 잰다.

  불변 (미래 주입): fin_ledger.as_of (public·operational·evidence) · pit_shares.basis 의 적격성·사유·시가총액
                    (미래 조정은 원천이 과거 수정주가도 같이 바꾸므로 '수정주가 × N×F' 로 비교) · Graph(as_of) 선·묶음
  복원은 다름 (조건 5): 과거 원본 복원(change='restore')은 public 을 바꿀 수 있고 operational 은 못 바꾼다
  정상 계산 (조건 6): 원천이 덮인 경우 값이 실제로 나온다 (모든 것이 보류면 시험 실패)
  결측 방어: 필드를 무작위로 지워도 예외 없이 보류 사유를 돌려주고, 0·중립값으로 대신 채우지 않는다

  TRIALS 회 (기본 1200). 환경변수 PIT_TRIALS 로 바꿀 수 있다.
"""
import copy
import datetime as dt
import json
import os
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import cfg_ledger as CFG  # noqa: E402
import fin_ledger as FL  # noqa: E402
import pit_shares as PS  # noqa: E402
import spreadrules as SR  # noqa: E402

TRIALS = int(os.environ.get("PIT_TRIALS", "1200"))
START = dt.date(2023, 1, 2)


def day(n):
    return (START + dt.timedelta(days=n)).isoformat()


def qlabel(i):
    y, q = divmod(i, 4)
    return "%dQ%02d" % (q + 1, (23 + y) % 100)


class World:
    """합성 세계 하나 (회사 x 하나 + 그래프 a..f)"""

    def __init__(self, rnd):
        self.rnd = rnd
        self.fin = {"schema": FL.SCHEMA, "cos": {}}
        # 분기 재무: 공시일 ~45일 뒤, 일부는 식별자 없음, 일부는 정정
        for i in range(10):
            f = day(90 * i + 45 + rnd.randint(0, 10))
            row = {"p": qlabel(i), "f": f, "rev": float(rnd.randint(100, 200)), "ni": float(rnd.randint(1, 30))}
            if rnd.random() < 0.8:
                row["src"] = ["dart:%s%06d" % (f.replace("-", ""), i)]
            FL.record(self.fin, "x", {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [row]},
                      day(90 * i + 45 + rnd.choice((0, 0, 0, 5, 30))))
            if rnd.random() < 0.2:                                      # 같은 접수일로 값만 바뀜 (나중에 봄)
                r2 = dict(row, ni=row["ni"] + 1)
                FL.record(self.fin, "x", {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [r2]}, day(90 * i + 120))
        # 주식 수 이력 (분기 보고서)
        self.shares = []
        n = 1_000_000
        for i in range(10):
            n = int(n * rnd.choice((1, 1, 1, 1.01, 0.99)))
            self.shares.append({"t": day(90 * i + 45), "end": day(90 * i), "n": n, "issued": n, "src": "dart"})
        # 가격 기준 원장 + 수정주가
        m = rnd.choice((None, day(rnd.randint(0, 400)), day(0)))
        self.pb = {"monitored_since": {"x": m} if m else {}, "events": {"x": []}, "gaps": {"x": []}, "checked": {}}
        if m and rnd.random() < 0.3:
            g = rnd.randint(int(m[:4]) * 0 + 50, 800)
            self.pb["gaps"]["x"].append({"from": day(g - 20), "to": day(g), "why": "no_overlap"})
        for _ in range(rnd.randint(0, 2)):
            ex = rnd.randint(100, 800)
            self.pb["events"]["x"].append({"ex": day(ex), "k": rnd.choice((2.0, 1.008, 0.5)), "seen": day(ex + rnd.randint(0, 3))})
        self.raw = {day(i): 100.0 + rnd.random() for i in range(0, 900)}
        self.obs = {"cos": {"x": {}}}
        cs = day(rnd.randint(0, 300)) if rnd.random() < 0.8 else None       # 그 회차의 연속 감시 시작
        for d, c in self.raw.items():
            if rnd.random() < 0.6:
                e = {"c": c, "at": d + "T08:00:00+00:00"}
                if cs and rnd.random() < 0.9:
                    e["cs"] = cs
                self.obs["cos"]["x"][d] = e
        # 그래프 + 구성 원장
        names = list("abcdef")
        self.graph = {"names": {k: [k.upper()] for k in names + ["grp"]}, "edges": [], "groups": {"grp": ["d"]}}
        for _ in range(6):
            a, b = rnd.sample(names, 2)
            self.graph["edges"].append([a, b, "부품", [], {}])
        self.graph["edges"].append(["a", "grp", "부품", [], {}])
        self.pit = CFG.ledger_for(self.graph, day(rnd.randint(0, 300)))

    def adj(self, d):
        """지금 저장된 수정주가 = 실제 가격 / (d 뒤 조정 k 의 곱)"""
        f = 1.0
        for e in self.pb["events"]["x"]:
            if e["ex"] > d:
                f *= e["k"]
        return self.raw[d] / f

    def measure(self, t):
        out = {m: FL.as_of(self.fin, "x", t, mode=m) for m in FL.MODES}
        b = PS.basis(self.shares, t, pb=self.pb, cid="x", po=self.obs, adj=self.adj(t))
        out["shares"] = (b["ok"], b["why"], round(self.adj(t) * b["issued"], 2) if b["ok"] else None)
        G = SR.Graph(self.graph, as_of=t, pit=self.pit)
        out["graph"] = sorted((e[0], e[1], json.dumps(e[4], sort_keys=True)) for es in G.outs.values() for e in es)
        out["ins"] = sorted(G.ins)
        return out

    def inject_future(self, t):
        """t 이후 정보만 덧붙인다 (원천이 미래에 할 일 그대로)"""
        rnd = self.rnd
        later = lambda: day((dt.date.fromisoformat(t) - START).days + rnd.randint(1, 300))  # noqa: E731
        for _ in range(rnd.randint(1, 4)):
            k = rnd.randrange(8)
            if k == 0:                                                  # 미래 공시 (새 분기 또는 정정)
                f = later()
                row = {"p": qlabel(rnd.randint(0, 11)), "f": f, "rev": 1.0, "ni": 99.0, "src": ["dart:%s000099" % f.replace("-", "")]}
                FL.record(self.fin, "x", {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [row]}, f)
            elif k == 1:                                                # 같은 접수일 조용한 수정, 미래에 봄
                v = rnd.choice(self.fin["cos"]["x"])
                row = dict(v["x"], p=v["p"], f=v["published_at"], ni=v["x"].get("ni", 0) + 7, src=v["src"])
                FL.record(self.fin, "x", {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [row]}, max(later(), v["published_at"]))
            elif k == 2:                                                # 미래 보고서 주식 수
                self.shares.append({"t": later(), "end": t, "n": rnd.randint(1, 5_000_000), "issued": 1, "src": "dart"})
            elif k == 3:                                                # 미래 가격 조정 (원천이 과거 수정주가도 바꿈)
                ex = later()
                self.pb["events"]["x"].append({"ex": ex, "k": rnd.choice((2.0, 1.01, 0.8)), "seen": ex})
            elif k == 4:                                                # 미래에 알게 된 관계선·속성·묶음 변화
                g2 = copy.deepcopy(self.graph)
                g2["edges"].append(["e", "f", "부품", [], {}])
                g2["edges"][0][4] = {"until": t[:7], "rej": t}
                g2["groups"]["grp"] = ["d", "e"]
                CFG.update(self.pit, CFG.snapshot(lambda rel: json.dumps(g2) if rel == "data/graph.json" else None), later())
                self.graph = g2
            elif k == 5:                                                # 미래 관측 종가
                d2 = later()
                if d2 in self.raw:
                    self.obs["cos"]["x"][d2] = {"c": self.raw[d2], "at": d2 + "T08:00:00+00:00"}
            elif k == 6:                                                # 미래 감시 끊김 · t 앞 구간을 늦게 잡은 사건
                a = later()
                self.pb["gaps"]["x"].append({"from": t, "to": a, "why": "no_overlap"})
                self.pb["events"]["x"].append({"ex": t, "k": 3.0, "seen": a})
                self.pb["chain"] = {"x": {"since": None, "at": a}}
            else:                                                       # 같은 날 t 를 나중에 다시 관측 (다른 값)
                import price_obs as PO
                when = dt.datetime.fromisoformat(later() + "T08:00:00+00:00")
                PO.observe(self.obs, "x", "KR", t, 77.0, when, "late")


class FutureInjection(unittest.TestCase):
    def test_random_future_injection(self):
        rnd = random.Random(20261205)
        computed = {"fin": 0, "shares": 0, "graph": 0}
        held = {}
        for i in range(TRIALS):
            w = World(random.Random(rnd.random()))
            t = day(rnd.randint(60, 860))
            if t not in w.raw:
                continue
            before = w.measure(t)
            w.inject_future(t)
            after = w.measure(t)
            self.assertEqual(before, after, "trial %d t=%s" % (i, t))
            computed["fin"] += bool(before["public"])
            computed["shares"] += bool(before["shares"][0])
            computed["graph"] += bool(before["graph"])
            if not before["shares"][0]:
                held[before["shares"][1]] = held.get(before["shares"][1], 0) + 1
        print("\n무작위 미래 주입 %d회 · 계산됨: 재무 %d · 시가총액 %d · 그래프 %d · 보류 %s"
              % (TRIALS, computed["fin"], computed["shares"], computed["graph"], held))
        # 정상 계산 가능성 (조건 6): 원천이 덮인 경우 실제로 값이 나와야 한다
        for k, n in computed.items():
            self.assertGreater(n, TRIALS * 0.1, k)
        self.assertGreater(TRIALS, 999)

    def test_restore_differs_from_injection(self):
        """조건 5: 원본 복원은 public 만 바꾸고 operational 은 못 바꾼다"""
        rnd = random.Random(7)
        changed = 0
        for _ in range(200):
            w = World(random.Random(rnd.random()))
            t = day(rnd.randint(200, 860))
            before = {m: FL.as_of(w.fin, "x", t, mode=m) for m in FL.MODES}
            p = qlabel(rnd.randint(0, 3))
            f = day(rnd.randint(0, (dt.date.fromisoformat(t) - START).days - 2))
            row = {"p": p, "f": f, "rev": 5.0, "ni": -5.0, "src": ["dart:%s000077" % f.replace("-", "")]}
            FL.record(w.fin, "x", {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [row]}, "2026-12-05", change="restore")
            self.assertEqual(FL.as_of(w.fin, "x", t, mode="operational"), before["operational"])
            changed += FL.as_of(w.fin, "x", t) != before["public"]
        self.assertGreater(changed, 0)                                  # 복원이 실제로 public 을 고친 경우가 있다


class MissingDefense(unittest.TestCase):
    """결측 방어: 필드를 지워도 예외 없이 보류, 0 으로 채운 값이 나오지 않는다"""

    def test_random_field_removal(self):
        rnd = random.Random(99)
        for _ in range(500):
            w = World(random.Random(rnd.random()))
            t = day(rnd.randint(60, 860))
            if t not in w.raw:
                continue
            for r in w.shares:
                for k in ("n", "t", "end", "issued"):
                    if rnd.random() < 0.15:
                        r.pop(k, None)
            for v in w.fin["cos"]["x"]:
                if rnd.random() < 0.1:
                    v["x"] = {}
            b = PS.basis(w.shares, t, pb=w.pb, cid="x", po=w.obs, adj=w.adj(t))
            if b["ok"]:
                self.assertGreater(b["n"], 0)
                self.assertTrue(b["row"].get("n"))                      # 주식 수가 있는 행에서만
            else:
                self.assertTrue(b["why"].startswith("PIT_"))
            for m in FL.MODES:
                for row in FL.as_of(w.fin, "x", t, mode=m):
                    self.assertNotIn(None, row.values())
            self.assertEqual(PS.basis(w.shares, t, pb={}, cid="x", po={}, adj=None)["ok"], False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
