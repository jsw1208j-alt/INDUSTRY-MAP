"""xbrl_probe 결과를 저장된 원본 zip 으로 다시 파싱해 비교 (DART 호출 없음). 입력 research/m1/out/xbrl_probe.json + research/m1/raw/xbrl/*.zip
출력 research/m1/out/xbrl_probe_analysis.json"""
import json
from collections import Counter
from pathlib import Path
import xbrl_probe as P

O = Path("research/m1/out")


def rel(a, b):
    if a is None or b is None:
        return None
    return 0.0 if a == b else abs(a - b) / max(abs(a), abs(b), 1)


def main(job=None):
    raw = Path((job or {}).get("raw_dir", "research/m1/raw/xbrl"))
    d = json.loads((O / "xbrl_probe.json").read_text(encoding="utf-8"))
    st = Counter(); rows = []
    for co, r in d["companies"].items():
        if co.startswith("_"):
            continue
        for s in r["steps"]:
            pur = s.get("purpose"); st[pur + ":attempt_planned"] += 1
            if not s.get("rcept_no"):
                st[pur + ":skip:" + s.get("why", "")] += 1; continue
            st[pur + ":called"] += 1
            if not s.get("ok"):
                st[pur + ":fail:" + (s.get("why") or "")[:40]] += 1; continue
            zp = raw / ("%s_%s.zip" % (co, s["rcept_no"]))
            y, mm = s["period"].split(".")
            p = P.parse_xbrl(zp.read_bytes(), int(y), mm)
            facts = p["facts"]
            # 연결 우선(명시 연결 → 기본 문맥 연결 추정 → 별도)
            sc = next((x for x in ("CFS", "DEFAULT_CFS", "OFS", "DEFAULT_UNKNOWN") if x in facts), None)
            f = facts.get(sc) or {}
            has_rev, has_op = "rev_q" in f, "op_q" in f
            st[pur + ":rev_found"] += has_rev; st[pur + ":op_found"] += has_op
            st[pur + ":label_based"] += bool(p.get("label_based"))
            for fl in p.get("flags", []):
                st["flag:" + fl.split(":")[0]] += 1
            row = {"co": co, "purpose": pur, "period": s["period"], "rcept_no": s["rcept_no"], "sha256": s.get("sha256"),
                   "scopes": sorted(facts), "facts": facts, "label_based": p.get("label_based"),
                   "flags": p.get("flags"), "units": p.get("units"), "instance": p.get("instance")}
            c = s.get("compare")
            if c:
                bfs = c.get("book_fs")
                # 장부와 같은 회계범위 문맥으로 대조 (CFS ↔ CFS/DEFAULT_CFS, OFS ↔ OFS)
                cand = [x for x in (("CFS", "DEFAULT_CFS") if bfs == "CFS" else ("OFS",)) if x in facts]
                xf = facts.get(cand[0]) if cand else {}
                if pur == "c_vs_original":
                    br, bo = c.get("c_rev_prev_q"), c.get("c_op_prev_q")
                else:
                    br, bo = c.get("b_rev_q"), c.get("b_op_q")
                xr, xo = (xf or {}).get("rev_q"), (xf or {}).get("op_q")
                row["compare"] = {"book_fs": bfs, "xbrl_scope": cand[0] if cand else None, "book_rev": br, "xbrl_rev": xr,
                                  "book_op": bo, "xbrl_op": xo, "rev_rel_diff": rel(br, xr), "op_rel_diff": rel(bo, xo)}
                if br is not None and xr is not None:
                    st[pur + ":rev_compared"] += 1; st[pur + ":rev_equal"] += br == xr
                if bo is not None and xo is not None:
                    st[pur + ":op_compared"] += 1; st[pur + ":op_equal"] += bo == xo
                if not cand:
                    st[pur + ":scope_not_in_original"] += 1
                    other = next(iter(facts.values()), {})
                    row["compare"]["other_scope_equal_rev"] = other.get("rev_q") == br if br is not None else None
            rows.append(row)
    out = {"calls": d["calls"], "cap": d["cap"], "seed": d["seed"], "risk": d["risk"], "random": d["random"],
           "stats": dict(sorted(st.items())), "rows": rows}
    (O / "xbrl_probe_analysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out["stats"], ensure_ascii=False, indent=0))


if __name__ == "__main__":
    main()
