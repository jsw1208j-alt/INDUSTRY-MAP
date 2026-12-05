"""HEF-T01 재개방(F-003·F-007·F-011) — 실제 제품 호출 경로에서 미래 정보 주입 불변성 f_t(D) = f_t(D ∪ D_future)

저장소의 실제 자료(카드·주가·원장)로 성적표의 등급 계산(screen_eval.grades_at, screen_eval_v2.v2_grades)을
과거 날짜 몇 개에서 돌린 뒤, 그 날짜 이후에만 알 수 있는 자료를 원장에 넣고 다시 돌려 결과가 같은지 본다.
(T02-SPEC §17 PIT-001·002·003·004·007·015, 순서 변경·중복 변형)

모의 조건 (PLN-001 이후, 2026-12-05): 실제 원장 그대로면 과거 날짜는 전부 보류다 (재무 판본에 원천 식별자가 없고,
시점 가격 원장은 이제 막 쌓이기 시작). 그러면 불변성 시험이 헛돈다. 그래서 실제 값이 계산 경로를 지나가도록
  · 재무 판본: 옛 원천 날짜(evidence_at)를 원천 식별자로 입증됐다고 '가정'한 사본 (S4 재고정이 끝난 상태 흉내)
  · 시점 가격 원장: 저장된 종가를 그날 관측값으로, 연속 감시를 2015년부터로 '가정'한 사본
  · 주식 수 이력: 우선주 칸이 없는 행에 우선주 0 을 '가정'한 사본 (우선주 이력 재수집 전에는 v2 가치가 전부 보류)
을 쓴다. 이 가정은 시험 안에서만 쓰며, 실제 원장·운영 결과에는 쓰지 않는다.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "tools"))
import fin_ledger as FL  # noqa: E402
import pit_shares as PS  # noqa: E402
import price_basis as PB  # noqa: E402
import screen  # noqa: E402
import screen_eval as E  # noqa: E402
import screen_eval_v2 as V  # noqa: E402

DAYS = ("2024-06-03", "2025-03-04", "2026-06-01")


def _near(cal, day):
    for d in cal:
        if d >= day:
            return d
    return None


class Ctx:
    loaded = None

    @classmethod
    def get(cls):
        if cls.loaded is None:
            cos = E.load(ROOT / "config" / "companies.json", {}) or {}
            chains = (E.load(ROOT / "config" / "chains.json", {}) or {}).get("chains") or []
            cards = {}
            for p in (ROOT / "data" / "cards").glob("*.json"):
                c = E.load(p)
                if isinstance(c, dict) and c.get("id") in cos:
                    cards[c["id"]] = c
            P = E.Px(list(cos))
            cal = (screen.series("_KOSPI") or {}).get("d") or []
            member = {}
            for c in chains:
                for co in c.get("companies") or []:
                    member.setdefault(co, []).append(c["id"])
            cfg = V.load_cfg() if hasattr(V, "load_cfg") else (E.load(ROOT / "config" / "fin_v2.json", {}) or {})
            days = [d for d in (_near(cal, x) for x in DAYS) if d]
            cls.loaded = dict(cos=cos, chains=chains, cards=cards, P=P, days=days, member=member, cfg=cfg)
        return cls.loaded


def run_all(ctx):
    out = {}
    for d in ctx["days"]:
        out[d] = {"v1": E.grades_at(d, ctx["P"], ctx["cos"], ctx["chains"], ctx["cards"]),
                  "v2": V.v2_grades(d, ctx["P"], ctx["cards"], ctx["member"], ctx["cfg"])}
    return json.loads(json.dumps(out, sort_keys=True, default=str))


def simulated_book(real):
    """재무 판본 모의: evidence_at 이 있는 옛 판본을 원천 식별자로 입증됐다고 가정 (시험 전용)"""
    b = copy.deepcopy(real)
    for vs in b["cos"].values():
        for v in vs:
            if v.get("evidence_at"):
                v.update(available_at=v["evidence_at"], basis="published", pinned=True, src=["sim"])
    return b


def simulated_obs(P):
    """시점 가격 원장 모의: 저장된 종가를 그날 관측값으로, 연속 감시 2015-01-01 부터 (시험 전용)"""
    out = {"cos": {}}
    for cid, s in P.p.items():
        out["cos"][cid] = {d: {"c": c, "at": d + "T08:00:00+00:00", "cs": "2015-01-01"}
                           for d, c in zip(s.get("d") or [], s.get("c") or []) if c}
    return out


class FutureInjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import price_obs as PO
        cls.PO = PO
        if not (ROOT / "data" / "pit" / "fin_versions.json").exists():
            raise unittest.SkipTest("판본 원장 없음")
        cls.ctx = Ctx.get()
        cls.real_book = simulated_book(FL.load())
        FL._BOOK[str(FL.PATH)] = cls.real_book
        cls.real_sh = copy.deepcopy(PS.book())
        for rows in cls.real_sh.values():                      # 모의: 우선주 칸 없음 → 0 (시험 전용)
            for r in rows:
                r.setdefault("pref", 0)
        PS._BOOK[PS.PATH] = cls.real_sh
        cls.real_pb = copy.deepcopy(PB.book_cached())
        PB._BOOK[str(PB.PATH)] = cls.real_pb
        cls.real_P = cls.ctx["P"]
        cls.real_po = simulated_obs(cls.real_P)
        PO._BOOK[str(PO.PATH)] = cls.real_po
        cls.base = run_all(cls.ctx)

    @classmethod
    def tearDownClass(cls):
        FL._BOOK.pop(str(FL.PATH), None)
        PS._BOOK.pop(PS.PATH, None)
        PB._BOOK.pop(str(PB.PATH), None)
        cls.PO._BOOK.pop(str(cls.PO.PATH), None)

    def tearDown(self):
        FL._BOOK[str(FL.PATH)] = self.real_book
        PS._BOOK[PS.PATH] = self.real_sh
        PB._BOOK[str(PB.PATH)] = self.real_pb
        self.PO._BOOK[str(self.PO.PATH)] = self.real_po
        self.ctx["P"] = self.real_P

    def _with_book(self, book):
        FL._BOOK[str(FL.PATH)] = book
        try:
            return run_all(self.ctx)
        finally:
            FL._BOOK[str(FL.PATH)] = self.real_book

    def test_base_not_empty(self):
        for d, r in self.base.items():
            self.assertTrue(r["v1"]["fin"], d)               # 실제로 재무 등급이 나오는 날짜여야 시험이 의미 있다

    def test_f007_future_restatements(self):
        """모든 분기에 '기준일 뒤'에만 알 수 있는 정정값(같은 접수일·새 접수일)을 넣어도 과거 등급 불변 (PIT-004)"""
        last = max(self.ctx["days"])
        b = copy.deepcopy(self.real_book)
        for cid, vs in b["cos"].items():
            n = len(vs)
            for v in list(vs):
                for avail, basis, f in (("2099-01-01", "first_seen", v["published_at"]), (last, "published", last)):
                    x = {k: (val * 0.5 if isinstance(val, (int, float)) else val) for k, val in v["x"].items()}
                    vs.append(dict(v, x=x, content_hash="fut" + str(n), available_at=avail, basis=basis, published_at=f,
                                   ingested_at=avail, revision_id=v["revision_id"] + "|fut%d" % n, n=n, evidence_at=avail))
                    n += 1
        self.assertEqual(self._with_book(b), self.base)

    def test_f007_positive_control(self):
        """대조군: 기준일 '전'에 알 수 있었던 판본을 바꾸면 등급이 달라져야 한다 (시험이 헛돌지 않는지)"""
        first = min(self.ctx["days"])
        b = copy.deepcopy(self.real_book)
        for cid, vs in b["cos"].items():
            for v in list(vs):
                if v["available_at"] < first:
                    x = {k: (-abs(val) * 3 if k == "ni" and isinstance(val, (int, float)) else val) for k, val in v["x"].items()}
                    vs.append(dict(v, x=x, content_hash="ctl", available_at=first[:8] + "01" if first[8:] > "01" else v["available_at"],
                                   revision_id=v["revision_id"] + "|ctl", n=len(vs)))
        self.assertNotEqual(self._with_book(b)[first], self.base[first])

    # ── F-003 (재개방): 주식 수·가격 기준
    def _with(self, sh=None, pb=None, P=None, po=None):
        PS._BOOK[PS.PATH] = sh if sh is not None else self.real_sh
        PB._BOOK[str(PB.PATH)] = pb if pb is not None else self.real_pb
        self.PO._BOOK[str(self.PO.PATH)] = po if po is not None else self.real_po
        self.ctx["P"] = P if P is not None else self.real_P
        try:
            return run_all(self.ctx)
        finally:
            PS._BOOK[PS.PATH], PB._BOOK[str(PB.PATH)], self.ctx["P"] = self.real_sh, self.real_pb, self.real_P
            self.PO._BOOK[str(self.PO.PATH)] = self.real_po

    def _future_rows(self, mult):
        sh = copy.deepcopy(self.real_sh)
        for cid, rows in sh.items():
            if rows:
                last = max(rows, key=lambda r: r["t"])
                rows.append(dict(last, t="2027-03-15", end="2026-12-31", rcp="20270315999999",
                                 n=round(last["n"] * mult), issued=round((last.get("issued") or last["n"]) * mult)))
        return sh

    def test_base_has_values(self):
        for d, r in self.base.items():
            self.assertTrue(r["v1"]["val"], d)
            self.assertTrue(r["v2"]["val_v2"], d)

    def test_f003_audit_future_double_and_one_percent(self):
        """재감사 반례: 모든 회사에 미래(감시 시작 뒤) 주식 수 ×2, ×1.01 을 넣어도 과거 등급 불변 (PIT-001·002)"""
        for mult in (2.0, 1.01, 0.5):
            self.assertEqual(self._with(sh=self._future_rows(mult)), self.base, mult)

    def _split_half(self, record=True):
        """회사 절반(이름순 짝수번째)에 미래 2:1 분할: 원천이 과거 주가를 1/2 로 고치고, 주식 수 2배, (감시가 k=2 기록)"""
        ex = "2027-02-01"
        pb = copy.deepcopy(self.real_pb)
        sh = copy.deepcopy(self.real_sh)
        P = copy.copy(self.real_P)
        P.p = dict(self.real_P.p)
        for i, cid in enumerate(sorted(self.real_P.p)):
            if i % 2:
                continue
            s = self.real_P.p[cid]
            P.p[cid] = dict(s, c=[(c / 2.0 if c is not None and d < ex else c) for d, c in zip(s["d"], s["c"])])
            if record:
                pb["events"].setdefault(cid, []).append({"ex": ex, "k": 2.0, "seen": ex, "src": "test", "n": 0})
            rows = sh.get(cid) or []
            if rows:
                last = max(rows, key=lambda r: r["t"])
                rows.append(dict(last, t="2027-03-15", end="2026-12-31", rcp="20270315999999", n=last["n"] * 2,
                                 issued=(last.get("issued") or last["n"]) * 2))
        return self._with(sh=sh, pb=pb, P=P)

    def test_f003_future_split_half(self):
        """PIT-003·015: 일부 회사의 미래 분할 → 과거 등급 불변 (업종 안 순위가 바뀌므로 F 를 무시하면 달라진다)"""
        self.assertEqual(self._split_half(record=True), self.base)

    def test_f003_split_without_ledger_same(self):
        """관측 종가 경로는 F 를 측정하므로 원장에 조정 기록이 없어도 값이 같다 (사건 기록은 주식 수 쪽 보류 판정에만 쓴다)"""
        self.assertEqual(self._split_half(record=False), self.base)

    def test_f003_wrong_observation_differs(self):
        """대조군: 관측 종가가 틀리면(수정주가를 관측값으로 잘못 넣음) 과거 등급이 달라진다 — 관측값이 실제로 쓰이는지"""
        po = copy.deepcopy(self.real_po)
        for i, cid in enumerate(sorted(po["cos"])):
            if i % 2 == 0:
                for e in po["cos"][cid].values():
                    e["c"] = e["c"] / 2.0
        self.assertNotEqual(self._with(po=po), self.base)

    def test_f003_positive_control(self):
        """대조군: 기준일 '전'에 공시된 주식 수를 바꾸면 가치 등급이 달라져야 한다"""
        first = min(self.ctx["days"])
        sh = copy.deepcopy(self.real_sh)
        for rows in sh.values():
            for r in rows:
                if r["t"] < first:
                    r["n"] = r["n"] * 7
                    if r.get("issued"):
                        r["issued"] = r["issued"] * 7
        self.assertNotEqual(self._with(sh=sh)[first], self.base[first])

    def test_f007_order_and_duplicates(self):
        b = copy.deepcopy(self.real_book)
        for cid in b["cos"]:
            b["cos"][cid] = list(reversed(b["cos"][cid])) + copy.deepcopy(b["cos"][cid])
        self.assertEqual(self._with_book(b), self.base)


if __name__ == "__main__":
    unittest.main()
