"""동결 공시목록의 완전성 검사. 값을 만들거나 고르지 않고, 보류 사유만 낸다.

DART 목록의 비고(rm) '정'은 '이 접수 뒤에 정정이 있다'는 표시다. 비고는 수집 시점(2026)의
관측이므로 과거 시점의 정보로 쓰지 않는다. 여기서는 동결 목록에 빠진 정정이 있는지 보는
자료 품질 신호로만 쓰며, 결과는 언제나 보류 방향이다.
"""
import calendar,re
from collections import Counter,defaultdict
from datetime import date

CORRECTION={'기재정정','첨부정정'}
REPORTS=('11011','11012')
LABEL_LAG_DAYS=200   # 결산월이 그 회사의 다른 사업보고서와 다르고 첫 접수가 이보다 늦으면 기간 표기를 의심
NO_SUCCESSOR='REMARK_CORRECTION_NOT_IN_LIST'
PARENT_UNMARKED='AMENDMENT_PARENT_REMARK_MISSING'
LABEL='PERIOD_LABEL_INCONSISTENT'
SPLIT='PERIOD_LABEL_SPLIT_COUNTERPART'
ORDER=(LABEL,SPLIT,NO_SUCCESSOR,PARENT_UNMARKED)

def ymd(s): return date(int(s[:4]),int(s[4:6]),int(s[6:8]))
def tags(r): return set(r['tags'].split('|')) if r['tags'] else set()
def is_correction(r): return bool(tags(r)&CORRECTION)
def period_end(p):
    y,m=map(int,p.split('.')); return date(y,m,calendar.monthrange(y,m)[1])
def key(r): return (r['corp_code'],r['reprt_code'],r['period'])
def in_family(r): return r['reprt_code'] in REPORTS and bool(r['report_kind']) and bool(r['period'])

def families(index):
    out=defaultdict(list)
    for r in index:
        if in_family(r): out[key(r)].append(r)
    return dict(out)

def unmatched_remarks(rows):
    """'정'이 붙었는데 뒤따르는 정정 판본이 같은 가족에 없는 접수."""
    bad=[]
    for r in rows:
        if '정' not in r['rm']: continue
        others=[x for x in rows if x is not r and is_correction(x)]
        later=any(x['rcept_dt']>r['rcept_dt'] for x in others)
        # 같은 날이면 마지막 정정에는 '정'이 없어야 한다. 접수번호 크기로 순서를 정하지 않는다.
        same=any(x['rcept_dt']==r['rcept_dt'] and '정' not in x['rm'] for x in others)
        if not later and not same: bad.append(r)
    return bad

def unmarked_parents(rows):
    """뒤 날짜에 정정이 있는데 앞 접수에 '정'이 없는 경우. (정정, 앞 접수) 쌍."""
    return [(a,r) for a in rows if is_correction(a) for r in rows
            if r['rcept_dt']<a['rcept_dt'] and '정' not in r['rm']]

def scan(index):
    """돌려주는 holds: {가족: [{reason, receipts, from_day}]}. from_day 다음 날부터 보류한다."""
    fam=families(index); holds=defaultdict(list); ledger=[]
    months=defaultdict(Counter)
    for c,rc,p in fam:
        if rc=='11011': months[c][p[-2:]]+=1
    def add(k,reason,rows,day,note=''):
        holds[k].append(dict(reason=reason,receipts=sorted(r['rcept_no'] for r in rows),from_day=day,note=note))
    for k,rows in fam.items():
        bad=unmatched_remarks(rows)
        if bad: add(k,NO_SUCCESSOR,bad,min(r['rcept_dt'] for r in bad))
        for a in {id(a):a for a,_ in unmarked_parents(rows)}.values():
            add(k,PARENT_UNMARKED,[a]+[r for x,r in unmarked_parents(rows) if x is a],a['rcept_dt'])
        first=min(r['rcept_dt'] for r in rows); lag=(ymd(first)-period_end(k[2])).days
        annual=months.get(k[0])
        odd=bool(annual) and k[1]=='11011' and k[2][-2:]!=annual.most_common(1)[0][0]
        if lag<=0 or (odd and lag>LABEL_LAG_DAYS):
            add(k,LABEL,rows,first,f'첫 접수까지 {lag}일, 이 회사 사업보고서 결산월 분포 {dict(annual or {})}')
            # 같은 회사에서 30일 안에 접수된, 최초본이 없는 가족은 갈라진 짝으로 본다.
            for j,others in fam.items():
                if j[:2]==k[:2] and j!=k and all(o['tags'] for o in others) and \
                   0<=(ymd(min(o['rcept_dt'] for o in others))-ymd(first)).days<=30:
                    add(j,SPLIT,others,min(o['rcept_dt'] for o in others),f'짝: {k[2]} 표기 가족')
    for r in index:
        if in_family(r) or not re.search('사업보고서|반기보고서',r['report_nm']): continue
        if is_correction(r) and not r['period']:
            ledger.append(dict(reason='CORRECTION_WITHOUT_PERIOD',row=r,note='어느 가족에도 넣지 않고 원천으로도 쓰지 않는다'))
        elif '정' in r['rm'] and not any(x is not r and x['corp_code']==r['corp_code'] and x['period']==r['period']
              and is_correction(x) and x['rcept_dt']>=r['rcept_dt'] and x['report_kind']==r['report_kind']
              and re.sub(r'\[[^\]]+\]','',x['report_nm']).strip()==re.sub(r'\[[^\]]+\]','',r['report_nm']).strip() for x in index):
            ledger.append(dict(reason='NON_REPORT_REMARK_CORRECTION_NOT_IN_LIST',row=r,note='재무 판본이 아닌 신고서라 가족 보류 대상이 아니며 기록만 남긴다'))
    return dict(holds),ledger

def active(holds,family,cut_day):
    """cut_day(date) 조회에서 켜져 있는 보류 중 하나. 없으면 None."""
    live=[h for h in holds.get(family,()) if ymd(h['from_day'])<cut_day]
    return min(live,key=lambda h:ORDER.index(h['reason'])) if live else None
