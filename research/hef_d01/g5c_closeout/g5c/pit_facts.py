"""Bounded Gate 5-C source replay. No production fact_version writes."""
from __future__ import annotations
import argparse, calendar, csv, hashlib, io, json, re
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as X
from zipfile import ZipFile
from .replay import read_rows,index_by,check_bundle,replay

XI='http://www.xbrl.org/2003/instance'
XD='http://xbrl.org/2006/xbrldi'
ISO='http://www.xbrl.org/2003/iso4217'
DART_ID='http://dart.fss.or.kr/ifrs/CIK'
IFRS=re.compile(r'https?://xbrl\.(?:iasb|ifrs)\.org/taxonomy/\d{4}-\d{2}-\d{2}/ifrs(?:-full)?')
DART=re.compile(r'https?://(?:dart|opendart)\.fss\.or\.kr/taxonomy/\d{4}-\d{2}-\d{2}/(?:ifrs/dart|dart)')
CONCEPTS={'Revenue':'REVENUE','RevenueFromContractsWithCustomers':'REVENUE','GrossProfit':'GROSS_PROFIT','ProfitLoss':'PROFIT_LOSS','ProfitLossBeforeTax':'PRETAX_PROFIT','OperatingIncomeLoss':'OPERATING_PROFIT'}
AXIS='ConsolidatedAndSeparateFinancialStatementsAxis'
BIND={'ConsolidatedMember':'CONSOLIDATED','SeparateMember':'SEPARATE'}
class Hold(ValueError):pass
def fail(b,msg):
 if not b:raise Hold(msg)
def local(t):return t.rsplit('}',1)[-1]
def space(t):return t[1:].split('}',1)[0] if t.startswith('{') else ''
def xp(name):return '{'+XI+'}'+name
def dpoint(ctx,name):return ctx.findtext('./'+xp('period')+'/'+xp(name))
def parse_instance(data,corp,start,end):
 fail(len(data)<=30_000_000 and not re.search(rb'<!\s*(DOCTYPE|ENTITY)',data,re.I),'UNSAFE_XML')
 # Keep only unambiguous prefix bindings; never infer meanings from textual prefixes.
 pmap={}
 for _,(p,u) in X.iterparse(io.BytesIO(data),events=['start-ns']):
  if p in pmap and pmap[p]!=u:pmap[p]=None
  else:pmap[p]=u
 def resolve(value):
  p,n=(value.split(':',1) if ':' in value else ('',value))
  return pmap.get(p),n
 root=X.fromstring(data)
 fail(root.tag==xp('xbrl'),'NOT_XBRL')
 ctxs=index_by([x.attrib|{'obj':x} for x in root.findall(xp('context'))],'id')
 units=index_by([x.attrib|{'obj':x} for x in root.findall(xp('unit'))],'id')
 out={}
 for fact in root:
  symbol=local(fact.tag); namespace=space(fact.tag)
  if symbol not in CONCEPTS:continue
  if symbol=='OperatingIncomeLoss':
   if not (DART.fullmatch(namespace) or IFRS.fullmatch(namespace)):continue
  elif not IFRS.fullmatch(namespace):continue
  ctx_id=fact.get('contextRef')
  fail(ctx_id in ctxs,'UNKNOWN_CONTEXT')
  ctx=ctxs[ctx_id]['obj']
  if (dpoint(ctx,'startDate'),dpoint(ctx,'endDate'))!=(start,end):continue
  ident=ctx.findall('./'+xp('entity')+'/'+xp('identifier'))
  fail(len(ident)==1 and ident[0].get('scheme')==DART_ID and ident[0].text==corp,'ENTITY_MISMATCH')
  explicit=ctx.findall('.//{'+XD+'}explicitMember')
  typed=ctx.findall('.//{'+XD+'}typedMember')
  if typed or len(explicit)!=1:continue
  ax_ns,ax=resolve(explicit[0].get('dimension','')); me_ns,me=resolve(explicit[0].text or '')
  if not(ax_ns and me_ns and IFRS.fullmatch(ax_ns) and IFRS.fullmatch(me_ns) and ax==AXIS and me in BIND):continue
  scope=BIND[me]
  uid=fact.get('unitRef'); fail(uid in units,'UNKNOWN_UNIT')
  u=units[uid]['obj']
  measures=u.findall(xp('measure'))
  fail(len(u)==1 and len(measures)==1 and resolve(measures[0].text or '')==(ISO,'KRW'),'NON_KRW_OR_COMPOSITE_UNIT')
  raw=(fact.text or '').strip(); decimals=fact.get('decimals','')
  fail(fact.get('{http://www.w3.org/2001/XMLSchema-instance}nil','false') in ('false','0') and not list(fact) and re.fullmatch(r'[+-]?\d+',raw) is not None,'NON_INTEGER_OR_NIL_FACT')
  fail(decimals=='INF' or re.fullmatch(r'-?\d+',decimals) is not None,'UNPROVEN_PRECISION')
  # XBRL decimals is precision metadata, not a multiplier; XML fact is already KRW.
  key=(scope,CONCEPTS[symbol])
  fail(key not in out,'AMBIGUOUS_FACT')
  out[key]={'scope':scope,'fact':key[1],'concept_qname':fact.tag,'context_id':ctx_id,'unit_id':uid,'currency':'KRW','amount_unit':'won','decimals':decimals,'value_won':int(raw),'period_start':start,'period_end':end,'entity_id':corp}
 fail(bool(out),'NO_SUPPORTED_EXPLICIT_SCOPE_FACTS')
 return sorted(out.values(),key=lambda r:(r['scope'],r['fact']))

