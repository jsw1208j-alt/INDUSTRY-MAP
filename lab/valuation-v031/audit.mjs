import { correction } from './model.mjs';
// Archive rows stay distinct by receipt. Values with unknown revisions or missing baselines are withheld.
export function inventory(oldRows, recentRows) {
  const all={...oldRows,...recentRows}, overlap=Object.keys(recentRows).filter(k=>Object.hasOwn(oldRows,k));
  const conflictFields=["co","date","party","what","amt","ratio","start","end","kind"];
  const conflicts=overlap.filter(id=>conflictFields.some(k=>oldRows[id][k]!==undefined && recentRows[id][k]!==undefined && oldRows[id][k]!==recentRows[id][k]));
  const rows=Object.entries(all);
  const count=fn=>rows.filter(([id,r])=>fn(r,id)).length;
  const buckets={};
  for (const [id,r] of rows) {
    const reason=conflicts.includes(id)?"CONFLICTING_RECORD":/해지/.test(r.kind+" "+(r.st||""))?"SETTLEMENT_REQUIRED":
      r.fix?"RECONCILE_AMENDMENT":!(Number.isSafeInteger(r.amt)&&r.amt>0)?"AMOUNT_UNAVAILABLE":
      !r.party?"COUNTERPARTY_UNAVAILABLE":"BASELINE_AND_NET_EXPOSURE_REQUIRED";
    buckets[reason]=(buckets[reason]||0)+1;
  }
  return {archive:Object.keys(oldRows).length,recent:Object.keys(recentRows).length,overlap:overlap.length,unique:rows.length,
    conflictingReceipts:conflicts,corrections:count(r=>!!r.fix),missingPositiveAmount:count(r=>!(Number.isSafeInteger(r.amt)&&r.amt>0)),
    byFirstHoldReason:buckets,automaticShareValues:0};
}
export function auditSourceTable(contracts,transcripts) {
  return transcripts.map(t=>{
    const r=contracts[t.id];
    if (!r || r.co!==t.issuer || r.party!==t.party || r.what!==t.item || !r.fix) throw new Error("SOURCE_IDENTITY");
    const value=correction(t.table);
    return {receipt:t.id,issuer:r.co,source:t.url,stored:r.amt,...value,sourceAfterMinusStored:value.after-r.amt,
      storedColumn:r.amt===value.before && value.before!==value.after?"before":r.amt===value.after?"after":"other",
      issuerShareAlreadyIncluded:t.issuerShare,sourceAmountBasis:"공시의 당사 계약액. 세금계산서·VAT 귀속은 별도 확인",
      valuePerShare:null,status:"HOLD",reasons:["NO_FROZEN_EVENT_FORECAST","NO_REMAINING_NET_COST_AND_COLLECTION_SCHEDULE"]};
  });
}
export function realDecisions(rows, customers, graph) {
  const tes=rows["20261112900396"];
  if(tes?.co!=="tes" || tes.party!=="SK하이닉스" || tes.amt!==48080000000) throw Error("TES_SOURCE_DRIFT");
  const cancel=rows["20261102800892"];
  if(cancel?.co!=="daewoong" || !/해지/.test(cancel.kind)) throw Error("TERMINATION_SOURCE_DRIFT");
  const customer=customers.pairs["hde>nee"];
  if(!customer || customer.of!=="sup_rev") throw Error("EXPOSURE_SOURCE_DRIFT");
  return [
   {issuer:"tes",receipt:"20261112900396",amountKRW:tes.amt,salesRatioPct:tes.ratio,status:"HOLD",deltaPerShare:null,reasons:["NO_FROZEN_ORDER_EXPECTATION","NO_CONTRACT_COST_AND_CASH_SCHEDULE"]},
   {issuer:"daewoong",receipt:"20261102800892",counterparty:cancel.party,status:"HOLD",deltaPerShare:null,reasons:["ORIGINAL_AND_REMAINING_EXPOSURE_UNVERIFIED","SETTLEMENT_AND_AVOIDED_COSTS_UNKNOWN"]},
   {issuer:"hde",counterparty:"nee",receipt:customer.rcp,sellerRevenueSharePct:customer.ratio,edgeDisplay:customer.show,status:"HOLD",deltaPerShare:null,reasons:["SUPPLIER_REVENUE_SHARE_NOT_BUYER_PROCUREMENT_SHARE","PRODUCT_AND_NET_ORDER_UNKNOWN"]},
   {issuer:"skon",identity:graph.names.skon[2],listing:graph.names.skon[1],status:"HOLD",deltaPerShare:null,reasons:["NO_LISTED_COMMON_SHARE_PRICE","NO_EQUITY_CLAIMS_BRIDGE_FOR_PARENT_READTHROUGH"]}
  ];
}
// Pseudo out-of-time diagnostic: each qhist comes from the frozen repository snapshot.
// Filing dates prevent obvious leakage but cannot rule out retrospective restatements.
export function marginDiagnostics(cards) {
  const errors=[];
  for (const card of cards) {
    const q=(card._fin?.qhist||[]).filter(x=>/^\d{4}-\d\d-\d\d$/.test(x.f)&&Number.isFinite(x.margin)&&Number.isFinite(x.rev)&&x.rev>0).sort((a,b)=>a.f.localeCompare(b.f));
    const uniquePeriods=q.filter(row=>q.filter(other=>other.p===row.p).length===1);
    for(let i=0;i<uniquePeriods.length;i++) {
      const current=uniquePeriods[i],hist=uniquePeriods.slice(0,i).filter(x=>x.f<current.f).slice(-8);
      if(hist.length<8)continue;
      const sorted=hist.map(x=>x.margin).sort((a,b)=>a-b), center=(sorted[3]+sorted[4])/2;
      errors.push({issuer:card.id,reported:current.f,period:current.p,actual:current.margin,rollingMedian:center,
        previous:hist.at(-1).margin,absoluteErrorPP:Math.abs(current.margin-center),naiveErrorPP:Math.abs(current.margin-hist.at(-1).margin)});
    }
  }
  const mean=k=>errors.length?errors.reduce((a,x)=>a+x[k],0)/errors.length:null;
  return {firms:[...new Set(errors.map(x=>x.issuer))],quarters:errors.length,rollingMedianMAE:mean("absoluteErrorPP"),previousQuarterMAE:mean("naiveErrorPP"),rows:errors};
}

