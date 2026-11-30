import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { evaluate } from './model.mjs';
import { inventory, auditSourceTable, realDecisions, verifiedKumhoAt, marginDiagnostics, priceDiagnostic, diagnosticSummary } from './audit.mjs';
import { tesSimulation } from './demo.mjs';
import { auditTests } from './tests.mjs';

const here=path.dirname(fileURLToPath(import.meta.url));
const repo=path.resolve(process.argv[2] || path.join(here,'../..'));
const out=path.resolve(process.argv[3] || path.join(here,'run-results'));
const read=(folder,file)=>JSON.parse(fs.readFileSync(path.join(folder,file),'utf8'));
const repoJSON=p=>read(repo,p);
const inputs=read(here,'inputs.json'), tables=inputs.transcripts;
const archived=repoJSON('data/contracts_old.json').rows, recent=repoJSON('data/contracts.json').rows;
const all={...archived,...recent}, cards=inputs.cardIds.map(id=>repoJSON('data/cards/'+id+'.json'));
const prices=Object.fromEntries(inputs.priceIds.map(id=>[id,repoJSON('data/prices/long/'+id+'.json')]));
const sample=tesSimulation(recent['20261112900396'],cards.find(x=>x.id==='tes'),prices.tes);
const result={
 inventory:inventory(archived,recent), amended:auditSourceTable(recent,tables),
 dated:["2026-11-15","2026-11-16","2026-11-26","2026-11-27"].map(d=>verifiedKumhoAt(d,tables,all)),
 real:realDecisions(all,repoJSON('data/customers.json'),repoJSON('data/graph.json')),
 simulation:evaluate(sample), inputs:sample, tests:auditTests(sample,tables,recent),
 margins:marginDiagnostics(cards),
 prices:priceDiagnostic(archived,recent,prices,inputs.priceIds.filter(id=>!id.startsWith('_')))
};
const scan={allFiles:0,json:0,jsonl:0,jsonlRecords:0,other:0,errors:[],priceSeries:0,priceRows:0,priceIssues:[],cards:0,cardIdentityIssues:[]};
const fullCards=[];
function scanData(dir) {
 for(const ent of fs.readdirSync(dir,{withFileTypes:true})){
  const p=path.join(dir,ent.name);
  if(ent.isDirectory()){scanData(p);continue;}
  const rel=path.relative(repo,p).split(path.sep).join('/');
  scan.allFiles++;
  try{
   if(p.endsWith('.jsonl')){scan.jsonl++;for(const line of fs.readFileSync(p,'utf8').split(/\r?\n/)){if(line.trim()){JSON.parse(line);scan.jsonlRecords++;}}continue;}
   if(!p.endsWith('.json')){scan.other++;continue;}
   const x=repoJSON(rel);scan.json++;
   if(/^data\/prices\/(long|c)\/[^/]+\.json$/.test(rel)){
    scan.priceSeries++;
    if(!Array.isArray(x.d)||!Array.isArray(x.c)||x.d.length!==x.c.length)scan.priceIssues.push([rel,'unaligned']);
    else {scan.priceRows+=x.d.length;if(x.d.some((d,i)=>typeof d!=='string'||(i>0&&d<=x.d[i-1]))||x.c.some(c=>!(Number.isFinite(c)&&c>0)))scan.priceIssues.push([rel,'date/order/close']);}
   }
   if(/^data\/cards\/[^/]+\.json$/.test(rel) && ent.name!=='index.json'){
    if(typeof x.id==='string'){scan.cards++;fullCards.push({id:x.id,_fin:{qhist:x._fin?.qhist||[]}});if(x.id+'.json'!==ent.name)scan.cardIdentityIssues.push(rel);}
   }
  }catch(e){scan.errors.push([rel,String(e.message)]);}
 }
}
scanData(path.join(repo,'data'));
const panel=marginDiagnostics(fullCards);
const timeSplit="2026-01-01";
result.fullMarginPanel={scope:"all cards with 8 earlier dated, nonduplicate quarterly observations",cutoff:timeSplit,
  full:diagnosticSummary(panel.rows),earlier:diagnosticSummary(panel.rows.filter(r=>r.reported<timeSplit)),
  later:diagnosticSummary(panel.rows.filter(r=>r.reported>=timeSplit))};
scan.structurePassed=scan.errors.length===0 && scan.cardIdentityIssues.length===0 && scan.priceIssues.length===0;
fs.mkdirSync(out,{recursive:true});
for(const [k,o] of Object.entries({...result,structure:scan}))fs.writeFileSync(path.join(out,k+'.json'),JSON.stringify(o,null,2)+'\n');
console.log(JSON.stringify({scan,tests:{passed:result.tests.passed,failed:result.tests.failed},uniqueReceipts:result.inventory.unique,delta:result.simulation.deltaRange,marginCount:result.margins.quarters,priceCount:result.prices.n,fullMarginPanel:result.fullMarginPanel},null,2));
if(result.tests.failed || result.simulation.status!=='SIMULATION' || !scan.structurePassed)process.exitCode=1;