TITLE=re.compile(r"(?P<lead>(?:\s*\[[^\]]+\])*)\s*사업보고서\s*\(\s*(?P<period>\d{4}\.\d{2})\s*\)\s*")
def validate_prefix(index, pages, corp, period, as_of):
 cut=as_of.strftime('%Y%m%d')
 fail(bool(pages),'NO_ARCHIVED_LIST_PAGES')
 p0=pages[0]; total=int(p0['total_page']); count=int(p0['total_count'])
 fail(total==len(pages) and {int(p['page_no']) for p in pages}==set(range(1,total+1))
      and all(p['status']=='000' and int(p['total_page'])==total and int(p['total_count'])==count for p in pages),'LIST_PAGINATION_MISMATCH')
 raw=[r for p in pages for r in p['list']]
 fail(len(raw)==count,'LIST_COUNT_MISMATCH')
 def day(r):
  d=r['rcept_dt'];fail(re.fullmatch(r'\d{8}',d) is not None,'PUBLICATION_DATE_UNKNOWN')
  return d
 def ids(rr):
  fail(all(re.fullmatch(r'\d{14}',r['rcept_no']) and r['rcept_no'][:8]==r['rcept_dt'] for r in rr),'VISIBLE_RECEIPT_DATE_MISMATCH')
  return index_by(rr,'rcept_no')
 visible_doc=[]
 for r in raw:
  if day(r)>=cut:continue
  fail(r['corp_code']==corp,'LIST_ISSUER_MISMATCH')
  match=TITLE.fullmatch(r['report_nm'])
  if match and match['period']==period:
   visible_doc.append(r)
 ix=[r for r in index if r['corp_code']==corp and r['period']==period and r['reprt_code']=='11011' and r['report_kind']=='사업보고서' and day(r)<cut]
 aa=ids(visible_doc);bb=ids(ix)
 fail(aa.keys()==bb.keys(),'VISIBLE_RECEIPT_SET_MISMATCH')
 fail(all(all(aa[k][f]==bb[k][f] for f in ('corp_code','rcept_dt','report_nm')) for k in aa),'VISIBLE_RECEIPT_METADATA_MISMATCH')
 return ix

