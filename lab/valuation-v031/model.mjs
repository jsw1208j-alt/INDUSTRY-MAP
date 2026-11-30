// HANDARI event valuation. Monetary inputs are nominal KRW, shares are common-share units.
// Pure functions: no network, no filesystem writes, no clock dependency.
export const STATES = ["deep_bear", "bear", "base", "bull", "strong_bull"];

function check(ok, code) { if (!ok) throw new Error(code); }
function num(x, label, min = -Infinity, max = Infinity) {
  check(Number.isFinite(x) && x >= min && x <= max, label);
  return x;
}
function positive(x, label) { num(x, label); check(x > 0, label); return x; }
function amount(x) { check(Number.isSafeInteger(x) && x >= 0, "INVALID_KRW"); return x; }
function stamp(s) {
  check(typeof s === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)$/.test(s), "NEED_ZONED_TIMESTAMP");
  const t = Date.parse(s);
  check(Number.isFinite(t) && new Date(s.slice(0,10)+"T00:00:00Z").toISOString().slice(0,10) === s.slice(0,10), "INVALID_DATE");
  return t;
}
function requiredText(x, code) { check(typeof x === "string" && x.trim().length > 0, code); }
function evidence(e, cutoff, kinds, code) {
  check(e && kinds.includes(e.kind),code);
  requiredText(e.source,code);
  check(stamp(e.knownAt) <= cutoff,code);
}
function unique(list, code) { check(list.length === 1, code); return list[0]; }
function parsedMoney(x) {
  const s = String(x).trim();
  check(/^(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)$/.test(s),"UNREADABLE_KRW");
  return amount(Number(s.replace(/,/g,"")));
}
// Consumes a normalized transcription of the amendment table and of the current contract body.
// Both must come from the same filing. Unit, row and columns must be explicit.
export function correction(table) {
  check(table.unit === "KRW" && table.field === "계약금액(원)", "UNIT_OR_FIELD");
  const labels = table.headers.map(x => String(x).replace(/\s/g,""));
  const at = name => unique(labels.map((s,i) => s === name ? i : -1).filter(i => i >= 0),"AMBIGUOUS_COLUMN");
  const k = at("정정항목"), b = at("정정전"), a = at("정정후");
  const row = unique(table.rows.filter(r => String(r[k]).replace(/\s/g,"") === table.field),"AMBIGUOUS_AMOUNT_ROW");
  const before=parsedMoney(row[b]), after=parsedMoney(row[a]);
  check(parsedMoney(table.bodyAmount) === after,"BODY_DISAGREES");
  return {before, after, change:after-before};
}

export function ledgerAsOf(entries, at) {
  const t=stamp(at), seen=new Map(), last=new Map();
  // Filter future versions before inspecting their terms. A bad later version must not rewrite history.
  for (const e of entries.filter(e=>stamp(e.publishedAt)<=t).sort((a,b)=>stamp(a.publishedAt)-stamp(b.publishedAt))) {
    const signature=JSON.stringify([e.root,e.issuer,e.party,e.item,e.publishedAt,e.form,e.before,e.after,e.predecessor,e.currency]);
    if (seen.has(e.id)) {check(seen.get(e.id)===signature,"CONFLICTING_RECEIPT");continue;}
    for (const field of ["id","root","issuer","party","item"]) requiredText(e[field],"MISSING_IDENTITY");
    check(e.currency==="KRW","CURRENCY");
    check(["open","amend","terminate"].includes(e.form),"EVENT_KIND");
    const key=JSON.stringify([e.issuer,e.root]);
    const previous=last.get(key);
    if (e.form==="open") { check(!previous && e.id===e.root && e.before===null && e.predecessor===null,"BAD_ROOT"); }
    else {
      check(previous && previous.form!=="terminate" && previous.id===e.predecessor,"BROKEN_CHAIN");
      check(previous.party===e.party && previous.item===e.item,"CONTRACT_MISMATCH");
      check(stamp(previous.publishedAt)<stamp(e.publishedAt),"AMBIGUOUS_ORDER");
      check(amount(e.before)===previous.after,"BEFORE_MISMATCH");
    }
    if (e.form==="terminate") check(e.after===null,"TERMINATION_REQUIRES_SETTLEMENT");
    else amount(e.after);
    last.set(key,e);seen.set(e.id,signature);
  }
  return [...last.values()];
}

