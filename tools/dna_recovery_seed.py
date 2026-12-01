"""Build the independently checked Samsung recovery into a research-only ledger.
Evidence was transcribed from the successful real DART run. Not an input to extraction.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from tools.dna_recovery_ledger import candidate,approve,coverage,overlay

def build(book,evidence,at):
    if evidence["id"]!="semco" or evidence["source"]["run_id"]!=46554379434:
        raise ValueError("unreviewed evidence")
    snap=book["semco"][-1]
    record=candidate("semco",snap,evidence["scope"],evidence["result"],
                     evidence["observed_at"],evidence["source"],evidence["anchors"])
    if record["ttm_won"]!=evidence["expected_ttm_won"] or record["ttm_won"]!=1009278667000:
        raise ValueError("benchmark mismatch")
    ledger=[]
    approve(ledger,record,at,"Actual DART run 46554379434; matched independently transcribed note values")
    return ledger,coverage(book,ledger,at)

def main():
    book=json.loads((ROOT/"data/fin_snap.json").read_text(encoding="utf-8"))["cos"]
    e=json.loads((ROOT/"lab/valuation-v040-data/semco-recovery-evidence.json").read_text(encoding="utf-8"))
    at=datetime.now(timezone.utc).isoformat()
    ledger,summary=build(book,e,at)
    output={"schema":1,"ledger":ledger,"coverage":summary}
    Path("dna-approved-ledger.json").write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
    print("APPROVED_LEDGER "+json.dumps(output,ensure_ascii=False),flush=True)
if __name__=="__main__":
    main()
