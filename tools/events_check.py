"""이슈(data/issues.json)와 촉매 일정(data/catalysts.json)을 검사한다. 개인판 2의 '이슈'·'다가오는 일정' 화면용.

이슈 = 같은 사안을 다룬 사실들을 날짜순으로 잇는 묶음
  {"id": "영문 소문자·숫자·-", "title": "제목", "line": "지금 상황 한두 문장", "chains": [산업 id], "companies": [종목 id],
   "facts": [사실 id], "next": [{"date": "YYYY-MM-DD", "what": "다음 일정", "approx": "month"(선택: 그 달 안 어느 날)}],
   "status": "open" | "closed"}
  - line 의 숫자는 그 이슈에 묶인 사실 문장이나 next 에 있어야 한다 (지어낸 숫자 차단).
  - facts 의 사실은 data/digest.json · data/digest_month.json 에 있어야 한다. 보관 기간이 지나 내려간 사실은
    경고만 하고(화면은 건너뛴다), 하나도 안 남으면 오류다.

촉매 일정 = 앞으로 올 일과, 그 결과에 따라 누가 웃고 우는지
  {"id", "date", "approx": "month"(선택), "what": "일", "chain": 산업 id, "companies": [종목 id], "issue": 이슈 id(선택),
   "scenarios": [{"case": "good" | "bad", "label": "이렇게 되면", "tone": up|down|mixed,
                  "why": "이유 한 줄", "impact": [호재·악재 표시, digest.py 와 같은 형식]}]}
  - 시나리오 표시는 digest.py 의 clean_impact 로 검사한다 (impact 종목은 그 일정의 companies 안,
    why 의 숫자는 what·label 에 있어야 함, 투자 권유 말 금지).
  - 지난 일정은 경고만 한다 (화면은 오늘부터만 보여 준다). 지운 뒤 다시 돌리면 된다.

  python tools/events_check.py          # 검사만
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from digest import clean_impact, nums  # noqa: E402

ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LINE_MAX = 160
LABEL_MAX = 40
WHAT_MAX = 60


def _date_ok(s):
    if not DATE.match(s or ""):
        return False
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def check_issues(data, facts, chains, companies):
    """facts: {사실 id: 사실}. (오류, 경고) 목록을 돌려준다."""
    errs, warns, seen = [], [], set()
    for i, it in enumerate((data or {}).get("issues") or []):
        where = f"이슈 {it.get('id') or i}"
        iid = it.get("id") or ""
        if not ID.match(iid):
            errs.append(f"{where}: id 형식이 이상함")
        if iid in seen:
            errs.append(f"{where}: id 가 겹침")
        seen.add(iid)
        if not (it.get("title") or "").strip():
            errs.append(f"{where}: 제목이 없음")
        line = (it.get("line") or "").strip()
        if not line or len(line) > LINE_MAX:
            errs.append(f"{where}: line 이 없거나 {LINE_MAX}자를 넘음")
        for c in it.get("chains") or []:
            if c not in chains:
                errs.append(f"{where}: 모르는 산업 id {c}")
        if not it.get("chains"):
            errs.append(f"{where}: 산업이 없음")
        for c in it.get("companies") or []:
            if c not in companies:
                errs.append(f"{where}: 모르는 종목 id {c}")
        if it.get("status") not in ("open", "closed"):
            errs.append(f"{where}: status 는 open·closed")
        have = [facts[f] for f in it.get("facts") or [] if f in facts]
        gone = [f for f in it.get("facts") or [] if f not in facts]
        if gone:
            warns.append(f"{where}: 내려간 사실 {len(gone)}건 ({', '.join(gone[:3])})")
        if not have:
            errs.append(f"{where}: 남아 있는 사실이 없음")
        if len(set(it.get("facts") or [])) != len(it.get("facts") or []):
            errs.append(f"{where}: 같은 사실이 두 번 들어 있음")
        for n in it.get("next") or []:
            if not _date_ok(n.get("date")) or not (n.get("what") or "").strip():
                errs.append(f"{where}: next 항목이 이상함 {n}")
            if n.get("approx") not in (None, "", "month"):
                errs.append(f"{where}: next approx 는 month 만")
        pool = " ".join([f.get("text", "") for f in have] + [n.get("what", "") + " " + n.get("date", "") for n in it.get("next") or []])
        pool_n = set(nums(pool))
        miss = [n for n in nums(line) if n not in pool_n]
        if miss:
            errs.append(f"{where}: line 에 묶인 사실에 없는 숫자 {', '.join(miss)}")
    return errs, warns


def check_catalysts(data, issues, chains, companies, today=None):
    today = today or (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date().isoformat()
    errs, warns, seen = [], [], set()
    issue_ids = {i.get("id") for i in (issues or {}).get("issues") or []}
    for i, ev in enumerate((data or {}).get("events") or []):
        where = f"일정 {ev.get('id') or i}"
        eid = ev.get("id") or ""
        if not ID.match(eid):
            errs.append(f"{where}: id 형식이 이상함")
        if eid in seen:
            errs.append(f"{where}: id 가 겹침")
        seen.add(eid)
        if not _date_ok(ev.get("date")):
            errs.append(f"{where}: 날짜가 이상함 {ev.get('date')!r}")
        elif ev["date"] < today:
            warns.append(f"{where}: 지난 일정 ({ev['date']})")
        if ev.get("approx") not in (None, "", "month"):
            errs.append(f"{where}: approx 는 month 만")
        what = (ev.get("what") or "").strip()
        if not what or len(what) > WHAT_MAX:
            errs.append(f"{where}: what 이 없거나 {WHAT_MAX}자를 넘음")
        if ev.get("chain") not in chains:
            errs.append(f"{where}: 모르는 산업 id {ev.get('chain')}")
        cos = ev.get("companies") or []
        for c in cos:
            if c not in companies:
                errs.append(f"{where}: 모르는 종목 id {c}")
        if ev.get("issue") and ev["issue"] not in issue_ids:
            errs.append(f"{where}: 모르는 이슈 id {ev['issue']}")
        cases = []
        for s in ev.get("scenarios") or []:
            sw = f"{where} [{s.get('case')}]"
            if s.get("case") not in ("good", "bad"):
                errs.append(f"{sw}: case 는 good·bad")
                continue
            cases.append(s["case"])
            label = (s.get("label") or "").strip()
            if not label or len(label) > LABEL_MAX:
                errs.append(f"{sw}: label 이 없거나 {LABEL_MAX}자를 넘음")
            probe = {"text": what + " " + label, "companies": cos, "tone": s.get("tone"), "why": s.get("why"), "impact": s.get("impact")}
            marks, e = clean_impact(probe, companies)
            errs.extend(f"{sw}: {m}" for m in e)
            if not e and not marks:
                errs.append(f"{sw}: tone·impact·why 가 없음")
        if len(cases) != len(set(cases)):
            errs.append(f"{where}: 같은 case 가 두 번")
    return errs, warns


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def main():
    chains = {c["id"] for c in load(ROOT / "config/chains.json")["chains"]}
    companies = load(ROOT / "config/companies.json")
    facts = {}
    for n in ("data/digest.json", "data/digest_month.json"):
        for v in ((load(ROOT / n, {}) or {}).get("chains") or {}).values():
            for f in v:
                facts.setdefault(f["id"], f)
    issues = load(ROOT / "data/issues.json", {"issues": []})
    cats = load(ROOT / "data/catalysts.json", {"events": []})
    e1, w1 = check_issues(issues, facts, chains, companies)
    e2, w2 = check_catalysts(cats, issues, chains, companies)
    for w in w1 + w2:
        print("△", w)
    for e in e1 + e2:
        print("✗", e)
    if e1 or e2:
        print(f"오류 {len(e1) + len(e2)}건")
        return 1
    print(f"통과: 이슈 {len(issues.get('issues') or [])}개 · 일정 {len(cats.get('events') or [])}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