function capital(c) {
  const equity=num(c.equityWeight,"EQUITY_WEIGHT",0,1);
  const debt=num(c.debtWeight,"DEBT_WEIGHT",0,1);
  check(Math.abs(debt+equity-1)<1e-9,"WEIGHTS_SUM");
  return num(equity*num(c.costEquity,"COST_EQUITY",0,1)+debt*num(c.costDebt,"COST_DEBT",0,1)*(1-num(c.taxShield,"TAX_SHIELD",0,1)),"WACC",0,1);
}
function terminal(t, bump) {
  if(t.kind==="runoff") return num(t.proceeds,"MISSING_NET_PROCEEDS"); // unlevered, net of closing cash costs
  check(t.kind==="continuing","TERMINAL_KIND");
  const w=capital(t.capital)+bump, g=num(t.growth,"GROWTH",0,1), r=positive(t.ronic,"RONIC");
  check(w>g,"WACC_LE_G");
  const n=positive(t.nextNopat,"STABLE_NOPAT");
  check(g/r<=1,"UNFUNDED_REINVESTMENT");
  return n*(1-g/r)/(w-g);
}
function traded(x) {
  // q is physically attributable units or comparable lots. Displaced business is valued separately.
  for(const k of ["units","price","cost","fixedCost","da","capex","nwc"]) num(x[k],"TRADE_"+k,k==="nwc"?-Infinity:0);
  const revenue=x.units*x.price, ebit=revenue-x.units*x.cost-x.fixedCost-x.da;
  return {revenue,ebit};
}
function path(p,times,bump) {
  check(Array.isArray(p.years)&&p.years.length===times.length,"YEAR_COUNT");
  let df=1,pv=0,prior=num(p.openNwc,"OPEN_NWC"),elapsed=0;
  const annual=[];
  for(let i=0;i<times.length;i++) {
    const y=p.years[i], t=times[i], dt=t-elapsed;
    const project=traded(y.project), displaced=traded(y.displaced);
    // core FCFF excludes BOTH separately identified books; displaced is opportunity cost.
    const ebit=project.ebit-displaced.ebit, tax=num(y.incrementalCashTax,"CASH_TAX");
    const nwc=y.project.nwc-y.displaced.nwc;
    const eventFcff=ebit-tax+y.project.da-y.displaced.da-y.project.capex+y.displaced.capex-(nwc-prior);
    const fcff=num(y.coreFcff,"CORE_FCFF")+eventFcff;
    df*=Math.pow(1+capital(y.capital)+bump,dt);pv+=fcff/df;
    annual.push({t,netRevenue:project.revenue-displaced.revenue,ebit,tax,eventFcff,fcff,discountFactor:df});
    prior=nwc;elapsed=t;
  }
  // A finite event has zero continuing contribution. Explicit horizon must settle all trade balances.
  check(Math.abs(prior)<0.01,"UNSETTLED_EVENT_WORKING_CAPITAL");
  const terminalPv=terminal(p.coreTerminal,bump)/df;
  const enterprise=pv+terminalPv, b=p.bridge;
  const claims=["debt","leases","preferred","nci","otherClaims"].reduce((s,k)=>s+num(b[k],"BRIDGE_"+k,0),0);
  const equityRaw=enterprise+num(b.excessCash,"BRIDGE_CASH",0)+num(b.nonOperatingAssets,"BRIDGE_ASSETS",0)-claims;
  const shares=positive(p.dilutedShares,"SHARE_COUNT");
  check(Number.isSafeInteger(shares),"SHARE_COUNT");
  const value=Math.max(0,equityRaw)/shares;
  check([pv,df,terminalPv,enterprise,equityRaw,value].every(Number.isFinite),"NONFINITE_OUTPUT");
  return {annual,enterprise,terminalPv,equityRaw,value};
}

