"""Replay the exact 14 archived source files, not a fresh DART download."""
import json
from pathlib import Path
from tools.dna_xml_capture import replay, Q3, TARGETS, sha
from tools.dna_note_layout_probe import read_primary
from tools.dart_document_notes import extract_document

SOURCE_COMMIT="fe8c5589253550bee8ea5b771c51caa313ad152a"
SOURCE_RUN="46576544831"

def main():
    out=Path("dna-xml-capture")
    manifest=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
    assert manifest["commit"]==SOURCE_COMMIT and str(manifest["run_id"])==SOURCE_RUN
    rows=manifest["rows"]
    assert len(rows)==14 and {(r["id"],r["report"]) for r in rows}=={(cid,rep) for cid in TARGETS for rep in ("11014","11011")}
    assert all(r["status"]=="DIAGNOSED" for r in rows)
    for r in rows:
        if r["report"]=="11014":assert r["receipt"]==Q3[r["id"]]
        assert Path(r["layout"]).name==r["layout"]
        assert sha((out/r["layout"]).read_bytes())==r["layout_sha256"]
    results=replay(out,manifest)
    by={}
    details=[]
    for rec in rows:
        blob=(out/rec["archive"]).read_bytes()
        raw,member=read_primary(blob,rec["receipt"])
        assert sha(raw)==rec["primary_sha256"] and member==rec["member"]
        result=extract_document(blob,scope=rec["scope"],anchors=rec["anchors"],receipt=rec["receipt"])
        values={p:v["value"] for p,v in result.get("periods",{}).items()}
        compact={"id":rec["id"],"report":rec["report"],"receipt":rec["receipt"],"status":result["status"],
                 "reason":result.get("reason"),"values":values,
                 "proofs":{p:v.get("rou_inclusion_evidence",{}).get("method") if v.get("rou_inclusion_evidence") else None for p,v in result.get("periods",{}).items()},
                 "asset_classes":result.get("asset_class_summary",[])[:12],
                 "layout":result.get("asset_layout_diagnostics",[])[:8]}
        details.append(compact)
        print("SOURCE_REPLAY_DETAIL "+json.dumps({k:v for k,v in compact.items() if k!="layout"},ensure_ascii=False),flush=True)
        by[(rec["id"],rec["report"])]=compact
        if rec["baseline"]["status"]=="OK":
            assert result["status"]=="OK" and values==rec["baseline"]["values"],"baseline regression"
    restored=[]
    for cid in TARGETS:
        q,a=by[(cid,"11014")],by[(cid,"11011")]
        if q["status"]==a["status"]=="OK":
            ttm=q["values"]["current"]+a["values"]["current"]-q["values"]["prior"]
            assert ttm>=0
            restored.append({"id":cid,"ttm_won":ttm})
    summary={"source_run":SOURCE_RUN,"documents":len(rows),"ok_documents":sum(r["status"]=="OK" for r in details),
             "baseline_ok_documents":sum(r["baseline"]["status"]=="OK" for r in rows),
             "complete_ttm_candidates":restored,"automatic_approvals":0}
    Path("dna-source-replay-results.json").write_text(json.dumps({"summary":summary,"details":details,"replay":results},ensure_ascii=False,indent=2),encoding="utf-8")
    print("SOURCE_REPLAY_SUMMARY "+json.dumps(summary,ensure_ascii=False),flush=True)

if __name__=="__main__":main()
