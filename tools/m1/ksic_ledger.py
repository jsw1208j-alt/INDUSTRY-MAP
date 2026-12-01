"""KSIC 연구용 산업분류 원장 (기업당 주 업종 1개). 원천: DART 기업개황 induty_code (현재 값, 관측 시각 seen_at).
과거 분류는 복원되지 않았다 → 모든 과거 시점에 '현재 분류 기반'(ksic_basis=current) 표시. 다음 관측부터 이력(history)에 쌓는다.
동료 집단 계층: ksic3 → ksic2 → 대분류(section) → 같은 템플릿 전체. 한다리 35개 공급망 체인은 건드리지 않는다."""
import json
from pathlib import Path
SECTIONS = [("A", 1, 3), ("B", 5, 8), ("C", 10, 34), ("D", 35, 35), ("E", 36, 39), ("F", 41, 42), ("G", 45, 47), ("H", 49, 52),
            ("I", 55, 56), ("J", 58, 63), ("K", 64, 66), ("L", 68, 68), ("M", 70, 73), ("N", 74, 76), ("O", 84, 84), ("P", 85, 85),
            ("Q", 86, 87), ("R", 90, 91), ("S", 94, 96)]


def section(code2):
    try:
        n = int(code2)
    except (TypeError, ValueError):
        return None
    return next((s for s, a, b in SECTIONS if a <= n <= b), None)


def build(info, old=None):
    old = old or {}
    out = {}
    for cid, v in sorted(info.items()):
        code = (v.get("induty_code") or "").strip()
        rec = {"corp_code": v.get("corp_code"), "induty_code": code or None, "ksic2": code[:2] or None,
               "ksic3": code[:3] if len(code) >= 3 else None, "section": section(code[:2]),
               "acc_mt": v.get("acc_mt"), "dec_fy": v.get("acc_mt") == "12", "market": v.get("corp_cls"),
               "ksic_basis": "current", "source": "DART company.json induty_code", "observed_at": v.get("seen_at"),
               "history": list((old.get(cid) or {}).get("history") or [])}
        if not rec["history"] or rec["history"][-1].get("induty_code") != rec["induty_code"]:
            rec["history"].append({"induty_code": rec["induty_code"], "observed_at": rec["observed_at"]})
        out[cid] = rec
    return out


def main(job):
    info = json.loads(Path("research/m1/out/company_info.json").read_text(encoding="utf-8"))
    p = Path("research/m1/out/ksic_ledger.json")
    old = json.loads(p.read_text(encoding="utf-8")).get("rows") if p.exists() else None
    rows = build(info, old)
    p.write_text(json.dumps({"about": __doc__.strip(), "rows": rows}, ensure_ascii=False, indent=0), encoding="utf-8")
    print("KSIC 원장", len(rows))


if __name__ == "__main__":
    main({})
