"""Aggregate full-cohort read-only results without approving or mutating data."""
import json
from pathlib import Path
from tools.dna_recovery_batch import eligible

def aggregate(book, batches):
    wanted=set(eligible(book))
    rows={}
    for batch in batches:
        for row in batch["rows"]:
            cid=row["id"]
            if cid not in wanted or cid in rows:
                raise ValueError("unexpected or duplicate company")
            rows[cid]=row
    if set(rows)!=wanted:
        raise ValueError("incomplete cohort")
    candidates=[r["candidate"] for r in rows.values() if r["status"]=="CANDIDATE"]
    hold=[{"id":r["id"],"reason":r.get("reason"),"detail":r.get("recovery",{})}
          for r in rows.values() if r["status"]!="CANDIDATE"]
    existing=sum(1 for rr in book.values() if rr and rr[-1].get("src")=="dart" and rr[-1].get("ttm",{}).get("dna") is not None)
    return {"summary":{"eligible":len(wanted),"attempted":len(rows),"candidates":len(candidates),
            "hold":len(hold),"existing_dart":existing,"potential_coverage":existing+len(candidates),
            "automatic_approvals":0},"candidates":candidates,"hold":hold}

if __name__=="__main__":
    book=json.loads(Path("data/fin_snap.json").read_text())["cos"]
    batches=[json.loads(p.read_text()) for p in Path("dna-full").glob("*/dna-batch.json")]
    result=aggregate(book,batches)
    Path("dna-full-report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("DNA_FULL_SUMMARY "+json.dumps(result["summary"]),flush=True)
