"""Bounded, read-only DART D&A recovery. Writes candidates to an artifact, never cards.
Default: twelve known missing 3Q26 firms. Full batches are opt-in, max 24 firms/run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
import build_cards as bc
from tools.dart_document_notes import recover_document, all_anchors, anchor_details
from tools.dna_recovery_ledger import candidate

PILOT=("semco","abl","contec","dongbu","glovis","himart","interflex","kohyoung","lxsemi","pumtech","shinheung","taihan")


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def eligible(book):
    return sorted(cid for cid,rr in book.items() if rr and rr[-1].get("src")=="dart"
                  and rr[-1].get("end")=="3Q26" and rr[-1].get("ttm",{}).get("dna") is None)


def targets(book, shard=None, size=20):
    ids=eligible(book)
    if shard is None:
        return [cid for cid in PILOT if cid in ids]
    if not 1<=size<=24 or shard<0:
        raise ValueError("bad batch bounds")
    return ids[shard*size:(shard+1)*size]


def run_one(cid, book, index, corp, dart, source):
    item={"id":cid,"status":"HOLD"}
    try:
        snap=book[cid][-1]
        fin=load(ROOT/"data/cards"/(cid+".json"))["_fin"]
        if fin.get("ttm",{}).get("end")!=snap["end"] or fin.get("filed")!=snap["t"]:
            raise ValueError("card/snapshot mismatch")
        scope={"연결":"CFS","별도":"OFS"}[fin["fs_word"]]
        code=corp[str(index[cid]["code"]).zfill(6)]
        def full(year,report):
            rows=dart.get("fnlttSinglAcntAll.json",corp_code=code,bsns_year=year,
                          reprt_code=report,fs_div=scope).get("list",[])
            if not rows:
                raise ValueError("missing full statements")
            return rows
        cr,ar=full("2026","11014"),full("2025","11011")
        cur,annual=bc.extract_all(cr),bc.extract_all(ar)
        a={"current":all_anchors(cr,"thstrm_amount"),"prior_ytd":all_anchors(cr,"frmtrm_amount"),
           "prior_annual":all_anchors(ar,"thstrm_amount")}
        item["anchor_sources"]={"current":anchor_details(cr,"thstrm_amount"),
                                "prior_ytd":anchor_details(cr,"frmtrm_amount"),
                                "prior_annual":anchor_details(ar,"thstrm_amount")}
        result=recover_document(dart,current_rows=cr,annual_rows=ar,current=cur,annual=annual,
                                year=2026,report="11014",scope=scope)
        item.update(scope=scope,reason=result.get("reason"),recovery=result,anchors=a)
        if result["status"]=="OK":
            item["candidate"]=candidate(cid,snap,scope,result,datetime.now(timezone.utc).isoformat(),source,a)
            item["status"]="CANDIDATE"
        if result.get("reason") in {"MISSING_CASH_GENERATED_ANCHOR","MISSING_RECONCILIATION_ANCHOR"}:
            item["cf_names"]=[{"name":x.get("account_nm"),"account_id":x.get("account_id"),
                               "cur":x.get("thstrm_amount"),"prior":x.get("frmtrm_amount")}
                              for x in cr if x.get("sj_div")=="CF" and
                              any(k in str(x.get("account_nm","")) for k in ("영업","창출","조정","현금의 유출 없는"))]
    except Exception as e:
        item.update(status="HOLD",reason="FETCH_OR_VALIDATION_"+type(e).__name__)
    print("DNA_BATCH_ROW "+json.dumps({"id":cid,"status":item["status"],"reason":item.get("reason"),
          "ttm_won":item.get("candidate",{}).get("ttm_won"),
          "cf_names":item.get("cf_names",[]),
          "document_reason":(item.get("recovery",{}).get("current") or {}).get("reason"),
          "diagnostics":(item.get("recovery",{}).get("current") or {}).get("diagnostics",[])[:12],
          "annual_reason":(item.get("recovery",{}).get("annual") or {}).get("reason"),
          "annual_diagnostics":(item.get("recovery",{}).get("annual") or {}).get("diagnostics",[])[:12],
          "asset_class_summary":(item.get("recovery",{}).get("current") or {}).get("asset_class_summary",[])[:20],
          "annual_asset_class_summary":(item.get("recovery",{}).get("annual") or {}).get("asset_class_summary",[])[:20],
          "asset_layout_diagnostics":(item.get("recovery",{}).get("current") or {}).get("asset_layout_diagnostics",[])[:30],
          "annual_asset_layout_diagnostics":(item.get("recovery",{}).get("annual") or {}).get("asset_layout_diagnostics",[])[:30],
          "anchors":item.get("anchors")},ensure_ascii=False),flush=True)
    return item


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--shard",type=int)
    p.add_argument("--size",type=int,default=20)
    args=p.parse_args()
    key=os.environ.get("DART_API_KEY","").strip()
    if not key:
        raise SystemExit("NO_DART_KEY")
    book=load(ROOT/"data/fin_snap.json")["cos"]
    index=load(ROOT/"data/cards/index.json")["cards"]
    ids=targets(book,args.shard,args.size)
    d=bc.Dart(key,pause=.4)
    try:
        corp=d.corp_codes()
    except Exception as e:
        raise SystemExit("CORP_CODE_FETCH_FAILED_"+type(e).__name__) from None
    source={"run_id":os.environ.get("GITHUB_RUN_ID","local"),"commit":os.environ.get("GITHUB_SHA","local")}
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda cid:run_one(cid,book,index,corp,d,source),ids))
    summary={"attempted":len(results),"candidates":sum(x["status"]=="CANDIDATE" for x in results),
             "hold":sum(x["status"]=="HOLD" for x in results),"eligible_calendar_q3":len(eligible(book))}
    print("DNA_BATCH_SUMMARY "+json.dumps(summary),flush=True)
    Path("dna-batch.json").write_text(json.dumps({"summary":summary,"rows":results},ensure_ascii=False,indent=2),encoding="utf-8")

if __name__=="__main__":
    main()
