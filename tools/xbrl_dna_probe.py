"""Read-only XBRL comparison for known DART missing-D&A cases.

Never writes cards, prints raw exceptions, or exposes the API key.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_cards as bc
from tools.dart_xbrl_notes import recover_ttm
from tools.dart_document_notes import recover_document

IDS = ("semco", "glovis", "lxsemi", "himart", "kcc")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        print("DOCUMENT_PROBE_SUMMARY " + json.dumps({"status": "NO_DART_KEY"}))
        return
    d = bc.Dart(key, pause=0.3)
    try:
        corp = d.corp_codes()
    except Exception as exc:
        print("XBRL_PROBE_SUMMARY " + json.dumps({"status": "CORP_CODE_FETCH_FAILED", "type": type(exc).__name__}))
        return
    index = load(ROOT / "data/cards/index.json")["cards"]
    results = []
    for cid in IDS:
        item = {"id": cid}
        try:
            fin = load(ROOT / "data/cards" / (cid + ".json"))["_fin"]
            code = corp.get(str(index[cid]["code"]).zfill(6))
            if not code or fin.get("ttm", {}).get("end") != "3Q26":
                raise ValueError("unexpected company or period")
            scope = "CFS" if fin["fs_word"] == "연결" else "OFS"
            def full(year, report):
                data = d.get("fnlttSinglAcntAll.json", corp_code=code, bsns_year=year, reprt_code=report, fs_div=scope)
                if not data.get("list"):
                    raise ValueError("missing full report")
                return data["list"]
            cr, ar = full("2026", "11014"), full("2025", "11011")
            cur, annual = bc.extract_all(cr), bc.extract_all(ar)
            item.update(scope=scope, stored_ttm_eok=fin.get("ttm", {}).get("dna"),
                        body_ttm_won=bc.ttm_from(cur, annual, False).get("dna"))
            item["recovery"] = recover_ttm(d, current_rows=cr, annual_rows=ar, current=cur,
                                           annual=annual, year="2026", report="11014", scope=scope)
            item["document_recovery"] = recover_document(d, current_rows=cr, annual_rows=ar,
                current=cur, annual=annual, year="2026", report="11014", scope=scope)
            item["status"] = item["document_recovery"]["status"]
            print("DOCUMENT_PROBE_ROW " + json.dumps({"id":cid, "document":item["document_recovery"]},
                   ensure_ascii=False), flush=True)
            # Compact operational log; full non-secret evidence in artifact.
            diagnostic = item["recovery"]
            def summary(report):
                if not report:
                    return None
                return {"status": report.get("status"), "reason": report.get("reason"),
                        "periods": {k: {"status": v.get("status"), "reason": v.get("reason"),
                                        "value": v.get("value")} for k, v in report.get("periods", {}).items()},
                        "extensions": report.get("candidate_extension_concepts", [])[:20]}
            print("XBRL_PROBE_ROW " + json.dumps({"id": cid, "status": item["status"],
                "body_ttm_won": item["body_ttm_won"], "reason": diagnostic.get("reason"),
                "xbrl_ttm_won": diagnostic.get("ttm"), "current": summary(diagnostic.get("current")),
                "annual": summary(diagnostic.get("annual"))}, ensure_ascii=False), flush=True)
        except Exception as exc:
            item.update(status="FETCH_OR_INPUT_FAILED", error_type=type(exc).__name__)
            print("XBRL_PROBE_ROW " + json.dumps(item, ensure_ascii=False), flush=True)
        results.append(item)
    summary = {"status": "COMPLETE", "sample": len(results),
               "verified": sum(x["status"] == "OK" for x in results),
               "recovered": sum(x["status"] == "OK" and x.get("body_ttm_won") is None for x in results),
               "hold": sum(x["status"] == "HOLD" for x in results),
               "fetch_or_input_failed": sum(x["status"] == "FETCH_OR_INPUT_FAILED" for x in results)}
    print("XBRL_PROBE_SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
    Path("xbrl-dna-probe.json").write_text(json.dumps({"summary": summary, "rows": results}, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


if __name__ == "__main__":
    main()
