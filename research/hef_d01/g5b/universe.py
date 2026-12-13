"""HEF-D01 Gate 5-B 수집 모집단 확정 (DART 호출 0회).

기본 수집 식별자는 DART 법인 고유번호(corp_code). 종목코드는 관측 근거로만 붙인다.
입력(모두 저장소에 동결된 파일):
  KRX 상장 구간 (2015~)          out/gate5a/krx/krx_listing_intervals.csv
  일괄다운로드 관측 종목 (2015~)  out/gate3/identity_ledger.csv
  종목코드↔고유번호 등급          out/gate5a/identity_grades.csv
  DART 고유번호 전체 (2026-12-05) out/gate3/corpCode_20261205.zip
  기존 561개사 목록             research/m1-data:research/m1/out/company_info.json (인자로 경로 전달)
규칙:
  - 현재 corpCode 에 종목코드가 붙은 법인 → corp_code 확정(CURRENT_LINK_*), 등급은 identity_grades 그대로.
  - 종목코드가 corpCode 에 없는 과거 종목 → 이름 정확 일치 후보만 기록(NAME_EXACT_UNIQUE_CANDIDATE).
    후보는 '수집 대상 후보'일 뿐 법인 동일성 확정이 아니다. 후보의 공시 목록으로 관측 분기를 대조하기 전까지
    연구 연결 금지(identity_verified=False). 이름 후보가 여럿이거나 없으면 수집하지 않고 미확보 원장에 남긴다.
  - 지주회사·금융회사·SPAC 도 원천 수집에서 빼지 않는다.
  - 현재 corpCode 에 종목코드가 있으나 2015년 이후 KRX·일괄자료 관측이 없는 법인(코넥스·2015년 전 폐지 등)은
    낮은 우선순위(ADD_TARGET_CORPCODE_STOCK_ONLY)로 넣는다. 2015년 이후 공시가 없으면 목록 1회로 끝난다.
사용: python -I universe.py HEF_D01_OUT_DIR M1_COMPANY_INFO_JSON OUT_DIR
"""
import csv, collections, io, json, os, sys, zipfile
import xml.etree.ElementTree as ET


def norm(x):
    return (x or "").replace("(주)", "").replace("주식회사", "").replace(" ", "").upper()


