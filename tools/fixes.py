"""정정 기록 → data/corrections.json

이미 실린 사실(data/digest.json · data/digest_month.json)을 고치거나 내릴 때 쓴다. 고친 것은 모두 기록에 남고
개인판 2의 '고친 기록' 화면(#fixes)과 해당 사실 옆 '고침' 표시로 보인다. 기록은 지우지 않는다.

입력 (기본 work/fixes.json):
  [{"id": "<사실 id>", "action": "retract", "reason": "같은 일을 다룬 사실이 따로 있음"},
   {"id": "<사실 id>", "action": "edit", "reason": "계약 상대방을 잘못 적음",
    "set": {"text": "새 문장", "companies": [...], "tone": "up", "why": "...", "impact": [...]},
    "sources": [{"name": "언론", "url": "https://...", "evidence": "원문 구절"}]}]

- retract: 두 파일에서 그 사실을 뺀다.
- edit: 사실 id 는 그대로 두고(이슈·기록이 가리키는 id 가 살아 있게) 고친 칸만 바꾼다.
  문장(text)을 고치면 sources 의 근거(evidence)로 digest.py 월간 검사를 다시 거친다 (숫자는 근거에 있어야 한다).
  표시(tone·impact·why)는 digest.py 의 clean_impact 검사를 거친다.
- reason 은 꼭 적는다. 하나라도 검사에 걸리면 아무것도 저장하지 않는다.

digest.py 가 같은 id 의 사실을 다른 표시로 다시 실을 때와 tools/impact_backfill.py 가 이미 있던 표시를 바꿀 때도
log_marks() 로 여기에 남는다 (처음 표시를 붙이는 것은 고침이 아니라서 남기지 않는다).

  python tools/fixes.py [입력 파일] [--dry-run]
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import digest as D  # noqa: E402

STORES = ("data/digest.json", "data/digest_month.json")
OUT = ROOT / "data/corrections.json"
KEEP = ("text", "companies", "tone", "impact", "why", "date")
MARKS = ("tone", "impact", "why")
REASON_MAX = 120


def now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def snap(f, keys=KEEP):
    return {k: f[k] for k in keys if f.get(k) not in (None, "", [])}


def load_log(path=OUT):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"rows": []}


def append(rows, path=OUT, at=None):
    if not rows:
        return 0
    log = load_log(path)
    at = at or now_iso()
    for r in rows:
        r.setdefault("at", at)
    log["rows"] = rows + (log.get("rows") or [])
    log["updated"] = at
    Path(path).write_text(json.dumps(log, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return len(rows)


def mark_changes(prev, new, reason, source):
    """두 저장본에서 같은 id 사실의 호재·악재 표시가 바뀐 것 → 기록 줄. 처음 붙인 표시는 넣지 않는다."""
    old = {}
    for ch, L in ((prev or {}).get("chains") or {}).items():
        for f in L:
            old[f.get("id")] = (ch, f)
    out = []
    for ch, L in ((new or {}).get("chains") or {}).items():
        for f in L:
            o = old.get(f.get("id"))
            if not o:
                continue
            b, a = snap(o[1], MARKS), snap(f, MARKS)
            if b and b != a:
                out.append({"id": f["id"], "chain": ch, "action": "marks", "reason": reason, "by": source,
                            "text": f.get("text"), "before": b, "after": a})
    return out


def find(stores, fid):
    hits = []
    for name, st in stores.items():
        for ch, L in (st.get("chains") or {}).items():
            for i, f in enumerate(L):
                if f.get("id") == fid:
                    hits.append((name, ch, i, f))
    return hits


def apply(stores, fixes, companies, chains_cfg):
    """stores: {파일 이름: 내용}. (기록 줄, 오류 목록). 오류가 있으면 stores 를 건드리지 않은 것으로 본다."""
    errs, log, plan = [], [], []
    for fx in fixes:
        fid, act, reason = fx.get("id"), fx.get("action"), (fx.get("reason") or "").strip()
        if act not in ("retract", "edit"):
            errs.append(f"{fid}: action 은 retract 또는 edit")
            continue
        if not reason:
            errs.append(f"{fid}: reason(고친 까닭)이 없음")
            continue
        if len(reason) > REASON_MAX:
            errs.append(f"{fid}: reason 이 {REASON_MAX}자를 넘음")
            continue
        hits = find(stores, fid)
        if not hits:
            errs.append(f"{fid}: 실린 사실에 없음")
            continue
        base = hits[0][3]
        if act == "retract":
            plan.append(("retract", fid, None))
            log.append({"id": fid, "chain": hits[0][1], "action": "retract", "reason": reason, "by": "fixes", "before": snap(base)})
            continue
        new = dict(base)
        new.update({k: v for k, v in (fx.get("set") or {}).items() if k in KEEP})
        if "text" in (fx.get("set") or {}) and new["text"] != base.get("text"):
            draft = {"chains": {hits[0][1]: [{"text": new["text"], "date": new.get("date") or base.get("date") or "",
                                             "companies": new.get("companies") or [], "sources": fx.get("sources") or []}]}}
            ok, e = D.check(draft, {"chains": {}}, chains_cfg, companies, monthly=True)
            if e or not ok:
                errs += [f"{fid}: 새 문장 검사: {x}" for x in (e or ["통과 못 함"])]
                continue
            for k in ("sources", "status", "outlets"):
                new[k] = ok[0][k]
        if any(k in (fx.get("set") or {}) for k in MARKS + ("companies",)):
            marks, e = D.clean_impact(new, companies)
            if e:
                errs += [f"{fid}: 표시 검사: {x}" for x in e]
                continue
            for k in MARKS:
                new.pop(k, None)
            new.update(marks)
        plan.append(("edit", fid, new))
        log.append({"id": fid, "chain": hits[0][1], "action": "edit", "reason": reason, "by": "fixes",
                    "before": snap(base), "after": snap(new)})
    if errs:
        return [], errs
    for act, fid, new in plan:
        for name, ch, i, f in sorted(find(stores, fid), key=lambda h: -h[2]):
            L = stores[name]["chains"][ch]
            if act == "retract":
                L.pop(i)
            else:
                body = KEEP + ("sources", "status", "outlets")
                keep = {k: v for k, v in f.items() if k not in body}
                L[i] = dict(keep, **{k: v for k, v in new.items() if k in body})
    return log, []


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if not a.startswith("--")]
    path = Path(args[0]) if args else ROOT / "work/fixes.json"
    fixes = json.loads(path.read_text(encoding="utf-8"))
    stores = {n: json.loads((ROOT / n).read_text(encoding="utf-8")) for n in STORES if (ROOT / n).exists()}
    companies = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
    chains_cfg = json.loads((ROOT / "config/chains.json").read_text(encoding="utf-8"))
    log, errs = apply(stores, fixes, companies, chains_cfg)
    for e in errs:
        print("✗", e)
    if errs:
        print("하나라도 걸려서 아무것도 저장하지 않음")
        return 1
    if dry:
        print(f"검사 통과 {len(log)}건 (저장 안 함)")
        return 0
    for n, st in stores.items():
        D.save(str(ROOT / n), st)
    append(log)
    print(f"고침 {len(log)}건 저장 → data/corrections.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
