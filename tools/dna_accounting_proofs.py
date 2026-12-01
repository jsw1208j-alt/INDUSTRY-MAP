"""Pure evidence checks. No filing-specific amounts or guesses."""
from tools.dna_materiality import within
def valid_asset_proof(p, receipt, scope, period, dep):
    if not isinstance(p,dict) or p.get("method")!="asset_rollforward_sum":
        return False
    if (p.get("receipt"),p.get("scope"),p.get("period"),p.get("dep_won"))!=(receipt,scope,period,dep):
        return False
    a,b=p.get("ppe",{}),p.get("rou",{})
    for x,kind in ((a,"ppe"),(b,"rou")):
        if x.get("kind")!=kind or x.get("period")!=period or not x.get("title") or not x.get("file"):
            return False
        if type(x.get("value")) is not int or x["value"]<=0 or x.get("scale") not in (1,1000,1000000):
            return False
        if type(x.get("opening")) is not int or type(x.get("closing")) is not int:
            return False
        movements=x.get("movements")
        if not isinstance(movements,list) or not movements or any(type(v) is not int for v in movements):
            return False
        if x.get("dep_movement_index") not in range(len(movements)):
            return False
        if movements[x["dep_movement_index"]]!=-x["value"]:
            return False
        if not within(x["opening"]+sum(movements),x["closing"]):
            return False
    return within(a["value"]+b["value"],dep) and a["title"]!=b["title"] and a["file"]==b["file"]


def valid_split_proof(p,receipt,scope,period,scale):
    if not isinstance(p,dict) or p.get("method")!="signed_noncash_subtotals":
        return False
    if (p.get("receipt"),p.get("scope"),p.get("period"),p.get("scale"))!=(receipt,scope,period,scale):
        return False
    if not p.get("title") or not p.get("file"):
        return False
    for k,sign in (("expense",1),("income",-1)):
        x=p.get(k,{})
        vals=x.get("rows")
        if not isinstance(vals,list) or not vals or any(type(v) is not int or v*sign<0 for v in vals):
            return False
        if type(x.get("subtotal")) is not int or x["subtotal"]*sign<0 or not within(sum(vals),x["subtotal"]):
            return False
    return p["expense"]["subtotal"]+p["income"]["subtotal"]==p.get("net")


def valid_rounding_proof(p,receipt,scope,period,scale,checks):
    """Exception only for an independently reconciled secondary subtotal.
    Does not assert an exact unrounded amount for any individual expense."""
    if not isinstance(p,dict) or p.get("method")!="rounded_adjustment_rows":
        return False
    if (p.get("receipt"),p.get("scope"),p.get("period"),p.get("scale"))!=(receipt,scope,period,scale):
        return False
    if scale not in (1000,1000000) or not p.get("title") or not p.get("file"):
        return False
    rows=p.get("rows")
    if not isinstance(rows,list) or not 2<=len(rows)<=200 or any(type(v) is not int or v%scale for v in rows):
        return False
    if any(type(p.get(k)) is not int or p[k]%scale for k in ("profit","working_capital","subtotal","cash")):
        return False
    if sum(rows)!=p["subtotal"] or p["profit"]+p["subtotal"]+p["working_capital"]!=p["cash"]:
        return False
    c,a=checks.get("cash",{}),checks.get("adjustments",{})
    if c.get("note")!=p["cash"] or a.get("note")!=p["subtotal"]:
        return False
    if type(c.get("api")) is not int or type(a.get("api")) is not int:
        return False
    diff=abs(a["note"]-a["api"])
    return (abs(c["note"]-c["api"])*2<=scale and scale<2*diff<=2*scale
            and 2*abs(sum(rows)-a["api"])<=len(rows)*scale)
