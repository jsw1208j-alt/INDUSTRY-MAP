"""Capture immutable DART regression inputs, independent of recovery note selection.
Research only. Raw filing archives are short-lived CI artifacts, never committed.
No data writes, approvals, or credentials in output.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import build_cards as bc
from tools.dna_note_layout_probe import read_primary
from tools.dart_document_notes import (
    _NoteFragments, escape_literal_ampersands, extract_document, cells, blocks,
    local, txt, compact, section_scope, asset_heading, HEAD, note_scope,
)
from tools.dart_xbrl_notes import receipt_from_rows, parse_xml, NoteError

TARGETS=("abl","dongbu","himart","interflex","lxsemi","pumtech","taihan")
PERIODS=(("2026","11014"),("2025","11011"))
# Exact observed quarterly receipts pin this cohort. Annual receipts are
# selected by the scoped full-statement API, then recorded and hashed.
Q3={"abl":"20261116001483","dongbu":"20261116002160","himart":"20261116000199",
    "interflex":"20261113001227","lxsemi":"20261116001373","pumtech":"20261116001860",
    "taihan":"20261113000584"}
ANNUAL={"lxsemi":"20260318001308","taihan":"20260318001418"}
ASSET_WORDS=("유형자산","사용권자산","리스","투자부동산")
NOTE_WORDS=ASSET_WORDS+("현금흐름",)
DEP_WORDS=("감가상각","무형자산상각","무형자산 상각","사용권자산 상각")
MAX_CONTEXT=180

def sha(data):return hashlib.sha256(data).hexdigest()
def clean(raw):
    raw=re.sub(rb"""<!DOCTYPE\s+DOCUMENT\s+SYSTEM\s+(['"])dart[0-9]*\.dtd\1\s*>""",b"",raw,count=1,flags=re.I)
    raw,repairs=escape_literal_ampersands(raw)
    source=raw.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)",source,re.I) or "\x00" in source:
        raise NoteError("UNSAFE_XML")
    return raw,source,repairs

def spans(table):
    return [[{"text":txt(c),"rowspan":c.get("ROWSPAN",c.get("rowspan","1")),
              "colspan":c.get("COLSPAN",c.get("colspan","1")),"tag":local(c.tag)}
             for c in tr if local(c.tag).upper() in {"TD","TH","TE","TU"}]
            for tr in table.iter() if local(tr.tag).upper()=="TR"]

def short_row(row):
    return [str(c)[:MAX_CONTEXT] for c in row[:90]]

def inspect(raw,scope):
    """Source-first locator. Does not require asset_heading or a period parser.
    Keep preceding metadata and actual raw table XML in the diagnostic artifact.
    All financial values remain diagnostic, even if strict parse succeeds.
    """
    cleaned,source,repairs=clean(raw)
    scan=_NoteFragments(source)
    scan.feed(source);scan.close()
    headings=[];tables=[];events=[];recent=[];heading="";section="";strict_status="OK"
    try:
        root,_=parse_xml(cleaned)
        strict_root=local(root.tag)
    except NoteError as e:
        strict_status=str(e);strict_root=None
    for i,(tag,body,fragment) in enumerate(scan.events):
        if tag=="text":
            s=body.strip()
            sec=section_scope(s)
            if sec: section=sec
            if len(s)<220 and re.match(r"^\s*(?:\d{1,3}[.．)]|\(?[①②③④⑤⑥⑦⑧⑨⑩]\)?)\s*\S",s):
                heading=s
            if len(s)<MAX_CONTEXT and any(k in s for k in NOTE_WORDS):
                ah=asset_heading(s,section)
                headings.append({"event":i,"section":section,"text":s,"recognized_asset":ah,
                                 "cash_heading":bool(HEAD.fullmatch(s)),"fragment":fragment})
            if len(s)<500:
                recent=(recent+[{"event":i,"type":"text","text":s,"xml":fragment}])[-8:]
            continue
        if tag!="table":continue
        try:
            root,_=parse_xml(fragment.encode("utf-8"))
        except NoteError as e:
            if any(k in fragment for k in DEP_WORDS):
                tables.append({"event":i,"heading":heading,"section":section,
                               "strict_error":str(e),"context":list(recent),
                               "xml":fragment,"fragment_sha256":sha(fragment.encode())})
            continue
        # Inspect leaf tables even if their enclosing wrapper obscures the title.
        leaf=[n for n in root.iter() if local(n.tag).upper()=="TABLE" and
              not any(c is not n and local(c.tag).upper()=="TABLE" for c in n.iter())]
        for li,n in enumerate(leaf):
            rows=list(cells(n))
            if not rows:continue
            rowtext=[" ".join(row) for row in rows]
            relevant=[j for j,s in enumerate(rowtext) if any(k in s for k in DEP_WORDS)]
            if relevant:
                tables.append({"event":i,"leaf":li,"heading":heading,"section":section,
                     "context":list(recent),"rows":spans(n),"xml":fragment,
                     "fragment_sha256":sha(fragment.encode("utf-8")),
                     "matched_row_indices":relevant})
            elif len(rows)<=5 and all(len(row)<=8 for row in rows):
                # Preserve short potential period/unit/heading tables verbatim.
                # No inference of period from order.
                recent=(recent+[{"event":i,"leaf":li,"type":"table","rows":rows,"xml":fragment}])[-8:]
    # Record exactly the sequence consumed by the production parser too.
    # Full strict root is not required for raw source capture.
    if strict_status=="OK":
        for i,(tag,v) in enumerate(blocks(parse_xml(cleaned)[0])):
            if tag=="text" and len(v)<=220 and any(k in v for k in NOTE_WORDS+("당기","전기","당분기","전분기","단위")):
                events.append({"block":i,"type":"text","text":v})
    return {"scope":scope,"strict_status":strict_status,"strict_root":strict_root,
            "literal_ampersands":repairs,"event_count":len(scan.events),
            "headings":headings,"tables":tables,"parser_text_events":events}

def log_summary(record,layout):
    # Compact, factual samples only. Full original fragments/rows are artifacts.
    expected="연결" if record["scope"]=="CFS" else "별도"
    headings=[{"text":h["text"],"section":h["section"],"recognized":h["recognized_asset"]}
              for h in layout["headings"] if any(k in h["text"] for k in ASSET_WORDS) and
              (h["section"]==expected or expected in h["text"])]
    selected=[]
    for t in layout["tables"]:
        if not t.get("rows") or not any(k in t["heading"] for k in ASSET_WORDS):continue
        if t["section"] and t["section"]!=expected:continue
        rr=t["rows"]
        labels=[short_row([c["text"] for c in row]) for row in rr]
        # Prioritize actual depreciation movement over balance-only headers.
        hit=[j for j in t["matched_row_indices"] if j>=1 and
             any("감가상각비" in c or c=="감가상각" for c in labels[j])]
        if not hit:continue
        ctx=[]
        for c in t["context"][-5:]:
            ctx.append(c["text"] if c["type"]=="text" else [short_row(row) for row in c["rows"]])
        selected.append({"heading":t["heading"],"event":t["event"],"leaf":t["leaf"],
                         "context":ctx,"header":labels[:3],"dep":[labels[j] for j in hit[:2]]})
    print("XML_CAPTURE_LAYOUT "+json.dumps({"id":record["id"],"report":record["report"],
          "receipt":record["receipt"],"strict":layout["strict_status"],"asset_headings":headings[:16],
          "relevant_tables":len(layout["tables"]),"samples":selected[:5]},ensure_ascii=False),flush=True)

def capture(cid,year,report,dart,corp,index,out):
    rec={"id":cid,"year":year,"report":report,"status":"HOLD"}
    try:
        card=json.loads(Path("data/cards",cid+".json").read_text(encoding="utf-8"))["_fin"]
        scope={"연결":"CFS","별도":"OFS"}[card["fs_word"]]
        code=corp[str(index[cid]["code"]).zfill(6)]
        rows=dart.get("fnlttSinglAcntAll.json",corp_code=code,bsns_year=year,reprt_code=report,fs_div=scope).get("list",[])
        receipt=receipt_from_rows(rows)
        pinned=(Q3 if report=="11014" else ANNUAL).get(cid)
        if not receipt or (pinned and receipt!=pinned):
            raise NoteError("RECEIPT_CHANGED_OR_UNVERIFIED")
        from tools.dart_document_notes import all_anchors
        anchors={"current":all_anchors(rows,"thstrm_amount")}
        if report=="11014":anchors["prior"]=all_anchors(rows,"frmtrm_amount")
        blob=dart.raw("document.xml",rcept_no=receipt)
        raw,member=read_primary(blob,receipt)
        stem=f"{cid}-{year}-{report}"
        archive=out/(stem+".zip")
        archive.write_bytes(blob)
        rec.update(scope=scope,receipt=receipt,member=member,anchors=anchors,archive=archive.name,
                   archive_sha256=sha(blob),primary_sha256=sha(raw),archive_bytes=len(blob),primary_bytes=len(raw),
                   status="CAPTURED")
        # Baseline extraction uses identical bytes, not another DART request.
        baseline=extract_document(blob,scope=scope,anchors=anchors,receipt=receipt)
        rec["baseline"]={"status":baseline["status"],"reason":baseline.get("reason"),
                         "values":{p:v["value"] for p,v in baseline.get("periods",{}).items()}}
        layout=inspect(raw,scope)
        layoutpath=out/(stem+"-layout.json")
        layoutpath.write_text(json.dumps(layout,ensure_ascii=False,indent=2),encoding="utf-8")
        rec.update(layout=layoutpath.name,layout_sha256=sha(layoutpath.read_bytes()),
                   strict_status=layout["strict_status"],related_tables=len(layout["tables"]),
                   status="DIAGNOSED")
        log_summary(rec,layout)
    except Exception as e:
        rec["error"]=str(e) if isinstance(e,NoteError) else type(e).__name__
    print("XML_CAPTURE_ROW "+json.dumps(rec,ensure_ascii=False),flush=True)
    return rec

def replay(out,manifest):
    """Reproducible offline comparison. Exact archive and primary hashes first."""
    results=[]
    for rec in manifest["rows"]:
        if rec["status"]!="DIAGNOSED":continue
        name=rec["archive"]
        if Path(name).name!=name:raise ValueError("unsafe archive path")
        blob=(out/name).read_bytes()
        if sha(blob)!=rec["archive_sha256"]:raise ValueError("archive hash mismatch")
        raw,member=read_primary(blob,rec["receipt"])
        if sha(raw)!=rec["primary_sha256"] or member!=rec["member"]:raise ValueError("primary hash mismatch")
        result=extract_document(blob,scope=rec["scope"],anchors=rec["anchors"],receipt=rec["receipt"])
        new={"status":result["status"],"reason":result.get("reason"),
             "values":{p:v["value"] for p,v in result.get("periods",{}).items()}}
        row={"id":rec["id"],"report":rec["report"],"baseline":rec["baseline"],"replay":new,
             "unchanged":rec["baseline"]==new}
        results.append(row)
        print("XML_REPLAY_ROW "+json.dumps(row,ensure_ascii=False),flush=True)
    return results

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",default="dna-xml-capture")
    p.add_argument("--replay",action="store_true")
    a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    mf=out/"manifest.json"
    if a.replay:
        manifest=json.loads(mf.read_text(encoding="utf-8"))
        replay(out,manifest);return
    key=os.environ.get("DART_API_KEY","").strip()
    if not key:raise SystemExit("NO_DART_KEY")
    d=bc.Dart(key,pause=.5);corp=d.corp_codes()
    index=json.loads(Path("data/cards/index.json").read_text(encoding="utf-8"))["cards"]
    tasks=[(cid,y,r) for cid in TARGETS for y,r in PERIODS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(lambda t:capture(*t,d,corp,index,out),tasks))
    summary={"attempted":len(tasks),"captured":sum("archive_sha256" in r for r in rows),
             "diagnosed":sum(r["status"]=="DIAGNOSED" for r in rows),
             "errors":sum("error" in r for r in rows)}
    manifest={"schema":1,"commit":os.environ.get("GITHUB_SHA","local"),
              "run_id":os.environ.get("GITHUB_RUN_ID","local"),"summary":summary,"rows":rows}
    mf.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print("XML_CAPTURE_SUMMARY "+json.dumps(summary),flush=True)
    comparison=replay(out,manifest)
    (out/"replay.json").write_text(json.dumps(comparison,ensure_ascii=False,indent=2),encoding="utf-8")
    if summary["diagnosed"]!=len(tasks) or len(comparison)!=len(tasks) or not all(r["unchanged"] for r in comparison):
        raise SystemExit("CAPTURE_OR_REPLAY_INCOMPLETE")

if __name__=="__main__":main()
