"""이미 실린 사실(data/digest.json · data/digest_month.json)에 호재·악재 표시를 붙인다.

새 사실은 2시간 요약 때 초안에 tone·impact·why 를 같이 적으면 되고, 이 도구는 그 전에 실린 사실을
한 번에 채우거나 표시를 고칠 때 쓴다. 입력은 사실 id 별 JSON 이다 (기본 work/impact_backfill.json).

  {"<사실 id>": {"tone": "up", "why": "이유 한 줄",
                 "impact": [{"co": "skh", "dir": "up", "sup": "up"}],
                 "add_companies": ["hanmi"]}}

add_companies 는 문장에 이름이 나오는데 companies 에 빠져 있던 종목을 채운다.
reason 을 적으면 이미 있던 표시를 바꿀 때 정정 기록(data/corrections.json)에 그 까닭으로 남는다.
digest.py 의 검사(clean_impact)를 그대로 거치고, 하나라도 걸리면 아무것도 저장하지 않는다.

  python tools/impact_backfill.py [입력 파일] [--dry-run]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from digest import clean_impact  # noqa: E402

FILES = ("data/digest.json", "data/digest_month.json")
MARK_KEYS = ("tone", "impact", "why")


def apply(store, marks, companies):
    """store(digest 파일 내용)의 사실에 marks 를 붙인다. (바뀐 수, 오류 목록, 찾은 id 집합)"""
    changed, errors, found = 0, [], set()
    for chain, facts in (store.get("chains") or {}).items():
        for f in facts:
            m = marks.get(f.get("id"))
            if m is None:
                continue
            found.add(f["id"])
            cos = list(f.get("companies") or [])
            for c in m.get("add_companies") or []:
                if c not in companies:
                    errors.append(f"{f['id']} 모르는 종목 id: {c}")
                elif c not in cos:
                    cos.append(c)
            probe = {"text": f.get("text"), "companies": cos}
            probe.update({k: m[k] for k in MARK_KEYS if m.get(k)})
            clean, errs = clean_impact(probe, companies)
            if errs:
                errors.extend(f"{f['id']} ({chain}) {e}" for e in errs)
                continue
            before = json.dumps(f, ensure_ascii=False, sort_keys=True)
            f["companies"] = cos
            for k in MARK_KEYS:
                f.pop(k, None)
            f.update(clean)
            if json.dumps(f, ensure_ascii=False, sort_keys=True) != before:
                changed += 1
    return changed, errors, found


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if not a.startswith("--")]
    src = Path(args[0]) if args else ROOT / "work/impact_backfill.json"
    marks = json.loads(src.read_text(encoding="utf-8"))
    companies = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
    stores, before, errors, found, total = {}, {}, [], set(), 0
    for name in FILES:
        p = ROOT / name
        if not p.exists():
            continue
        stores[name] = json.loads(p.read_text(encoding="utf-8"))
        before[name] = json.loads(p.read_text(encoding="utf-8"))
        n, errs, hit = apply(stores[name], marks, companies)
        total += n
        found |= hit
        errors.extend(e for e in errs if e not in errors)
    for fid in marks:
        if fid not in found:
            errors.append(f"{fid} 어느 파일에도 없는 사실 id")
    for e in errors:
        print("✗", e)
    if errors:
        print(f"오류 {len(errors)}건: 저장하지 않음")
        return 1
    if not dry:
        for name, store in stores.items():
            with open(ROOT / name, "w", encoding="utf-8") as fh:
                json.dump(store, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
        # 이미 있던 표시를 바꾼 것은 정정 기록에 남긴다 (처음 붙인 표시는 남기지 않는다). 같은 사실이 두 파일에 있으면 한 번만.
        sys.path.insert(0, str(ROOT / "tools"))
        import fixes  # noqa: E402
        rows, seen = [], set()
        for name, store in stores.items():
            for r in fixes.mark_changes(before[name], store, "", "impact_backfill"):
                if r["id"] not in seen:
                    seen.add(r["id"])
                    r["reason"] = (marks.get(r["id"]) or {}).get("reason") or "표시를 고침"
                    rows.append(r)
        if rows:
            print(f"정정 기록 {fixes.append(rows)}건")
    print(f"표시 {len(marks)}건 확인, 파일 속 사실 {total}곳 {'바뀔 예정' if dry else '저장'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
