"""Pure evidence checks. No filing-specific amounts or guesses."""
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
        if x["opening"]+sum(movements)!=x["closing"]:
            return False
    return a["value"]+b["value"]==dep and a["title"]!=b["title"] and a["file"]==b["file"]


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
        if type(x.get("subtotal")) is not int or x["subtotal"]*sign<0 or sum(vals)!=x["subtotal"]:
            return False
    return p["expense"]["subtotal"]+p["income"]["subtotal"]==p.get("net")
