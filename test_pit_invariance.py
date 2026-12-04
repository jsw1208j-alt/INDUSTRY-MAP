"""HEF-T01 재개방(F-003·F-007·F-011) — 실제 제품 호출 경로에서 미래 정보 주입 불변성 f_t(D) = f_t(D ∪ D_future)

저장소의 실제 자료(카드·주가·원장)로 성적표의 등급 계산(screen_eval.grades_at, screen_eval_v2.v2_grades)을
과거 날짜 몇 개에서 돌린 뒤, 그 날짜 이후에만 알 수 있는 자료를 원장에 넣고 다시 돌려 결과가 같은지 본다.
(T02-SPEC §17 PIT-001·002·003·004·007·015, 순서 변경·중복 변형)
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "tools"))
import fin_ledger as FL  # noqa: E402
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


class FutureInjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (ROOT / "data" / "pit" / "fin_versions.json").exists():
            raise unittest.SkipTest("판본 원장 없음")
        cls.ctx = Ctx.get()
        cls.real_book = FL.load()
        FL._BOOK[str(FL.PATH)] = cls.real_book
        cls.base = run_all(cls.ctx)

    def tearDown(self):
        FL._BOOK[str(FL.PATH)] = self.real_book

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
                    vs.append(dict(v, x=x, h="fut" + str(n), available_at=avail, basis=basis, published_at=f,
                                   ingested_at=avail, revision_id=v["revision_id"] + "|fut%d" % n, n=n))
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
                    vs.append(dict(v, x=x, h="ctl", available_at=first[:8] + "01" if first[8:] > "01" else v["available_at"],
                                   revision_id=v["revision_id"] + "|ctl", n=len(vs)))
        self.assertNotEqual(self._with_book(b)[first], self.base[first])

    def test_f007_order_and_duplicates(self):
        b = copy.deepcopy(self.real_book)
        for cid in b["cos"]:
            b["cos"][cid] = list(reversed(b["cos"][cid])) + copy.deepcopy(b["cos"][cid])
        self.assertEqual(self._with_book(b), self.base)


if __name__ == "__main__":
    unittest.main()