export function evaluate(input) {
  const out={version:"0.3.1",status:"HOLD",eventId:input?.eventId??null,deltaRange:null,leaves:null,publicRating:null,publicWeight:null};
  try {
    check(input && typeof input==="object","NO_INPUT");
    const e=input;
    requiredText(e.eventId,"MISSING_EVENT");
    requiredText(e.issuer,"MISSING_ISSUER");
    check(e.currency==="KRW" && e.basis==="nominal" && e.units==="won","CURRENCY_BASIS");
    const event=stamp(e.eventAt), asof=stamp(e.asOf);
    check(event<=asof,"FUTURE_EVENT");
    check(["direct_contract","buyer_procurement"].includes(e.module),"UNSUPPORTED_MODULE");
    check(["simulation","estimate"].includes(e.mode),"MODE");
    evidence(e.filing,asof,["filing"],"MISSING_FILING");
    check(stamp(e.filing.knownAt)===event,"EVENT_TIME_MISMATCH");
    check(e.revisionStatus==="checked","REVISION_UNVERIFIED");
    check(e.lifecycle==="active","NEED_SETTLEMENT_MODULE");
    const gross=amount(e.amount), base=amount(e.baseAmount);
    if(e.mode==="estimate") {
      check(e.approvedModule===true,"MODULE_UNVERIFIED");
      check(e.approvalEvidence?.kind==="observed","MISSING_REVIEW");
      evidence(e.approvalEvidence,asof,["observed"],"MISSING_REVIEW");
    }
    // Fixed contract face value is an exposure ceiling. Allocation is applied exactly once.
    check(["issuer_net","customer_item_spend","consortium_total"].includes(e.amountBasis),"EXPOSURE_BASIS");
    check(e.module!=="buyer_procurement" || e.amountBasis==="customer_item_spend","BUYER_DENOMINATOR");
    check(e.module!=="direct_contract" || e.amountBasis!=="customer_item_spend","DIRECT_DENOMINATOR");
    const share=num(e.allocation,"NO_ALLOCATION",0,1);
    check(e.amountBasis!=="issuer_net" || share===1,"DOUBLE_ATTRIBUTION");
    check(e.amountTaxBasis==="VAT_EXCLUDED" && e.scope==="remaining_unrecognized","GROSS_OR_ALREADY_RECOGNIZED");
    evidence(e.exposureEvidence,asof,["filing","observed","simulation"].filter(x=>e.mode==="simulation"||x!=="simulation"),"UNVERIFIED_EXPOSURE");
    const sim=e.mode==="simulation", kinds=sim?["simulation","filing","observed","analyst"]:["filing","observed","analyst"];
    
    evidence(e.baseline,sim?asof:event-1,kinds,"NO_FROZEN_BASELINE");
    evidence(e.assumptions,asof,kinds,"NO_OPERATING_ASSUMPTIONS");
    requiredText(e.baseline.scope,"BASELINE_SCOPE");
    requiredText(e.assumptions.scope,"ASSUMPTION_SCOPE");
    const times=e.times;check(Array.isArray(times)&&times.length>0&&times.every((v,i)=>Number.isFinite(v)&&v>(i?times[i-1]:0)),"BAD_HORIZON");
    const bump=positive(e.stressSpread,"STRESS_SPREAD");
    const price=e.price===null?null:positive(e.price,"PRICE");
    if(price!==null) evidence(e.priceEvidence,asof,["observed",...(sim?["simulation"]:[])],"PRICE_EVIDENCE");
    check(Array.isArray(e.leaves)&&e.leaves.length===5,"FIVE_STATES");
    const leaves=STATES.map(state=>{
      const leaf=unique(e.leaves.filter(x=>x.state===state),"DUPLICATE_OR_MISSING_STATE");
      // Fixed-event module compares two paths in the SAME macro state.
      // Other financing, corporate actions or perpetual spillovers require a separate model.
      const stableKey=o=>o && typeof o==="object" ? (Array.isArray(o)?o.map(stableKey):Object.fromEntries(Object.keys(o).sort().map(k=>[k,stableKey(o[k])]))) : o;
      const frozen=p=>JSON.stringify(stableKey([p.bridge,p.dilutedShares,p.coreTerminal,p.openNwc,p.years.map(y=>[y.coreFcff,y.capital])]));
      check(frozen(leaf.before)===frozen(leaf.after),"UNRELATED_CORE_CHANGED");
      const before=path(leaf.before,times,0), after=path(leaf.after,times,0);
      const sp=path(leaf.after,times,bump), sb=path(leaf.before,times,bump);
      for(const [book,ceiling] of [[leaf.before,base],[leaf.after,gross*share]]) {
        const rev=book.years.reduce((s,y)=>s+y.project.units*y.project.price,0);
        check(rev<=ceiling+0.01,"REVENUE_ABOVE_REMAINING_EXPOSURE");
      }
      const delta=after.value-before.value;
      return {state,before,after,delta,deltaEnterprise:after.enterprise-before.enterprise,
        deltaFcff:after.annual.map((y,i)=>y.fcff-before.annual[i].fcff),eventDownside:before.value?Math.min(0,delta/before.value):null,
        priceDownside:price===null?null:Math.min(0,after.value/price-1),stressAfter:sp.value,stressDelta:sp.value-sb.value,
        stressedPriceDownside:price===null?null:Math.min(0,sp.value/price-1)};
    });
    const d=leaves.map(x=>x.delta);
    return {...out,status:sim?"SIMULATION":"CONDITIONAL_ESTIMATE",leaves,deltaRange:[Math.min(...d),Math.max(...d)],auditTrail:{issuer:e.issuer,asOf:e.asOf,eventAt:e.eventAt,filing:e.filing,baseline:e.baseline,exposure:e.exposureEvidence,assumptions:e.assumptions,price:e.priceEvidence??null},reasons:[]};
  } catch (err) {return {...out,reasons:[err instanceof TypeError?"MISSING_OR_INVALID_STRUCTURE":err.message]};}
}
