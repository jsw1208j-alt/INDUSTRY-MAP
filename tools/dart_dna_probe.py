"""Read-only paired DART statement audit. Never prints credentials or raw exceptions."""
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_cards as new

IDS = ("semco", "abl", "contec", "dongbu", "glovis", "himart", "interflex",
       "kohyoung", "lxsemi", "pumtech", "shinheung", "taihan", "kcc", "shinhan", "jyp")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        print(json.dumps({"status": "NO_DART_KEY"}))
        return
    spec = importlib.util.spec_from_file_location("baseline_cards", sys.argv[1])
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    d = new.Dart(key, pause=0.2)
    index = read_json(ROOT / "data/cards/index.json")["cards"]
    try:
        corp = d.corp_codes()
    except Exception as exc:
        print(json.dumps({"status": "CORP_CODE_FETCH_FAILED", "error_type": type(exc).__name__}))
        return
    results = []
    for cid in IDS:
        card = read_json(ROOT / "data/cards" / (cid + ".json"))
        fin = card["_fin"]
        scope = "CFS" if fin["fs_word"] == "연결" else "OFS"
        code = corp.get(str(index[cid]["code"]).zfill(6))
        result = {"id": cid, "scope": scope, "stored_ttm": fin.get("ttm", {}).get("dna")}
        try:
            if not code:
                raise ValueError("missing corporate code")
            if fin.get("ttm", {}).get("end") != "3Q26":
                raise ValueError("unexpected reference quarter")
            def fetch(year, report):
                data = d.get("fnlttSinglAcntAll.json", corp_code=code, bsns_year=year,
                             reprt_code=report, fs_div=scope)
                rows = data.get("list") or []
                if not rows:
                    raise ValueError("missing report")
                return rows
            cur, annual = fetch("2026", "11014"), fetch("2025", "11011")
            o, a = old.extract_all(cur), old.extract_all(annual)
            n, b = new.extract_all(cur), new.extract_all(annual)
            result.update({
                "old_ttm_won": old.ttm_from(o, a, False).get("dna"),
                "new_ttm_won": new.ttm_from(n, b, False).get("dna"),
                "old_current_won": o.get("dna"),
                "new_current_won": n.get("dna"),
                "new_current_diagnostic": n.get("_dna_audit"),
                "new_annual_diagnostic": b.get("_dna_audit"),
                "current_cf_dna_names": sorted({r.get("account_nm", "") for r in cur
                    if r.get("sj_div") == "CF" and ("상각" in r.get("account_nm", "") or "Depreciation" in r.get("account_id", ""))}),
                "annual_cf_dna_names": sorted({r.get("account_nm", "") for r in annual
                    if r.get("sj_div") == "CF" and ("상각" in r.get("account_nm", "") or "Depreciation" in r.get("account_id", ""))}),
                "status": "COMPARED",
            })
        except Exception as exc:
            result.update(status="FETCH_OR_INPUT_FAILED", error_type=type(exc).__name__)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    ok = [r for r in results if r["status"] == "COMPARED"]
    summary = {"status": "COMPLETE", "sample": len(IDS), "compared": len(ok),
        "old_present": sum(r["old_ttm_won"] is not None for r in ok),
        "new_present": sum(r["new_ttm_won"] is not None for r in ok),
        "recovered": sum(r["old_ttm_won"] is None and r["new_ttm_won"] is not None for r in ok),
        "withheld": sum(r["old_ttm_won"] is not None and r["new_ttm_won"] is None for r in ok)}
    print("DART_PROBE_SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
    Path("dart-dna-probe.json").write_text(json.dumps({"summary": summary, "rows": results}, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


if __name__ == "__main__":
    main()
