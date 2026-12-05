from versioning import grade_version,currency_unit,compare_verdict
import json
R=[]
def check(n,a,e):R.append(dict(case=n,actual=a,expected=e,status='PASS' if a==e else 'FAIL'))
for code,y,rc,p,d,o,b,k in [('058630','2019','11012','2019.06','20190814','20190814001267','20190814002112','반기보고서'),('084870','2020','11011','2020.12','20210318','20210318001128','20210318001348','사업보고서')]:
 F=[[o,d,f'{k} ({p})'],[b,d,f'[기재정정]{k} ({p})']];check(code+' original',grade_version(o,F,y,rc)['grade'],'U');check(code+' amendment',grade_version(b,F,y,rc)['grade'],'B')
F=[['20200331000001','20200331','사업보고서 (2019.12)'],['20200401000002','20200401','[미확인태그]사업보고서 (2019.12)']]
check('unknown amendment tag',grade_version(F[1][0],F,'2019','11011')['grade'],'U')
check('missing receipt',grade_version('20200403000004',F,'2019','11011')['grade'],'U')
check('invalid currency',currency_unit('UNKNOWN')[2],'CURRENCY_UNCONFIRMED')
check('whitespace currency',currency_unit(' ')[2],'CURRENCY_UNCONFIRMED')
check('multi-candidate',compare_verdict(100,[100,200],'KRW'),'MULTI_CANDIDATE')
print(json.dumps(R,ensure_ascii=False,indent=2))
