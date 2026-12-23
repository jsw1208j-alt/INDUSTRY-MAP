from __future__ import annotations
from datetime import date
import json,re
from .pit_facts import Hold,fail
TITLE=re.compile(r'(?P<lead>(?:\s*\[[^\]]+\])*)\s*(?P<kind>사업보고서|반기보고서)\s*\(\s*(?P<period>\d{4}\.\d{2})\s*\)\s*')
KINDS={'11011':'사업보고서','11012':'반기보고서'}
def gate(rows,as_of,withdrawals=None):
 """LEGACY, comparison only. The canonical decision is canonical.decide (R6 rule).
 Unique latest receipt only. Trust no inferred same-day sequence or effect."""
 cut=as_of.strftime('%Y%m%d');visible=[]
 for r in rows:
  d=r['rcept_dt'];fail(re.fullmatch(r'[0-9]{8}',d) is not None,'PUBLICATION_DATE_UNKNOWN')
  if d>=cut:continue
  n=r['rcept_no'];fail(re.fullmatch(r'[0-9]{14}',n) is not None and n[:8]==d,'VISIBLE_RECEIPT_DATE_MISMATCH')
  visible.append(r)
 ids=[r['rcept_no'] for r in visible];fail(len(ids)==len(set(ids)),'VISIBLE_RECEIPT_DUPLICATE')
 result={'as_of_kst':as_of.isoformat(),'receipt':None,'observations':[],'visible_receipts':sorted(ids),'approval':False}
 if not visible:return result|{'status':'NO_VISIBLE_FILING'}
 day=max(r['rcept_dt'] for r in visible);latest=[r for r in visible if r['rcept_dt']==day]
 if len(latest)!=1:return result|{'status':'VERSION_ORDER_UNPROVEN','candidates':sorted(r['rcept_no'] for r in latest)}
 row=latest[0];r=row['rcept_no'];tags=row['tags'].split('|') if row['tags'] else []
 originals=[x['rcept_no'] for x in visible if not x['tags']]
 if len(originals)!=1:return result|{'status':'ORIGINAL_UNPROVEN'}
 result['receipt']=r
 if any('철회' in x['tags'] for x in visible if x is not row):return result|{'status':'PRIOR_WITHDRAWAL_CHAIN_UNPROVEN'}
 if '철회' in tags:
  w=(withdrawals or {}).get(r)
  # This pilot accepts only an independently verified exact prior-head withdrawal.
  # With no programmatic primary-body verifier, production callers supply no such attestations.
  if not w:return result|{'status':'WITHDRAWAL_TARGET_UNVERIFIED'}
  earlier=max((x['rcept_dt'] for x in visible if x is not row),default=None)
  targets=[x['rcept_no'] for x in visible if x['rcept_dt']==earlier]
  if len(targets)!=1 or w.get('target_receipt')!=targets[0] or w.get('primary_evidence_verified') is not True:
   return result|{'status':'WITHDRAWAL_TARGET_UNVERIFIED'}
  return result|{'status':'WITHDRAWN'}
 if tags not in ([],['기재정정']):return result|{'status':'VERSION_EFFECT_UNPROVEN'}
 # Later receipt is not a silent repair of unresolved prior chains in this pilot.
 prior_days={}
 for x in visible:
  if x['rcept_dt']<day:prior_days[x['rcept_dt']]=prior_days.get(x['rcept_dt'],0)+1
 if any(v>1 for v in prior_days.values()):
  return result|{'status':'PRIOR_VERSION_ORDER_UNPROVEN'}
 if any(x['tags'] not in ('','기재정정') for x in visible if x is not row):
  return result|{'status':'PRIOR_VERSION_EFFECT_UNPROVEN'}
 return result|{'status':'SELECTED_NOT_ADMITTED','original_receipt':originals[0]}

def archived_chain(dataset,corp,period,kind,as_of=None):
 pages=[json.loads(dataset.member(k)) for k in sorted(dataset.source) if re.fullmatch(r'list/'+re.escape(corp)+r'/p\d+\.json',k)]
 fail(bool(pages),'NO_ARCHIVED_PAGES')
 n=int(pages[0]['total_page']); total=int(pages[0]['total_count'])
 fail(n==len(pages) and {int(p['page_no']) for p in pages}==set(range(1,n+1)) and
      all(p['status']=='000' and int(p['total_page'])==n and int(p['total_count'])==total for p in pages),'LIST_PAGINATION')
 cut=(as_of or date.max).strftime('%Y%m%d')
 raw=[r for p in pages for r in p['list']]
 fail(len(raw)==total and all(r['corp_code']==corp for r in raw),'LIST_IDENTITY_COUNT')
 def visible(r):
  d=r['rcept_dt'];fail(re.fullmatch(r'[0-9]{8}',d) is not None,'PUBLICATION_DATE_UNKNOWN')
  return d<cut
 raw=[r for r in raw if visible(r)]
 listing={}
 for q in raw:
  match=TITLE.fullmatch(q['report_nm'])
  if not match or match['kind']!=KINDS[kind] or match['period']!=period:continue
  key=q['rcept_no'];fail(key not in listing,'LIST_DUPLICATE')
  listing[key]=q|{'tags':'|'.join(re.findall(r'\[([^\]]+)\]',match['lead']))}
 ix={}
 for q in dataset.receipts:
  if (q['corp_code'],q['period'],q['reprt_code'])!=(corp,period,kind) or not visible(q):continue
  key=q['rcept_no'];fail(key not in ix,'INDEX_DUPLICATE');ix[key]=q
 fail(ix.keys()==listing.keys() and all(all(q[f]==listing[k][f] for f in ('rcept_dt','corp_code','report_nm','tags')) for k,q in ix.items()),'VISIBLE_RECEIPT_SET_OR_METADATA_MISMATCH')
 return sorted(listing.values(),key=lambda r:r['rcept_no'])
