"""Expand only after three independent receipt-based TTM benchmarks pass."""
import json
from pathlib import Path

BENCHMARKS={"semco":1009278667000,"glovis":887865391000,"shinheung":64065528000}

def decision(data):
    rows=data["rows"]
    found={r["id"]:r for r in rows}
    ok=(len(rows)==len(found)==12 and all(
        found.get(cid,{}).get("status")=="CANDIDATE" and
        found[cid].get("candidate",{}).get("ttm_won")==value
        for cid,value in BENCHMARKS.items()) and not any(
        str(r.get("reason","")).startswith("FETCH_OR_VALIDATION_") for r in rows))
    return {"expand":ok,"benchmarks":{cid:found.get(cid,{}).get("candidate",{}).get("ttm_won")
            for cid in BENCHMARKS},"expected":BENCHMARKS}

if __name__=="__main__":
    import os
    report=decision(json.loads(Path("dna-batch.json").read_text()))
    print("DNA_EXPANSION_GATE "+json.dumps(report),flush=True)
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        f.write("expand="+str(report["expand"]).lower()+"\n")
