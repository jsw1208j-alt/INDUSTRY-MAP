"""HEF-T01 LISTING-UNIVERSE 최종 측정: 회원사 규모·업종대에서 기간 중 퇴출률과 사유 (한국·미국)"""
import json, sys, collections
O = sys.argv[1]
J = lambda n: json.load(open(f"{O}/{n}"))
d2, why, band = J("delist2.json"), J("delist_why.json")["kr_why"], J("delist_band.json")["still"]
try:
    usb = J("us_band.json")
except FileNotFoundError:
    usb = None
uschk = J("delist_why.json").get("us_check") or {}
k2 = lambda s: (s or "")[:2]
STRONG_D = {"감사의견", "자본잠식", "회생절차", "상장폐지사유발생", "부도", "파산"}
STRONG_M = {"공개매수", "주식교환", "자진상장폐지", "상장폐지신청", "합병", "포괄적", "주식이전", "매도청구"}
def kind(w):
    d = bool(STRONG_D & set(w["distress_terms"])); m = bool(STRONG_M & set(w["ma_terms"]))
    return "부실" if d and not m else "인수합병·자진" if m and not d else "혼재" if d and m else "판단 불가"
yrs = 3.42
UNIT_ERR = {"ODP Corp", "CapStar Financial Holdings, Inc.", "Inozyme Pharma, Inc."}  # frames 값이 1,000배 단위로 신고됨                                              # 2023-07-01 ~ 2026-12-03
# ── 한국
mem = {k: v for k, v in d2["kr"]["members"].items() if isinstance(v, dict) and (v.get("size") or {}).get("assets")}
ma = sorted(v["size"]["assets"] for v in mem.values())
p10 = ma[len(ma) // 10]
mind = collections.Counter(k2(v.get("ind")) for v in mem.values())
gone = d2["kr"]["gone"]
def kr_rate(thr):
    E = {cc: g for cc, g in gone.items() if (g.get("size") or {}).get("assets", -1) >= thr and k2(g.get("ind")) in mind}
    S_mem = sum(1 for v in mem.values() if v["size"]["assets"] >= thr)
    S_non = sum(1 for v in band.values() if (v.get("assets") or -1) >= thr and k2(v.get("ind")) in mind)
    kinds = collections.Counter(kind(why[cc]) for cc in E)
    n = len(E) + S_mem + S_non
    return {"threshold_억": round(thr / 1e8), "exits": len(E), "survivors_members": S_mem, "survivors_nonmembers": S_non,
            "exit_rate": round(len(E) / n, 4), "annual": round(1 - (1 - len(E) / n) ** (1 / yrs), 4),
            "by_kind": dict(kinds), "distress_rate": round(kinds.get("부실", 0) / n, 4),
            "exits_list": sorted(((g["n"], g["l"], round(g["size"]["assets"] / 1e8), kind(why[cc])) for cc, g in E.items()), key=lambda x: -x[2])}
kr = {"members_sized": len(ma), "member_assets_p10_억": round(p10 / 1e8),
      "all_sizes": {"exits": len(gone), "by_kind": dict(collections.Counter(kind(why[cc]) for cc in gone)),
                    "listed_in_window": d2["kr"]["with_stock_code"]},
      "band_p10": kr_rate(p10), "band_median": kr_rate(ma[len(ma) // 2])}
# ── 미국
us = {}
if usb:
    p10u = usb["p10"]; sic = usb["sic"]
    msic = collections.Counter(str(v.get("sic") or "")[:2] for c, v in (d2["us"].get("sic") or {}).items()
                               if int(c) in set((d2["us"].get("member_cik") or {}).values()))
    real = {}
    for c, v in uschk.items():
        vals = sorted(x for x in (v.get("floats") or {}).values() if x and x > 0)
        f = (vals[0] if vals and vals[-1] / vals[0] > 10 else vals[len(vals) // 2]) if vals else None
        unit_err = f and f > 1e11 and (v.get("name") or "") in UNIT_ERR   # 수동 확인: 시총 10억 달러 안팎 소형사
        why_out = ("Form 15 없음(채권·우선주 상장폐지)" if not v.get("form15") else
                   "단위 오류(수동 확인)" if unit_err else
                   "지주사 재편" if "BlackRock Finance" in (v.get("name") or "") else
                   "규모 미달(단위 오류 보정 뒤)" if not f or f < p10u else None)
        real[c] = {"name": v.get("name"), "float_bn": round(f / 1e9, 1) if f else None, "form15": v.get("form15"),
                   "sic2": str((d2["us"]["sic"].get(c) or {}).get("sic") or "")[:2], "excluded": why_out}
    E = {c: r for c, r in real.items() if not r["excluded"] and r["sic2"] in msic}
    S = sum(1 for c in usb["big"] if str(sic.get(c) or "")[:2] in msic) - len(E)
    us = {"float_p10_bn": round(p10u / 1e9, 1), "candidates": len(real),
          "excluded": dict(collections.Counter(r["excluded"] for r in real.values() if r["excluded"])),
          "exits": len(E), "survivors_est": S, "exit_rate": round(len(E) / (len(E) + S), 4) if S > 0 else None,
          "annual": round(1 - (1 - len(E) / (len(E) + S)) ** (1 / yrs), 4) if S > 0 else None,
          "exits_list": sorted(((r["name"], r["form15"], r["float_bn"]) for r in E.values()), key=lambda x: -(x[2] or 0)),
          "sic_coverage": f'{len(sic)}/{len(usb["big"])}'}
print(json.dumps({"kr": kr, "us": us}, ensure_ascii=False, indent=1))
