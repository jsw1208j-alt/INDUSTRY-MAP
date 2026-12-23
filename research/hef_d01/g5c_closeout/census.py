"""동결 색인 전체(사업·반기 59,609 가족)에서 세 규칙의 답을 다시 센다.

금액은 읽지 않는다. 최초본은 '원본 XBRL이 있으면 통제 항목이 모두 읽힌다'고 가정하므로
정본 규칙의 '값 있음'은 상한이다. 정정은 등록부에 있는 것만 인정한다.
"""
import json,sys,csv
from collections import Counter
from datetime import timedelta
from pathlib import Path
import canonical,completeness,registry
from canonical import VALUE,day,midnight
from replay_versions import Rule
from g5c.boundaries import gate
from g5c.pit_facts import Hold
from g5c.replay import index_by,read_rows,select_version

KEY=frozenset({('ANY','STRUCTURE_ONLY')})
def run(base=Path('.')):
    index=read_rows(base/'G5B_RECEIPT_INDEX.csv.gz'); source=index_by(read_rows(base/'G5B_SOURCE_MANIFEST.csv'),'raw_path')
    holds,ledger=completeness.scan(index); fam=completeness.families(index)
    effects={e['child']['receipt']:e for e in registry.load()['effects']}
    c=Counter(); by=Counter(); families=Counter(); split=set(); split_annual=set(); latest=Counter(); examples={}; touched=Counter()
    for k,rows in fam.items():
        def digest(n): return source.get(f'xbrl/{n[:6]}/{n}.zip',{}).get('sha256')
        fs=[canonical.filing(r,k,digest(r['rcept_no'])) for r in rows]; d={f.n:f.digest for f in fs}
        rules=[Rule(f.n,f.digest,k,(),'FULL',tuple((q,1) for q in KEY),(),f.day) for f in fs if f.role=='ORIGINAL' and f.digest]
        rules+=[Rule(f.n,f.digest,k,((effects[f.n]['parent']['receipt'],d[effects[f.n]['parent']['receipt']]),),'UNAFFECTED',(),tuple(KEY),f.day) for f in fs if f.n in effects]
        for pub in sorted({f.day for f in fs}):
            t=pub+timedelta(days=1); c['family_dates']+=1
            try: s,row=select_version(rows,t)
            except ValueError as e: s,row='REJECTED_'+str(e).replace(' ','_').upper(),None; c['receipt_date_mismatch_family_dates']+=1
            try: g=gate(rows,t)
            except Hold as e: g={'status':'HOLD_'+str(e),'receipt':None}
            old=s=='SELECTED'; mid=g['status'].startswith('SELECTED')
            res=canonical.decide(fs,rules,holds,family=k,t=midnight(t),keys=KEY); new=res['status']==VALUE
            c['select_version_selects']+=old; c['gate_selects']+=mid; c['canonical_selects_upper_bound']+=new
            if old and not mid:
                split.add(k); c['select_version_selects_but_gate_holds']+=1
                c['of_those_canonical_selects']+=new
                if k[1]=='11011': split_annual.add(k)
            if new and not old: c['canonical_selects_but_select_version_holds']+=1; examples.setdefault('canonical_only',[k,str(t)])
            if new and old and res['head']!=row['rcept_no']: c['both_select_different_receipt']+=1
            if old and not new:
                why=res['status'] if res['completeness'] else (res['blocking'][-1]['reasons'][0] if res['blocking'] else res['status'])
                by[why]+=1
            if res['completeness']: touched[res['status']]+=1
        latest['select_version_with_xbrl_now_held']+=bool(old and d.get(row['rcept_no']) and not new); latest['select_version_with_xbrl']+=bool(old and d.get(row['rcept_no']))
        latest['families']+=1; latest['select_version']+=old; latest['gate']+=mid; latest['canonical_upper_bound']+=new
        latest['with_correction_or_attachment']+=any(f.role!='ORIGINAL' for f in fs)
    roles=Counter(canonical.role(r['tags']) for v in fam.values() for r in v)
    remark=Counter()
    for rows in fam.values():
        for r in rows:
            if any(completeness.is_correction(a) and a['rcept_dt']>r['rcept_dt'] for a in rows): remark['marked' if '정' in r['rm'] else 'unmarked']+=1
    c['families_select_version_selects_but_gate_holds']=len(split); c['annual_families_same']=len(split_annual)
    out=dict(approval=False,note=__doc__.strip(),counts=dict(c),as_of_last_filing=dict(latest),old_selected_now_held_by_reason=dict(by.most_common()),
      completeness_hold_family_dates=dict(touched),roles=dict(roles),receipts_followed_by_correction=dict(remark),examples=examples)
    rows=[]
    for k,hs in sorted(holds.items()):
        for h in hs: rows.append([*k,h['reason'],'|'.join(h['receipts']),h['from_day'],'FAMILY_HOLD',h['note']])
    for l in ledger: r=l['row']; rows.append([r['corp_code'],r['reprt_code'],r['period'],l['reason'],r['rcept_no'],r['rcept_dt'],'RECORD_ONLY',l['note']])
    return out,rows
if __name__=='__main__':
    out,rows=run()
    Path('census_result.json').write_text(json.dumps(out,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    with open('COMPLETENESS_HOLDS.csv','w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f); w.writerow(['corp_code','reprt_code','period','reason','receipts','from_day','effect','note']); w.writerows(rows)
    print(json.dumps({k:v for k,v in out.items() if k!='note'},ensure_ascii=False,indent=1))
