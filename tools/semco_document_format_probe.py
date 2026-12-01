"""Read-only diagnostic of real Samsung Electro-Mechanics document archives."""
import io
import json
import os
import re
import sys
import zipfile
import html
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_cards as bc
from tools.dart_document_notes import extract_document, find_anchor, recover_document
from tools.dart_xbrl_notes import receipt_from_rows

class Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events, self.stack, self.table, self.row, self.cell = [], [], None, None, None
        self.block = None
    def handle_starttag(self, tag, attrs):
        if tag in {"p","title","subtitle","caption","span"} and self.table is None and self.block is None:
            self.block = [tag, []]
        if tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in {"td","th","te","tu"} and self.row is not None:
            self.cell = []
    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
        elif self.block is not None:
            self.block[1].append(data)
    def handle_endtag(self, tag):
        if tag in {"td","th","te","tu"} and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.events.append(("table", self.table))
            self.table = self.row = self.cell = None
        elif self.block is not None and tag == self.block[0]:
            self.events.append(("text", " ".join("".join(self.block[1]).split())))
            self.block = None

def log(kind, item):
    print(kind+" "+json.dumps(item, ensure_ascii=False), flush=True)

def diagnose(blob, receipt):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for inf in z.infolist():
            if not inf.filename.lower().endswith(".xml") or inf.file_size > 24*1024*1024:
                continue
            raw=z.read(inf)
            s=raw.decode("utf-8-sig")
            # Inspect strict error separately, without network or DTD resolution.
            s0=re.sub(r"""<!DOCTYPE\s+DOCUMENT\s+SYSTEM\s+(['"])dart[0-9]*\.dtd\1\s*>""","",s,count=1,flags=re.I)
            entry={"receipt":receipt,"member":inf.filename,"size":len(raw),"declaration":s[:200]}
            try:
                ET.fromstring(s0)
                entry["strict"]="OK"
            except ET.ParseError as e:
                line,col=e.position
                rows=s0.splitlines()
                entry.update(strict=str(e), line=line, column=col,
                    error_excerpt=rows[line-1][max(0,col-75):col+75] if line<=len(rows) else "")
            entry["named_entities"]=sorted(set(re.findall(r"&([A-Za-z][A-Za-z0-9]+);",s)))[:40]
            log("DOCUMENT_FORMAT",entry)
            parser=Scan()
            parser.feed(s0)
            ev=parser.events
            for i,(kind,item) in enumerate(ev):
                if kind!="text" or not re.search(r"^\d{1,3}[.．]\s*(?:연결|별도)?\s*현금흐름표",item):
                    continue
                log("NOTE_HEADING",{"receipt":receipt,"index":i,"title":item})
                for j,(k,v) in enumerate(ev[i+1:i+55],i+1):
                    if k=="text":
                        if re.match(r"^\d{1,3}[.．]\s*\S",v):
                            break
                        if v and len(v)<300:
                            log("NOTE_TEXT",{"receipt":receipt,"i":j,"text":v})
                    else:
                        target=[row for row in v if any(any(term in c for term in ("감가상각","무형자산상각","창출된 현금","창출된현금","당기","전기","당분기","전분기","단위")) for c in row)]
                        if target:
                            log("NOTE_TABLE",{"receipt":receipt,"i":j,"rows":len(v),"header":v[:3],"matches":target[:20]})
def main():
    key=os.environ.get("DART_API_KEY","").strip()
    if not key:
        log("PROBE_STATUS",{"status":"NO_DART_KEY"})
        sys.exit(1)
    d=bc.Dart(key,pause=.3)
    try:
        corp=d.corp_codes()["009150"]
        archive_cache, all_rows = {}, {}
        for y,report in (("2026","11014"),("2025","11011")):
            rows=d.get("fnlttSinglAcntAll.json",corp_code=corp,bsns_year=y,reprt_code=report,fs_div="CFS").get("list",[])
            receipt=receipt_from_rows(rows)
            if not receipt:
                raise ValueError("receipt missing")
            all_rows[report]=rows
            archive_cache[receipt]=d.raw("document.xml",rcept_no=receipt)
            anchors={"current":find_anchor(rows,"thstrm_amount")}
            if report!="11011":
                anchors["prior"]=find_anchor(rows,"frmtrm_amount")
            log("ANCHORS",{"receipt":receipt,"anchors":anchors})
            log("STRICT_RESULT",extract_document(archive_cache[receipt],scope="CFS",anchors=anchors,receipt=receipt))
        class CachedDart:
            def raw(self,endpoint,**kw):
                if endpoint!="document.xml":
                    raise ValueError("unsupported endpoint")
                return archive_cache[kw["rcept_no"]]
        cr,ar=all_rows["11014"],all_rows["11011"]
        result=recover_document(CachedDart(),current_rows=cr,annual_rows=ar,current=bc.extract_all(cr),
                                annual=bc.extract_all(ar),year=2026,report="11014",scope="CFS")
        expected=1009278667000
        # Disclosed benchmark is a test, never a value used by the collector.
        match=result["status"]=="OK" and result.get("ttm")==expected
        log("SEMCO_LIVE_TTM",{"status":result["status"],"ttm":result.get("ttm"),"expected":expected,
                             "match":match,"reason":result.get("reason"),"current":result.get("current"),
                             "annual":result.get("annual")})
        Path("semco-document-live-result.json").write_text(json.dumps({"result":result,"expected":expected,"match":match},ensure_ascii=False,indent=2),encoding="utf-8")
        if not match:
            sys.exit(1)
    except Exception as e:
        log("PROBE_STATUS",{"status":"FAILED","type":type(e).__name__})
        sys.exit(1)
if __name__=="__main__":
    main()
