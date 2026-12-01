"""Read-only layout diagnosis. No diagnostic value may enter the recovery ledger."""
import io
import json
import os
import re
import zipfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import build_cards as bc
from tools.dart_document_notes import (
    _NoteFragments, escape_literal_ampersands, normalized_label, compact,
    all_anchors, extract_document, cells, NAMES, CASH, ADJ, HEAD,
)
from tools.dart_xbrl_notes import receipt_from_rows, parse_xml, NoteError, MAX_ZIP, MAX_XML, MAX_TOTAL, MAX_FILES

TARGETS = ("abl","contec","dongbu","himart","interflex","kohyoung","lxsemi","pumtech","taihan")
REPORT = {"taihan": ("2025","11011")}

def read_primary(blob, receipt):
    if len(blob)>MAX_ZIP:
        raise NoteError("ZIP_SIZE_LIMIT")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        infos=z.infolist()
        if len(infos)>MAX_FILES or sum(i.file_size for i in infos)>MAX_TOTAL:
            raise NoteError("ZIP_EXPANSION_LIMIT")
        files=[i for i in infos if not i.is_dir() and i.filename.lower().endswith(".xml")]
        primary=[i for i in files if i.filename==receipt+".xml"]
        selected=primary if len(primary)==1 else files
        if len(selected)!=1 or selected[0].file_size>MAX_XML or selected[0].flag_bits&1:
            raise NoteError("PRIMARY_DOCUMENT_UNVERIFIED")
        with z.open(selected[0]) as f:
            raw=f.read(MAX_XML+1)
        if len(raw)>MAX_XML:
            raise NoteError("XML_SIZE_LIMIT")
        return raw,selected[0].filename

def analyze(raw):
    # HTMLParser is a locator only. It never authorizes an accounting value.
    raw=re.sub(rb"""<!DOCTYPE\s+DOCUMENT\s+SYSTEM\s+(['"])dart[0-9]*\.dtd\1\s*>""",b"",raw,count=1,flags=re.I)
    raw,repairs=escape_literal_ampersands(raw)
    source=raw.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)",source,re.I) or "\x00" in source:
        raise NoteError("UNSAFE_XML")
    scan=_NoteFragments(source)
    scan.feed(source)
    scan.close()
    heading=""
    scope_hint=""
    context=[]
    headings=[]
    tables=[]
    for i,(kind,body,frag) in enumerate(scan.events):
        if kind=="text":
            s=body.strip()
            n=compact(s)
            if n in {"연결재무제표주석","연결재무제표에대한주석","재무제표주석","재무제표에대한주석","별도재무제표주석"}:
                scope_hint=s
            if re.match(r"^\d{1,3}[.．)]\s*\S",s) and len(s)<180:
                heading=s
            if "현금흐름" in n and len(s)<180:
                headings.append({"index":i,"heading":s,"scope_hint":scope_hint,"exact_heading":bool(HEAD.fullmatch(s))})
            if s and len(s)<240:
                context=(context+[s])[-5:]
            continue
        if kind!="table":
            continue
        # Keep only D&A-related table fragments; strict XML errors remain diagnostic.
        if not any(q in frag for q in ("감가상각","무형자산상각","무형자산 상각")):
            continue
        try:
            root,_=parse_xml(frag.encode())
            rows=list(cells(root))
            matched=[]
            for row in rows:
                labels=[normalized_label(c) for c in row]
                if any(c in NAMES or c in CASH or c in ADJ or "감가상각" in c or "무형자산상각" in c or c in {"합계","소계"} for c in labels):
                    matched.append(row)
            if not matched:
                continue
            merged=sum(1 for c in root.iter() if c.get("ROWSPAN",c.get("rowspan","1"))!="1" or c.get("COLSPAN",c.get("colspan","1"))!="1")
            rec={"index":i,"heading":heading,"scope_hint":scope_hint,"context":context[:],
                 "rows":len(rows),"column_counts":sorted(set(map(len,rows))),"merged_cells":merged,
                 "header":rows[:4],"matched":matched[:22]}
        except NoteError as e:
            rec={"index":i,"heading":heading,"scope_hint":scope_hint,"context":context[:],"strict_fragment_error":str(e)}
        rank=0 if "현금흐름" in compact(heading) or any("현금흐름" in compact(s) or "비현금" in compact(s) for s in context) else 1
        tables.append((rank,i,rec))
    return {"literal_ampersands":repairs,"cash_headings":headings[:60],
            "tables":[x[2] for x in sorted(tables)[:18]],"related_table_count":len(tables)}

def run_one(cid,dart,corp,index):
    out={"id":cid,"status":"HOLD"}
    try:
        card=json.loads(Path("data/cards",cid+".json").read_text())["_fin"]
        scope={"연결":"CFS","별도":"OFS"}[card["fs_word"]]
        year,report=REPORT.get(cid,("2026","11014"))
        code=corp[str(index[cid]["code"]).zfill(6)]
        rows=dart.get("fnlttSinglAcntAll.json",corp_code=code,bsns_year=year,reprt_code=report,fs_div=scope).get("list",[])
        receipt=receipt_from_rows(rows)
        if not receipt:
            raise NoteError("RECEIPT_UNVERIFIED")
        blob=dart.raw("document.xml",rcept_no=receipt)
        raw,member=read_primary(blob,receipt)
        anchors={"current":all_anchors(rows,"thstrm_amount")}
        if report!="11011":
            anchors["prior"]=all_anchors(rows,"frmtrm_amount")
        strict=extract_document(blob,scope=scope,anchors=anchors,receipt=receipt)
        out.update(status="DIAGNOSED",receipt=receipt,member=member,scope=scope,year=year,report=report,anchors=anchors,
                   strict_reason=strict.get("reason"),strict_diagnostics=strict.get("diagnostics",[]),layout=analyze(raw))
    except Exception as exc:
        out["reason"]=str(exc) if isinstance(exc,NoteError) else type(exc).__name__
    print("NOTE_LAYOUT_ROW "+json.dumps(out,ensure_ascii=False),flush=True)
    return out

def main():
    key=os.environ.get("DART_API_KEY","").strip()
    if not key:
        raise SystemExit("NO_DART_KEY")
    dart=bc.Dart(key,pause=.8)
    corp=dart.corp_codes()
    index=json.loads(Path("data/cards/index.json").read_text())["cards"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(lambda cid:run_one(cid,dart,corp,index),TARGETS))
    summary={"attempted":len(rows),"diagnosed":sum(r["status"]=="DIAGNOSED" for r in rows)}
    Path("dna-note-layout.json").write_text(json.dumps({"summary":summary,"rows":rows},ensure_ascii=False,indent=2))
    print("NOTE_LAYOUT_SUMMARY "+json.dumps(summary),flush=True)

if __name__=="__main__":
    main()
