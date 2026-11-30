import { STATES } from './model.mjs';
// Reproducible illustration. Assumptions intentionally marked simulation and never published as fair values.
export function tesSimulation(row, card, prices) {
  if(row.co!=="tes" || row.amt!==48080000000 || prices.id!=="tes" || prices.u!=="KRW") throw Error("TES_INPUT");
  const day="2026-11-12", iso="2026-11-30T12:00:00+09:00";
  const history=card._fin.qhist.filter(r=>r.f<day && Number.isFinite(r.margin)).sort((a,b)=>a.f.localeCompare(b.f)).slice(-8);
  if(history.length!==8)throw Error("HISTORY");
  const margins=history.map(x=>x.margin/100).sort((a,b)=>a-b);
  const observations=prices.d.map((d,i)=>[d,prices.c[i]]).filter(([d,c])=>d<day && Number.isFinite(c) && c>0).sort((a,b)=>a[0].localeCompare(b[0]));
  const [priceDay,close]=observations.at(-1);
  const sim=scope=>({kind:"simulation",source:"v0.3.1 documented illustrative ledger",knownAt:iso,scope});
  const filing={kind:"filing",source:"DART 20261112900396",knownAt:"2026-11-12T13:40:25+09:00"};
  // Stable business is illustrative; core value cancels exactly in the paired event difference when equity stays positive.
  const cap={equityWeight:0.8,debtWeight:0.2,costEquity:0.10,costDebt:0.05,taxShield:0.25};
  const bridge={debt:0,leases:0,preferred:0,nci:0,otherClaims:0,excessCash:0,nonOperatingAssets:0};
  const trade=(fraction,unitCost,nwc)=>({units:fraction,price:row.amt,cost:unitCost,fixedCost:0,da:0,capex:0,nwc});
  function book(fraction,margin,displacement) {
    const years=[0.7,0.3].map((weight,i)=>{
      const units=fraction*weight, displaced=displacement*weight;
      const project=trade(units,row.amt*(1-margin),i===0?units*row.amt*0.10:0);
      const lost=trade(displaced,row.amt*(1-0.18),i===0?displaced*row.amt*0.10:0);
      const incrementalEbit=units*row.amt*margin-displaced*row.amt*0.18;
      return {project,displaced:lost,incrementalCashTax:incrementalEbit*0.25,capital:cap,coreFcff:60000000000};
    });
    return {years,coreTerminal:{kind:"continuing",nextNopat:65000000000,growth:0.02,ronic:0.08,capital:cap},bridge,dilutedShares:20000000,openNwc:0};
  }
  const levels=[margins[0],margins[1],(margins[3]+margins[4])/2,margins[6],margins[7]], displaced=[0.45,0.35,0.2,0.1,0];
  return {eventId:"20261112900396",issuer:"tes",currency:"KRW",units:"won",basis:"nominal",eventAt:filing.knownAt,asOf:iso,
    module:"direct_contract",mode:"simulation",filing,revisionStatus:"checked",lifecycle:"active",amount:row.amt,
    amountBasis:"issuer_net",amountTaxBasis:"VAT_EXCLUDED",scope:"remaining_unrecognized",allocation:1,exposureEvidence:filing,baseAmount:row.amt*0.65,baseline:sim("65% of disclosed face already expected; constructed retrospectively"),
    assumptions:sim("two annual receipts; positive taxable group; illustrative 20m shares, margin proxy and opportunity cost, not actual TES forecasts"),
    times:[1,2],stressSpread:0.02,price:null,priceEvidence:null,
    leaves:STATES.map((state,i)=>({state,before:book(0.65,0.18,0),after:book(1,levels[i],displaced[i])})),
    diagnostics:{marginObservations:history,scenarioMargins:levels,displacement:displaced,priceDay,price:close,sharesAssumed:20000000}};
}
