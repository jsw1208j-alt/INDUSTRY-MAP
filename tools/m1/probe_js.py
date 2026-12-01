import re, urllib.request, json
from pathlib import Path
UA={"User-Agent":"Mozilla/5.0 (research; handari)"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=60) as r: return r.read().decode("utf-8","ignore")
def main(job):
    out={}
    for u in ["https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do","https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/list.do?year=2024",
              "https://opendart.fss.or.kr/js/dartCommon.js","https://opendart.fss.or.kr/js/util.js","https://opendart.fss.or.kr/js/search.js"]:
        t=get(u)
        for m in re.finditer(r"download_ext002|downloadFnlttZip|fl_nm", t):
            out.setdefault(u,[]).append(t[max(0,m.start()-600):m.start()+900])
    Path("research/m1/out/probe_js.json").write_text(json.dumps(out,ensure_ascii=False,indent=1),encoding="utf-8")