class Dataset:
 def __init__(self,ledger,bundles):
  self.ledger=ledger;self.bundles=bundles
  self.assets=index_by(read_rows(ledger/'G5B_ASSET_MANIFEST.csv'),'asset_name')
  self.source=index_by(read_rows(ledger/'G5B_SOURCE_MANIFEST.csv'),'raw_path')
  self.ledger_rows=read_rows(ledger/'G5B_COLLECTION_LEDGER.csv')
  self.receipts=read_rows(ledger/'G5B_RECEIPT_INDEX.csv.gz')
  self.captured={}
  self.sources_by_file={}
  for r in self.source.values():
   self.sources_by_file.setdefault(r['asset_name'],{})[r['raw_path']]=r
 def member(self,path):
  if path in self.captured:return self.captured[path]
  r=self.source[path];a=self.assets[r['asset_name']]
  fail(a['asset_sha256']==r['asset_sha256'],'ASSET_IDENTITY_MISMATCH')
  fail(re.fullmatch(r'[A-Za-z0-9_.-]+\.tar\.gz',a['asset_name']) is not None,'UNSAFE_ASSET_NAME')
  members=self.sources_by_file[a['asset_name']]
  d=check_bundle(self.bundles/a['asset_name'],a,members,keep=(path,))[path]
  self.captured[path]=d
  return d
 def evaluate(self,corp,period,start,end,as_of):
  # Bounded pilot: current ordinary 12-month annual reporting windows only.
  try:
   ed=date.fromisoformat(end); sd=date.fromisoformat(start)
   prev_end=date(ed.year-1,ed.month,calendar.monthrange(ed.year-1,ed.month)[1])
   fail(period==ed.strftime('%Y.%m') and ed.day==calendar.monthrange(ed.year,ed.month)[1] and sd==prev_end+timedelta(days=1),'CURRENT_FISCAL_PERIOD_MISMATCH')
  except (Hold,ValueError) as e:
   return dict(status='HOLD_FACTS',reason=str(e),corp_code=corp,period=period,as_of=as_of.isoformat(),receipt=None,time_mode='PUBLIC_AVAILABLE_RESEARCH',approval=False,observations=[])
  try:
   pages=[json.loads(self.member(k)) for k in sorted(self.source) if re.fullmatch(r'list/'+re.escape(corp)+r'/p\d+\.json',k)]
   prefix=validate_prefix(self.receipts,pages,corp,period,as_of)
  except (Hold,ValueError,KeyError,OSError) as e:
   return dict(status='HOLD_RECONCILIATION',reason=str(e),corp_code=corp,period=period,as_of=as_of.isoformat(),receipt=None,time_mode='PUBLIC_AVAILABLE_RESEARCH',approval=False,observations=[])
  r=replay(self.ledger,self.bundles,corp=corp,kind='사업보고서',period=period,as_of=as_of,receipt_rows=prefix)
  r['visible_receipts_verified_against_complete_archived_list']=sorted(q['rcept_no'] for q in prefix)
  r.update(time_mode='PUBLIC_AVAILABLE_RESEARCH',observations=[])
  if r['status'] not in ('SOURCE_VERIFIED','SOURCE_UNAVAILABLE'):return r
  receipt=r['receipt']; raw=f'xbrl/{receipt[:6]}/{receipt}.zip'
  candidates=[x for x in self.receipts if x['rcept_no']==receipt and x['corp_code']==corp and x['period']==period and x['reprt_code']=='11011']
  fail(len(candidates)==1,'SELECTED_RECEIPT_IDENTITY_AMBIGUOUS')
  row=candidates[0]
  public_evidence=[x for x in json.loads(self.member(row['source_file']))['list'] if x['rcept_no']==receipt]
  fail(len(public_evidence)==1 and all(public_evidence[0][k]==row[k] for k in ('corp_code','rcept_dt','report_nm')),'SELECTED_RECEIPT_NOT_IN_PRESERVED_LIST')
  r['publication_date_kst']=date(int(receipt[:4]),int(receipt[4:6]),int(receipt[6:8])).isoformat()
  r['available_from_kst']=(date.fromisoformat(r['publication_date_kst'])+timedelta(days=1)).isoformat()+'T00:00:00+09:00'
  r['source_document']=f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}'
  r['source_list_path']=row['source_file'];r['source_list_sha256']=self.source[row['source_file']]['sha256']
  r['issuer_as_listed_in_archive']=public_evidence[0]['corp_name']
  if r['status']=='SOURCE_UNAVAILABLE':
   attempts=[x for x in self.ledger_rows if x['task_type']=='xbrl' and x['task_key']==receipt]
   r['exact_receipt_collection_status']=attempts[-1]['status'] if attempts else 'NOT_IN_LEDGER'
   r['exact_receipt_dart_status']=attempts[-1]['dart_status'] if attempts else None
   return r
  r['source_zip_path']=raw;r['source_asset']=self.source[raw]['asset_name'];r['source_asset_sha256']=self.source[raw]['asset_sha256']
  ok=[x for x in self.ledger_rows if x['task_type']=='xbrl' and x['task_key']==receipt and x['status']=='OK' and x['raw_path']==raw and x['sha256']==r['sha256']]
  fail(len(ok)==1,'COLLECTION_PROVENANCE_UNKNOWN');r['archived_fetch_utc']=ok[0]['fetched_at_utc']
  try:
   with ZipFile(io.BytesIO(self.member(raw))) as z:
    names=[i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith('.xbrl')]
    fail(len(names)==1 and names[0].file_size<=30_000_000,'AMBIGUOUS_OR_OVERSIZE_INSTANCE')
    instance=z.read(names[0])
    r['instance_name']=names[0].filename;r['instance_sha256']=hashlib.sha256(instance).hexdigest()
    r['observations']=parse_instance(instance,corp,start,end)
   r['status']='FACTS_REPLAYED_RESEARCH'
  except (Hold,ValueError,X.ParseError) as e:
   r['status']='HOLD_FACTS';r['reason']=str(e)
  return r

 def load_receipt(self,corp,code,period,start,end,row):
  """Facts of one explicitly named receipt. Makes no version choice at all."""
  receipt=row['rcept_no'];months={'11011':12,'11012':6}[code];kind={'11011':'사업보고서','11012':'반기보고서'}[code]
  ed=date.fromisoformat(end);sd=date.fromisoformat(start);y,m=divmod(ed.year*12+ed.month-1-months,12)
  fail(period==ed.strftime('%Y.%m') and ed.day==calendar.monthrange(ed.year,ed.month)[1] and
       sd==date(y,m+1,calendar.monthrange(y,m+1)[1])+timedelta(days=1),'CURRENT_FISCAL_PERIOD_MISMATCH')
  ix=[x for x in self.receipts if x['rcept_no']==receipt and (x['corp_code'],x['period'],x['reprt_code'],x['report_kind'])==(corp,period,code,kind)]
  fail(len(ix)==1 and all(ix[0][f]==row[f] for f in ('rcept_dt','report_nm','tags')),'SELECTED_RECEIPT_IDENTITY_AMBIGUOUS')
  listed=[x for x in json.loads(self.member(ix[0]['source_file']))['list'] if x['rcept_no']==receipt]
  fail(len(listed)==1 and all(listed[0][k]==ix[0][k] for k in ('corp_code','rcept_dt','report_nm')),'SELECTED_RECEIPT_NOT_IN_PRESERVED_LIST')
  pub=date(int(receipt[:4]),int(receipt[4:6]),int(receipt[6:8]))
  r=dict(corp_code=corp,period=period,reprt_code=code,fiscal_q={'11011':4,'11012':2}[code],receipt=receipt,approval=False,observations=[],
         publication_date_kst=pub.isoformat(),available_from_kst=(pub+timedelta(days=1)).isoformat()+'T00:00:00+09:00',
         source_document=f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}',
         source_list_path=ix[0]['source_file'],source_list_sha256=self.source[ix[0]['source_file']]['sha256'])
  raw=f'xbrl/{receipt[:6]}/{receipt}.zip'
  if raw not in self.source:
   tries=[x for x in self.ledger_rows if x['task_type'] in ('xbrl','xbrl_recheck') and x['task_key']==receipt]
   return r|dict(status='SOURCE_UNAVAILABLE',collection=[dict(task=x['task_type'],status=x['status'],dart=x['dart_status']) for x in tries])
  data=self.member(raw);r.update(source_zip_path=raw,source_asset=self.source[raw]['asset_name'],source_asset_sha256=self.source[raw]['asset_sha256'],sha256=hashlib.sha256(data).hexdigest())
  ok=[x for x in self.ledger_rows if x['task_type']=='xbrl' and x['task_key']==receipt and x['status']=='OK' and x['raw_path']==raw and x['sha256']==r['sha256']]
  fail(len(ok)==1,'COLLECTION_PROVENANCE_UNKNOWN');r['archived_fetch_utc']=ok[0]['fetched_at_utc']
  try:
   with ZipFile(io.BytesIO(data)) as z:
    fail(len(z.namelist())==len(set(z.namelist())) and z.testzip() is None,'INVALID_XBRL_ZIP')
    names=[i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith('.xbrl')]
    fail(len(names)==1 and names[0].file_size<=30_000_000,'AMBIGUOUS_OR_OVERSIZE_INSTANCE')
    instance=z.read(names[0])
   r.update(instance_name=names[0].filename,instance_sha256=hashlib.sha256(instance).hexdigest(),observations=parse_instance(instance,corp,start,end),status='FACTS_REPLAYED_RESEARCH')
  except (Hold,ValueError,X.ParseError) as e:
   r.update(status='HOLD_FACTS',reason=str(e))
  return r

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('case');p.add_argument('dates',nargs='+');p.add_argument('--bundle',default='bundles');a=p.parse_args()
 c,period,start,end=a.case.split(',')
 d=Dataset(Path('.'),Path(a.bundle))
 print(json.dumps([d.evaluate(c,period,start,end,date.fromisoformat(t)) for t in a.dates],ensure_ascii=False,indent=2))