export function verifiedKumhoAt(day, transcriptions, rows) {
  if (!/^\d{4}-\d\d-\d\d$/.test(day) || new Date(day+"T00:00:00Z").toISOString().slice(0,10)!==day) throw Error("EXPECT_VALID_CLOSE_DATE");
  // Each row reports the previous amount AND the current amount. No earlier balance is invented.
  const ordered=transcriptions.filter(t=>rows[t.id]?.date<=day).sort((a,b)=>rows[a.id].date.localeCompare(rows[b.id].date));
  if(!ordered.length)return {status:"HOLD",reason:"BEFORE_VERIFIED_WINDOW",date:day};
  const verified=auditSourceTable(rows,ordered);
  for(let i=1;i<ordered.length;i++) {
    if(ordered[i].root!==ordered[i-1].root || ordered[i].predecessor!==ordered[i-1].id ||
      verified[i].before!==verified[i-1].after) throw Error("SOURCE_CHAIN_BREAK");
  }
  const last=verified.at(-1);
  const other=Object.entries(rows).some(([id,r])=>r.co==="kumhoenc" && r.party===ordered.at(-1).party &&
    r.what===ordered.at(-1).item && r.date>rows[last.receipt].date && r.date<=day);
  if(other)return {status:"HOLD",reason:"LATER_REVISION_UNREVIEWED",date:day};
  return {date:day,asOf:"KST date end",status:"DOCUMENTED_FACE_ONLY",receipt:last.receipt,
    face:last.after,contractChange:last.change,deltaPerShare:null};
}

export function priceDiagnostic(archive,latest,bars,issuers) {
  const rows={...archive,...latest},groups=new Map(), results=[],skipped={};
  const omit=k=>{skipped[k]=(skipped[k]||0)+1;};
  for(const [id,r] of Object.entries(rows)) {
    if(!issuers.includes(r.co)||r.kind!=="수주"||r.fix||!(r.amt>0)) continue;
    const k=r.co+"@"+r.date;
    if(!groups.has(k))groups.set(k,{issuer:r.co,date:r.date,receipts:[]});
    groups.get(k).receipts.push(id);
  }
  for(const g of groups.values()) {
    const s=bars[g.issuer],b=bars["_"+s.b];
    if(!b||s.u!=="KRW"){omit("missingBenchmark");continue;}
    // Publication clock absent for most records. Prior trading close to 5th close ON/AFTER filing day.
    // Count using benchmark sessions; require stock to trade on the same endpoints.
    const i=b.d.findIndex(d=>d>=g.date),start=i-1,end=i+4;
    if(start<0||end>=b.d.length){omit("outsideWindow");continue;}
    const a=s.d.indexOf(b.d[start]),z=s.d.indexOf(b.d[end]);
    if(a<0||z<0||[s.c[a],s.c[z],b.c[start],b.c[end]].some(v=>!(Number.isFinite(v)&&v>0))){omit("missingAlignedQuotes");continue;}
    const r=s.c[z]/s.c[a]-1,m=b.c[end]/b.c[start]-1;
    results.push({...g,from:b.d[start],to:b.d[end],stockReturn:r,indexReturn:m,excess:r-m});
  }
  const sorted=results.map(x=>x.excess).sort((a,b)=>a-b),n=sorted.length;
  return {universe:issuers,candidateIssuerDates:groups.size,n,skipped,
    medianExcess:n?(sorted[(n-1)>>1]+sorted[n>>1])/2:null,positive:n?sorted.filter(x=>x>0).length/n:null,rows:results};
}
export function diagnosticSummary(rows) {
 const n=rows.length;
 const sorted=x=>rows.map(r=>r[x]).sort((a,b)=>a-b);
 const median=a=>a.length?(a[(a.length-1)>>1]+a[a.length>>1])/2:null;
 const average=k=>n?rows.reduce((s,x)=>s+x[k],0)/n:null;
 return {issuers:new Set(rows.map(r=>r.issuer)).size,quarters:n,rollingMAE:average("absoluteErrorPP"),naiveMAE:average("naiveErrorPP"),
   rollingMedianAbsoluteError:median(sorted("absoluteErrorPP")),naiveMedianAbsoluteError:median(sorted("naiveErrorPP"))};
}