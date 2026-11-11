"""tools/events_check.py 테스트 (이슈·촉매 일정)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import events_check as E  # noqa: E402

CHAINS = {"hbm", "steel"}
COS = {"skh": {"name": "SK하이닉스"}, "posco": {"name": "포스코홀딩스"}, "hsteel": {"name": "현대제철"}}
FACTS = {"f1": {"id": "f1", "text": "SK하이닉스의 3분기 영업이익이 10조원을 넘었다."},
         "f2": {"id": "f2", "text": "포스코 노사가 11일 본교섭을 다시 연다."}}


def issue(**kw):
    it = {"id": "hbm-boom", "title": "HBM 호황", "line": "3분기 영업이익이 10조원을 넘었다.", "chains": ["hbm"],
          "companies": ["skh"], "facts": ["f1"], "next": [{"date": "2026-12-01", "what": "다음 일정"}], "status": "open"}
    it.update(kw)
    return {"issues": [it]}


def event(**kw):
    ev = {"id": "posco-talks", "date": "2026-11-11", "what": "포스코 본교섭", "chain": "steel", "companies": ["posco"],
          "scenarios": [{"case": "good", "label": "타결", "tone": "up", "why": "생산 차질 걱정이 사라진다",
                         "impact": [{"co": "posco", "dir": "up"}]},
                        {"case": "bad", "label": "결렬", "tone": "down", "why": "경쟁사가 반사이익을 본다",
                         "impact": [{"co": "posco", "dir": "down", "peer": "up"}]}]}
    ev.update(kw)
    return {"events": [ev]}


def cat(data, issues=None):
    return E.check_catalysts(data, issues or {"issues": []}, CHAINS, COS, today="2026-11-10")


class Issues(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(E.check_issues(issue(), FACTS, CHAINS, COS), ([], []))

    def test_made_up_number_in_line(self):
        errs, _ = E.check_issues(issue(line="영업이익이 15조원을 넘었다."), FACTS, CHAINS, COS)
        self.assertTrue(any("15" in e for e in errs))

    def test_gone_facts_warn_then_fail(self):
        errs, warns = E.check_issues(issue(facts=["f1", "old"]), FACTS, CHAINS, COS)
        self.assertEqual(errs, [])
        self.assertTrue(warns)
        errs, _ = E.check_issues(issue(facts=["old"]), FACTS, CHAINS, COS)
        self.assertTrue(any("남아 있는 사실" in e for e in errs))

    def test_bad_fields(self):
        for kw in ({"id": "Bad Id"}, {"chains": ["nope"]}, {"companies": ["zzz"]}, {"status": "x"},
                   {"next": [{"date": "2026-13-01", "what": "x"}]}, {"facts": ["f1", "f1"]}):
            errs, _ = E.check_issues(issue(**kw), FACTS, CHAINS, COS)
            self.assertTrue(errs, kw)


class Catalysts(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(cat(event()), ([], []))

    def test_past_is_warning(self):
        errs, warns = cat(event(date="2026-11-01"))
        self.assertEqual(errs, [])
        self.assertTrue(warns)

    def test_scenario_checked_like_facts(self):
        bad = event(scenarios=[{"case": "good", "label": "타결", "tone": "up", "why": "이유", "impact": [{"co": "hsteel", "dir": "up"}]}])
        self.assertTrue(any("companies" in e for e in cat(bad)[0]))          # 일정에 없는 종목
        bad = event(scenarios=[{"case": "good", "label": "타결", "tone": "up", "why": "이익이 30% 늘어 매수"}])
        self.assertTrue(len(cat(bad)[0]) >= 2)                               # 없는 숫자, 권유 말
        bad = event(scenarios=[{"case": "good", "label": "타결"}])
        self.assertTrue(any("없음" in e for e in cat(bad)[0]))
        bad = event(scenarios=[{"case": "good", "label": "a", "tone": "up", "why": "x"}, {"case": "good", "label": "b", "tone": "up", "why": "y"}])
        self.assertTrue(any("두 번" in e for e in cat(bad)[0]))

    def test_event_without_scenarios_ok(self):
        self.assertEqual(cat(event(scenarios=[]))[0], [])

    def test_unknown_issue(self):
        self.assertTrue(cat(event(issue="nope"))[0])
        self.assertEqual(cat(event(issue="hbm-boom"), issue())[0], [])


if __name__ == "__main__":
    unittest.main()
