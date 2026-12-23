"""고치기 전 묶음과 지금 결과를 조회 하나씩 비교한다. 인자: 옛 R3 stage3_result.json, 옛 R6 r6_result.json"""
import csv,json,sys
from pathlib import Path
o3=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['result']; o6=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))['real']
n3=json.loads(Path('stage3_result.json').read_text(encoding='utf-8'))['result']; n6=json.loads(Path('r6_result.json').read_text(encoding='utf-8'))['real']
name={'00413046':'셀트리온','00299002':'HL홀딩스','01183407':'이십일스토어','00169215':'에너토크','00165060':'하이록코리아'}
rows=[]
for q,v in n3.items():
    c,t=q.split('|'); a=o3.get(q); b=o6.get(c,{}).get(t); w=n6[c][t]['public']
    why='; '.join(x['receipt']+' '+'+'.join(x['reasons']) for x in w['blocking'])
    vals=lambda r:sorted((x[0],x[1],x[2]) for x in r['rows'])
    same_values=a is None or vals(a)==vals(v)
    kind='새로 더한 조회' if a is None else ('R3/R4 답이 바뀜' if not same_values else ('보류 이유가 바뀜' if b['public']['status']!=w['status'] or a['status']!=v['status'] else '같음'))
    if b and b['public']['status']=='RESEARCH_VALUE': assert b['public']['cells']==w['cells'] and b['public']['head']==w['head'],q
    rows.append([name[c],t,a['status'] if a else '',a['receipt'] if a else '',b['public']['status'] if b else '',v['status'],v['receipt'] or '',why,kind])
with open('BEFORE_AFTER.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f); w.writerow(['회사','조회일(KST 0시)','전 R3/R4 상태','전 R3/R4 접수번호','전 R6 상태','지금 상태(R3·R4·R6 공통)','지금 접수번호','보류를 일으킨 접수와 이유','변화']); w.writerows(rows)
from collections import Counter; print(Counter(r[-1] for r in rows)); [print(r) for r in rows if r[-1]!='같음']