def read(p):
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    src, ci_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
    existing561 = {v["corp_code"] for v in json.load(open(ci_path, encoding="utf-8")).values()}
    os.makedirs(out, exist_ok=True)
    krx = read(os.path.join(src, "gate5a/krx/krx_listing_intervals.csv"))
    bulk = read(os.path.join(src, "gate3/identity_ledger.csv"))
    grades = {r["stock_code"]: r for r in read(os.path.join(src, "gate5a/identity_grades.csv"))}
    z = zipfile.ZipFile(os.path.join(src, "gate3/corpCode_20261205.zip"))
    root = ET.fromstring(z.read("CORPCODE.xml"))
    corps = [{k: (e.findtext(k) or "").strip() for k in ("corp_code", "corp_name", "stock_code", "modify_date")} for e in root.iter("list")]
    by_stock = collections.defaultdict(list)
    by_name = collections.defaultdict(list)
    name_of = {}
    for c in corps:
        name_of[c["corp_code"]] = c["corp_name"]
        if c["stock_code"]:
            by_stock[c["stock_code"]].append(c["corp_code"])
        by_name[norm(c["corp_name"])].append(c["corp_code"])

    obs = collections.OrderedDict()  # stock_code -> 관측 정보

    def o(code):
        return obs.setdefault(code, {"names": set(), "krx_intervals": [], "bulk": None, "sources": set()})

    for r in krx:
        if r["end"] and r["end"] < "2015-01-01":
            continue
        x = o(r["stock_code"]); x["sources"].add("KRX_INTERVAL_2015+")
        x["names"].add(r["name"]); x["krx_intervals"].append(r)
    for r in bulk:
        x = o(r["stock_code"]); x["sources"].add("DART_BULK_OBS_2015+")
        x["names"].add(r["corp_name"]); x["bulk"] = r
    for code in by_stock:
        if code in obs:
            obs[code]["sources"].add("CORPCODE_CURRENT_STOCK")

    rows, firm = [], collections.OrderedDict()
    for code, x in obs.items():
        cur = by_stock.get(code, [])
        g = grades.get(code)
        cands, status = [], ""
        if len(cur) == 1:
            cands = cur
            status = "CURRENT_LINK_" + (g["grade"] if g else "UNGRADED")
        elif len(cur) > 1:
            cands, status = cur, "CURRENT_LINK_MULTIPLE"
        else:
            nm = set()
            for n in x["names"]:
                nm.update(by_name.get(norm(n), []))
            # 현재 종목코드가 붙은 다른 법인은 과거 종목의 후보에서 뺀다(다른 상장사와의 강제 연결 방지)
            nm = sorted(c for c in nm if not any(c in v for v in by_stock.values()) or True)
            nm_free = [c for c in nm if c not in {cc for v in by_stock.values() for cc in v}]
            if len(nm_free) == 1:
                cands, status = nm_free, "NAME_EXACT_UNIQUE_CANDIDATE"
            elif len(nm_free) > 1:
                cands, status = nm_free, "NAME_EXACT_AMBIGUOUS"
            else:
                status = "NO_CANDIDATE"
        b = x["bulk"] or {}
        listed_any = [i for i in x["krx_intervals"]]
        rows.append({
            "stock_code": code,
            "names_observed": "|".join(sorted(x["names"])),
            "sources": "|".join(sorted(x["sources"])),
            "krx_first_start": min((i["start"] for i in listed_any), default=""),
            "krx_last_end": "" if any(not i["end"] for i in listed_any) else max((i["end"] for i in listed_any), default=""),
            "krx_end_kinds": "|".join(sorted({i["end_kind"] for i in listed_any if i["end_kind"]})),
            "bulk_valid_from": b.get("valid_from", ""), "bulk_valid_to": b.get("valid_to", ""),
            "bulk_markets": b.get("markets", ""),
            "in561": b.get("in561", "false"),
            "link_status": status,
            "corp_code_candidates": "|".join(cands),
            "identity_grade_g5a": g["grade"] if g else "",
        })
        if len(cands) == 1 and status != "NAME_EXACT_AMBIGUOUS":
            f = firm.setdefault(cands[0], {"stock_codes": [], "statuses": set(), "in561": False, "names": set()})
            f["stock_codes"].append(code); f["statuses"].add(status); f["names"] |= x["names"]
            f["in561"] |= b.get("in561") == "true"

    with open(os.path.join(out, "G5B_STOCK_OBSERVATION_LEDGER.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

    # 법인(corp_code) 단위 모집단
    urows = []
    for cc in sorted({c for v in by_stock.values() for c in v} - set(firm)):
        firm[cc] = {"stock_codes": [c["stock_code"] for c in corps if c["corp_code"] == cc and c["stock_code"]],
                    "statuses": {"CORPCODE_STOCK_ONLY_NO_2015_OBS"}, "in561": False, "names": {name_of[cc]}}
    for cc, f in firm.items():
        st = f["statuses"]
        if cc in existing561:
            cls = "EXISTING_COLLECTED_561"
        elif any(s.startswith("CURRENT_LINK_VERIFIED") for s in st):
            cls = "ADD_TARGET_VERIFIED_LINK"
        elif st == {"CORPCODE_STOCK_ONLY_NO_2015_OBS"}:
            cls = "ADD_TARGET_CORPCODE_STOCK_ONLY"
        elif any(s.startswith("CURRENT_LINK") for s in st):
            cls = "ADD_TARGET_LINK_UNCONFIRMED"
        else:
            cls = "ADD_TARGET_IDENTITY_CANDIDATE"
        urows.append({
            "corp_code": cc, "dart_name_20261205": name_of.get(cc, ""),
            "stock_codes_observed": "|".join(sorted(f["stock_codes"])),
            "n_stock_codes": len(f["stock_codes"]),
            "names_observed": "|".join(sorted(f["names"])),
            "link_statuses": "|".join(sorted(st)),
            "universe_class": cls,
            "priority": {"EXISTING_COLLECTED_561": 1, "ADD_TARGET_VERIFIED_LINK": 1, "ADD_TARGET_LINK_UNCONFIRMED": 2,
                         "ADD_TARGET_IDENTITY_CANDIDATE": 2, "ADD_TARGET_CORPCODE_STOCK_ONLY": 3}[cls],
            "identity_verified": "True" if cls in ("EXISTING_COLLECTED_561", "ADD_TARGET_VERIFIED_LINK") else "False",
            "collect_raw": "True",
            "research_link_allowed": "False",
            "note": "원천 수집 전용. 연구 연결은 재감사 전까지 금지",
        })
    unresolved = [r for r in rows if r["link_status"] in ("NAME_EXACT_AMBIGUOUS", "NO_CANDIDATE", "CURRENT_LINK_MULTIPLE")]
    with open(os.path.join(out, "G5B_TARGET_UNIVERSE.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(urows[0])); w.writeheader(); w.writerows(urows)
    with open(os.path.join(out, "G5B_IDENTITY_UNRESOLVED.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(unresolved)
    dup_corp = {cc: f["stock_codes"] for cc, f in firm.items() if len(f["stock_codes"]) > 1}
    s = {
        "dart_calls": 0,
        "stock_codes_observed": len(rows),
        "stock_code_link_status": dict(collections.Counter(r["link_status"] for r in rows)),
        "corp_codes_in_universe": len(urows),
        "universe_class": dict(collections.Counter(r["universe_class"] for r in urows)),
        "corp_codes_with_multiple_stock_codes": len(dup_corp),
        "existing_561_found": len(existing561 & set(firm)), "existing_561_total": len(existing561),
        "stock_codes_unresolved_not_collected": len(unresolved),
        "sources": sorted({s for r in rows for s in r["sources"].split("|")}),
    }
    json.dump(s, open(os.path.join(out, "G5B_UNIVERSE_SUMMARY.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(s, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
