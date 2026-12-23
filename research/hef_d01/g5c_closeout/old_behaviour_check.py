"""고치기 전 R6 묶음(인자로 준 폴더)에서 같은 질문을 해, 새 시험이 옛 동작을 잡는지 본다.
옛 코드가 새 기대를 만족하면(=결함이 없으면) 실패로 끝난다."""
import json,sys,re
from datetime import date
from pathlib import Path
old=Path(sys.argv[1]).resolve(); sys.path[:0]=[str(old),str(old/'upstream')]
from g5c.replay import select_version,read_rows
from g5c.boundaries import gate
from g5c.exact_unit import child_tags
rows=[r for r in read_rows(Path('G5B_RECEIPT_INDEX.csv.gz')) if r['reprt_code']=='11011']
def fam(c,p): return [r for r in rows if (r['corp_code'],r['period'])==(c,p)]
src=(old/'run_r6.py').read_text(encoding='utf-8'); r6=json.loads((old/'r6_result.json').read_text(encoding='utf-8'))
table=re.search(r"\{'':'ORIGINAL'[^}]*\}",src).group(); roles=eval(table)
def raises(f):
    try: f(); return None
    except Exception as e: return type(e).__name__
hl=fam('00299002','2014.12'); t=date(2015,5,16); orphan=fam('00111218','2014.12')
out={
 'HL홀딩스 2015-05-16: R3/R4가 쓰던 상태':(select_version(hl,t)[0],gate(hl,t)['status'],r6['real']['00299002']['2015-05-16']['public']['status']),
 '첨부추가 꼬리표':raises(lambda:roles['첨부추가']),
 "비고 '정'인데 후속 정정 없음 (00111218 2014.12)":select_version(orphan,date(2015,4,1))[0],
 '에너토크 보류 이유':r6['real']['00169215']['2023-08-15']['public']['status'],
 '하이록 보류 이유':r6['real']['00165060']['2024-03-26']['public']['status'],
 '실행 코드 안의 판정 규칙':("rule(b,'UNAFFECTED'" in src and "change={k:v for k,v in vals(z).items() if v!=vals(b)[k]}" in src),
 '차원이 segment 에 있는 XBRL 처리':'context_parts' in (old/'g5c/exact_unit.py').read_text(encoding='utf-8')}
want=[('SELECTED','SELECTED_NOT_ADMITTED','ORDER_EFFECT_OR_SOURCE_UNVERIFIED'),'KeyError','SELECTED','ORIGINAL_SCOPE_UNVERIFIED','ORIGINAL_SCOPE_UNVERIFIED',True,False]
print(json.dumps(out,ensure_ascii=False,indent=1))
assert list(out.values())==want,'옛 묶음에서 예상한 결함이 재현되지 않음'
print('고치기 전 결함 7개 재현')
