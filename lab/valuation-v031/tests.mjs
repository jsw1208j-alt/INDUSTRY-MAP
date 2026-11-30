import { evaluate, correction, ledgerAsOf } from './model.mjs';
import { auditSourceTable, verifiedKumhoAt } from './audit.mjs';
// One runner for Node and the isolated verification runtime.
export function auditTests(sample, tables, rows) {
  const passed=[],failed=[];
  function eq(x,y){if(x!==y)throw Error(JSON.stringify([x,y]));}
  function near(x,y,tol=1e-7){if(!Number.isFinite(x)||!Number.isFinite(y)||Math.abs(x-y)>tol)throw Error(JSON.stringify([x,y,tol]));}
  function test(label,run){try{run();passed.push(label);}catch(e){failed.push({label,why:e.message});}}
  const copy=x=>JSON.parse(JSON.stringify(x));
  const edited=mutate=>{const x=copy(sample);mutate(x);return evaluate(x);};
  const held=(label,mutate,reason)=>test(label,()=>eq(edited(mutate).reasons[0],reason));
  const catches=(f,code)=>{let reason;try{f();}catch(e){reason=e.message;}eq(reason,code);};
  test("positive example is research simulation",()=>eq(evaluate(sample).status,"SIMULATION"));
  test("five paired deltas from cash flows alone",()=>{
    for(const leaf of evaluate(sample).leaves) {
      const oracle=(p)=>p.years.reduce((pv,y,i)=>{
        const trade=(leg)=>leg.units*(leg.price-leg.cost)-leg.fixedCost-leg.capex;
        const current=y.project.nwc-y.displaced.nwc;
        const old=i?p.years[i-1].project.nwc-p.years[i-1].displaced.nwc:p.openNwc;
        return pv+(trade(y.project)-trade(y.displaced)-y.incrementalCashTax-current+old)/Math.pow(1.0875,i+1);
      },0);
      const x=sample.leaves.find(x=>x.state===leaf.state);
      near(leaf.delta,(oracle(x.after)-oracle(x.before))/20000000);
    }
  });
  test("identical event cashflows imply zero for all states",()=>{
    const v=edited(x=>{x.baseAmount=x.amount;for(const s of x.leaves)s.before=copy(s.after);});
    eq(v.status,"SIMULATION");for(const s of v.leaves)eq(s.delta,0);
  });
  held("undefined prior amount",x=>delete x.baseAmount,"INVALID_KRW");
  held("seller share applied twice",x=>x.allocation=.7,"DOUBLE_ATTRIBUTION");
  held("buyer revenue share cannot replace category purchasing",x=>x.module="buyer_procurement","BUYER_DENOMINATOR");
  held("mixed currency",x=>x.currency="USD","CURRENCY_BASIS");
  held("VAT status missing",x=>delete x.amountTaxBasis,"GROSS_OR_ALREADY_RECOGNIZED");
  held("already recognized revenue not a future exposure",x=>x.scope="historical_total","GROSS_OR_ALREADY_RECOGNIZED");
  held("unresolved correction",x=>x.revisionStatus="unverified","REVISION_UNVERIFIED");
  held("termination requires settlement",x=>x.lifecycle="terminated","NEED_SETTLEMENT_MODULE");
  held("future filing",x=>x.asOf="2026-11-11T02:00:00Z","FUTURE_EVENT");
  held("timezone required",x=>x.asOf="2026-11-30T12:00:00","NEED_ZONED_TIMESTAMP");
  held("nonexistent calendar day",x=>x.asOf="2026-11-31T12:00:00Z","INVALID_DATE");
  held("unapproved estimate",x=>x.mode="estimate","MODULE_UNVERIFIED");
  held("look-ahead baseline",x=>{x.mode="estimate";x.approvedModule=true;x.approvalEvidence={...x.assumptions,kind:"observed"};x.baseline.kind="analyst";},"NO_FROZEN_BASELINE");
  held("zero common shares",x=>{for(const k of ["before","after"])x.leaves[0][k].dilutedShares=0;},"SHARE_COUNT");
  held("five named states mandatory",x=>x.leaves.pop(),"FIVE_STATES");
  held("duplicate scenario blocked",x=>x.leaves[1].state=x.leaves[0].state,"DUPLICATE_OR_MISSING_STATE");
  held("unknown cash tax",x=>delete x.leaves[0].after.years[0].incrementalCashTax,"CASH_TAX");
  held("exceeds total remaining contract",x=>x.leaves[0].after.years[0].project.units=1.01,"REVENUE_ABOVE_REMAINING_EXPOSURE");
  held("unsettled last-year investment",x=>x.leaves[1].after.years[1].project.nwc=1e6,"UNSETTLED_EVENT_WORKING_CAPITAL");
  held("unrelated business cannot change silently",x=>x.leaves[1].after.years[0].coreFcff++,"UNRELATED_CORE_CHANGED");
  held("terminal growth exceeds WACC",x=>{for(const k of ["before","after"])x.leaves[0][k].coreTerminal.growth=.09;},"WACC_LE_G");
  held("discount weights sum to one",x=>{for(const k of ["before","after"])x.leaves[0][k].years[0].capital.debtWeight=.3;},"WEIGHTS_SUM");
  held("financing dependence is separate",x=>{for(const k of ["before","after"])x.leaves[0][k].coreTerminal.ronic=.01;},"UNFUNDED_REINVESTMENT");
  test("RONIC below WACC is retained",()=>{
    const l=edited(x=>{for(const s of x.leaves)for(const k of ["before","after"])s[k].coreTerminal.ronic=.04;});
    eq(l.status,"SIMULATION");near(l.leaves[0].before.terminalPv,65e9*(1-.02/.04)/(.0875-.02)/(1.0875**2),.001);
  });
  test("finite runoff has no continuing perpetuity",()=>{
    const l=edited(x=>{for(const s of x.leaves)for(const k of ["before","after"])s[k].coreTerminal={kind:"runoff",proceeds:0};});
    eq(l.leaves[0].after.terminalPv,0);
  });
  test("common equity floor and undefined event denominator",()=>{
    const r=edited(x=>{x.price=40000;x.priceEvidence=x.assumptions;for(const s of x.leaves)for(const k of ["before","after"])s[k].bridge.debt=1e14;});
    for(const s of r.leaves){eq(s.after.value,0);eq(s.eventDownside,null);eq(s.priceDownside,-1);}
  });
  test("missing price preserves absolute event value",()=>{
    const r=edited(x=>x.price=null);eq(r.status,"SIMULATION");for(const s of r.leaves)eq(s.priceDownside,null);
  });
  test("reference shock reprices terminal and explicit periods",()=>{
    const s=evaluate(sample).leaves[0];const df=(1.1075**2),t=65e9*(1-.02/.08)/(.1075-.02);
    near(s.stressAfter,(s.after.annual[0].fcff/1.1075+(s.after.annual[1].fcff+t)/df)/2e7);
  });
  test("cash taxes keep available loss offsets explicit",()=>{
    const r=edited(x=>x.leaves[0].after.years[0].incrementalCashTax-=1e7);
    near(r.leaves[0].delta-evaluate(sample).leaves[0].delta,1e7/1.0875/2e7);
  });
  test("paired delta linear in direct cash cost over 257 perturbations",()=>{
    const start=evaluate(sample).leaves[2].delta;
    for(let j=0;j<=256;j++){
      const cost=j*1234567,r=edited(x=>x.leaves[2].after.years[0].project.fixedCost+=cost);
      near(r.leaves[2].delta,start-cost/1.0875/2e7);
    }
  });
  test("2026-11-16 and 11-27 verified amendments",()=>{eq(correction(tables[0].table).change,6296981074);eq(correction(tables[1].table).change,4031083670);});
  test("stored first column identified",()=>eq(auditSourceTable(rows,tables).filter(x=>x.storedColumn==="before").length,2));
  test("column order does not matter",()=>{const t=copy(tables[1].table);t.headers.reverse();t.rows[0].reverse();eq(correction(t).after,206552133576);});
  test("malformed grouping rejected",()=>{const t=copy(tables[1].table);t.rows[0][1]="20,25";catches(()=>correction(t),"UNREADABLE_KRW");});
  test("ambiguous table rejected",()=>{const t=copy(tables[1].table);t.rows.push(t.rows[0]);catches(()=>correction(t),"AMBIGUOUS_AMOUNT_ROW");});
  test("current body must agree",()=>{const t=copy(tables[1].table);t.bodyAmount="1";catches(()=>correction(t),"BODY_DISAGREES");});
  test("verified balance is date-causal",()=>{eq(verifiedKumhoAt("2026-11-15",tables,rows).status,"HOLD");eq(verifiedKumhoAt("2026-11-26",tables,rows).face,202521049906);eq(verifiedKumhoAt("2026-11-27",tables,rows).face,206552133576);});
  const root={id:"r",root:"r",issuer:"X",item:"A",party:"Y",currency:"KRW",form:"open",before:null,after:100,predecessor:null,publishedAt:"2026-01-01T00:00:00Z"};
  const amend={...root,id:"a",form:"amend",predecessor:"r",before:100,after:115,publishedAt:"2026-02-01T00:00:00Z"};
  const term={...amend,id:"t",form:"terminate",predecessor:"a",before:115,after:null,publishedAt:"2026-03-01T00:00:00Z"};
  const asof="2026-04-01T00:00:00Z";
  test("unrelated counterparty",()=>catches(()=>ledgerAsOf([root,{...amend,party:"Z"}],asof),"CONTRACT_MISMATCH"));
  test("ledger idempotent and order independent",()=>eq(ledgerAsOf([amend,root,root],asof)[0].after,115));
  test("version continuity",()=>catches(()=>ledgerAsOf([root,{...amend,before:99}],asof),"BEFORE_MISMATCH"));
  test("conflicting duplicate",()=>catches(()=>ledgerAsOf([root,{...root,after:110}],asof),"CONFLICTING_RECEIPT"));
  test("future termination cannot alter past",()=>{eq(ledgerAsOf([root,amend,term],"2026-02-28T22:00:00Z")[0].after,115);eq(ledgerAsOf([root,amend,term],asof)[0].after,null);});
  test("reported delta FCFF and EV reconcile to equity",()=>{
    for(const s of evaluate(sample).leaves){eq(s.deltaFcff.length,2);near(s.deltaEnterprise/2e7,s.delta);near(s.deltaFcff[0],s.after.annual[0].fcff-s.before.annual[0].fcff);}
  });
  test("source trail stays attached to simulation",()=>eq(evaluate(sample).auditTrail.baseline.kind,"simulation"));
  test("no default public rating",()=>{eq(evaluate(sample).publicRating,null);eq(evaluate(sample).publicWeight,null);});
  test("valid buyer-item share applied once",()=>{
    const r=edited(x=>{x.module="buyer_procurement";x.amountBasis="customer_item_spend";x.amount=2*x.amount;x.allocation=.5;});
    eq(r.status,"SIMULATION");near(r.leaves[2].delta,evaluate(sample).leaves[2].delta);
  });
  test("unknown weight is not silently zero",()=>{const r=edited(x=>delete x.allocation);eq(r.status,"HOLD");eq(r.deltaRange,null);});
  test("price date after valuation rejected",()=>{
    const r=edited(x=>{x.price=1;x.priceEvidence={...x.assumptions,knownAt:"2027-01-01T00:00:00Z"};});eq(r.reasons[0],"PRICE_EVIDENCE");
  });
  return {passed:passed.length,failed:failed.length,passedNames:passed,failures:failed};
}