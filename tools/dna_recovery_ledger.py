"""Append-only research overlay for recovered DART D&A. Never edits fin_snap.json.

A recovery is not known to the model before observed_at, even if the underlying
filing was public earlier. Explicit approval is required for an as-of overlay.
"""
import copy
from tools.dna_rou_evidence import reviewed_proof
from tools.dna_accounting_proofs import valid_asset_proof,valid_split_proof,valid_rounding_proof
from tools.dna_materiality import POLICY, within, comparison
from tools.dna_asset_coverage import valid_coverage
import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_EVEN


def stamp(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("timezone required")
    return d


def digest(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def candidate(cid, snap, scope, result, observed_at, source, anchors):
    if not isinstance(cid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", cid):
        raise ValueError("bad company")
    if snap.get("src") != "dart" or snap.get("cur") != "KRW" or scope not in {"CFS", "OFS"}:
        raise ValueError("unsupported source")
    if snap.get("ttm", {}).get("dna") is not None:
        raise ValueError("existing data must not be overwritten")
    if snap.get("end") != "3Q26":
        raise ValueError("only calendar 3Q26 in this batch")
    if result.get("status") != "OK" or result.get("reason") != "VERIFIED_DOCUMENT":
        raise ValueError("unverified recovery")
    observed = stamp(observed_at)
    groups = {}
    for key, report, period in (("current", result["current"], "current"),
                                ("prior_ytd", result["current"], "prior"),
                                ("prior_annual", result["annual"], "current")):
        receipt = report.get("receipt", "")
        if report.get("status") != "OK" or report.get("scope") != scope or not re.fullmatch(r"\d{14}", receipt):
            raise ValueError("receipt or scope")
        date = f"{receipt[:4]}-{receipt[4:6]}-{receipt[6:8]}"
        if observed.date().isoformat() < date:
            raise ValueError("future filing")
        if key != "prior_annual" and date != snap["t"]:
            raise ValueError("different filing vintage")
        if key == "prior_annual" and date[:4] != "2026":
            raise ValueError("unexpected annual filing vintage")
        p = report["periods"][period]
        comp = p["components"]
        if set(comp) not in ({"dep","rou","amort"},{"dep","rou","amort","ip"},
                             {"dep_incl_rou","amort"},{"dep_incl_rou","amort","ip"},{"dep_incl_rou_ip","amort"}):
            raise ValueError("incomplete components")
        if any(type(v) is not int or v < 0 for v in comp.values()):
            raise ValueError("invalid amount")
        proof = p.get("rou_inclusion_evidence")
        if proof is not None and proof.get("method")=="asset_class_coverage_v1":
            label="dep_incl_rou_ip" if "dep_incl_rou_ip" in comp else "dep_incl_rou"
            if label not in comp or not valid_coverage(proof,receipt,scope,period,comp[label],comp.get("ip")):
                raise ValueError("unverified asset class coverage")
            if ("ip" in proof["includes"]) != (label=="dep_incl_rou_ip"):
                raise ValueError("asset coverage label mismatch")
        elif proof is not None and ("dep_incl_rou" not in comp or
                (reviewed_proof(receipt,scope,period,comp["dep_incl_rou"]) != proof and
                 not valid_asset_proof(proof,receipt,scope,period,comp["dep_incl_rou"]))):
            raise ValueError("unverified ROU evidence")
        elif "dep_incl_rou_ip" in comp:
            raise ValueError("missing asset coverage proof")
        split=p.get("split_adjustment_evidence")
        if split is not None and (not valid_split_proof(split,receipt,scope,period,p["scale"]) or
            split["net"]!=p.get("anchor_checks",{}).get("adjustments",{}).get("note")):
            raise ValueError("unverified split adjustment")
        kind = p.get("anchor_kind","cash")
        if kind not in {"cash","adjustments"}:
            raise ValueError("unsupported anchor kind")
        scale = p["scale"]
        cash = p.get("anchor_value",p.get("cash"))
        anchor = anchors[key] if type(anchors[key]) is int and kind=="cash" else anchors[key][kind]
        rounding=p.get("rounding_evidence")
        checks=p.get("anchor_checks",{})
        if rounding is not None and (kind!="cash" or not valid_rounding_proof(rounding,receipt,scope,period,scale,checks)):
            raise ValueError("unverified rounding evidence")
        for k, pair in checks.items():
            expected = anchors[key] if type(anchors[key]) is int and k=="cash" else anchors[key][k]
            if pair["api"] != expected or not within(pair["note"],expected):
                raise ValueError("additional anchor mismatch")
        if type(scale) is not int or scale not in {1,1000,1000000} or type(cash) is not int or type(anchor) is not int:
            raise ValueError("invalid unit or anchor")
        if not within(cash,anchor) or sum(comp.values()) != p["value"]:
            raise ValueError("crosscheck")
        audit={k:comparison(pair["note"],pair["api"]) for k,pair in checks.items()}
        audit.setdefault(kind,comparison(cash,anchor))
        if p.get("materiality_checks") is not None and p["materiality_checks"]!=audit:
            raise ValueError("materiality audit mismatch")
        groups[key] = {"materiality_policy":POLICY,"materiality_checks":audit,"receipt":receipt, "filing_date":date, "value":p["value"],
                       "components":copy.deepcopy(comp), "scale":scale, "cash":p.get("cash"), "anchor":anchor,
                       "anchor_kind":kind,"anchor_value":cash,"anchor_checks":copy.deepcopy(p.get("anchor_checks",{})),
                       "file":p["file"], "title":p["title"], "rou_inclusion_evidence":copy.deepcopy(proof),"split_adjustment_evidence":copy.deepcopy(split),"rounding_evidence":copy.deepcopy(rounding)}
    ttm = groups["current"]["value"] + groups["prior_annual"]["value"] - groups["prior_ytd"]["value"]
    if ttm < 0 or type(result.get("ttm")) is not int or ttm != result["ttm"]:
        raise ValueError("TTM mismatch")
    record = {"id":cid,"end":snap["end"],"snapshot_sha256":digest(snap),"scope":scope,
              "observed_at":observed_at,"source":copy.deepcopy(source),"ttm_won":ttm,"periods":groups}
    return {"record_id":digest(record),**record}


def approve(book, record, approved_at, evidence):
    if digest({k:v for k,v in record.items() if k!="record_id"}) != record["record_id"]:
        raise ValueError("record hash")
    if stamp(approved_at) < stamp(record["observed_at"]) or not evidence:
        raise ValueError("approval time or evidence")
    entry = {"record":copy.deepcopy(record),"approved_at":approved_at,"evidence":evidence}
    if any(x["record"]["record_id"]==record["record_id"] for x in book):
        return False
    book.append(entry)
    return True


def overlay(cid, snap, book, as_of):
    """Research only; preserve original row and refuse conflicting versions."""
    cutoff = stamp(as_of)
    if snap.get("ttm", {}).get("dna") is not None:
        return copy.deepcopy(snap)
    matches = [x for x in book if x["record"]["id"]==cid
               and x["record"]["snapshot_sha256"]==digest(snap)
               and stamp(x["record"]["observed_at"])<=cutoff
               and stamp(x["approved_at"])<=cutoff]
    if not matches or len({x["record"]["ttm_won"] for x in matches})!=1:
        return copy.deepcopy(snap)
    rec = max(matches, key=lambda x:stamp(x["approved_at"]))["record"]
    out = copy.deepcopy(snap)
    out["ttm"]["dna"] = float((Decimal(rec["ttm_won"])/Decimal(100000000)).quantize(Decimal(".1"),rounding=ROUND_HALF_EVEN))
    out["_dna_recovery"] = {"record_id":rec["record_id"],"observed_at":rec["observed_at"],
                             "approved_at":max(matches,key=lambda x:stamp(x["approved_at"]))["approved_at"],
                             "ttm_won":rec["ttm_won"]}
    return out


def coverage(book, ledger, as_of):
    rows = [(cid, rr[-1]) for cid,rr in book.items() if rr and rr[-1].get("src")=="dart"]
    before = sum(type(s.get("ttm",{}).get("dna")) in (int,float) for _,s in rows)
    after = sum(type(overlay(cid,s,ledger,as_of).get("ttm",{}).get("dna")) in (int,float) for cid,s in rows)
    return {"total":len(rows),"before":before,"after":after,"added":after-before,
            "remaining":len(rows)-after}
