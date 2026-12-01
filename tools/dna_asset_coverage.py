"""Research P0 asset-class proof engine.
Recognizes two explicitly labeled matrix orientations; never searches arbitrary
subsets to match a cash-flow amount. Evidence contains the source cells and is
replayed by the ledger. Unsupported multi-tier or merged data cells HOLD.
"""
import re
import unicodedata
from tools.dna_materiality import within
from tools.dna_asset_grid import normalize as normalize_grid

KINDS={"ppe","rou","ip"}
TOTAL={"합계","계","총계","자산합계","유형자산합계","사용권자산합계","투자부동산합계","자산의분류합계","유형자산의분류합계"}
PPE={"토지","건물","구축물","기계장치","기계설비","차량운반구","공구와기구","공구기구","공기구비품","공구기구비품","비품","렌탈","시설장치","금형","선박","건설중인자산","기타유형자산","기타의유형자산","기타유형자산(사용권자산제외)","유형자산(사용권자산제외)"}
OPEN={"기초","기초장부금액","기초순장부금액","기초장부가액","기초잔액","기초감가상각누계액"}
CLOSE={"기말","기말장부금액","기말순장부금액","기말장부가액","기말잔액","기말감가상각누계액"}
DEP={"감가상각","감가상각비","상각비","유형자산감가상각비","사용권자산감가상각비","투자부동산감가상각비"}
MOVE={"취득","증가","감소","처분","매각","대체","기타변동","기타","환율변동","환율변동효과","외화환산","외화환산차이","환산차이","사업결합","손상차손","손상차손환입","계약해지","감소(계약해지)","재분류","정부보조금","자본적지출","연결범위변동","연결범위의변동","계약변경","본계정대체","폐기","취득및자본적지출","처분및폐기","기타증감","기타증가","기타감소","환율변동에따른효과","감가상각누계액의처분","감가상각누계액의대체"}
# Exact additional labels observed in the 46573411384 live logs.
OPEN.update({"기초금액","기초유형자산","기초사용권자산","기초투자부동산"})
CLOSE.update({"기말금액","기말유형자산","기말사용권자산","기말투자부동산"})
DEP.update({"감가상각비,유형자산","감가상각비,사용권자산","감가상각비,투자부동산","감가상각비,유형자산(사용권자산포함)"})
MOVE.update({"사업결합을통한취득이외의증가,유형자산","유형자산의처분및폐기","사업결합을통한취득이외의증가,사용권자산","사용권자산의처분및폐기","환율변동효과,유형자산","기타변동,유형자산","대체,유형자산"})
PPE.update({"기타유형자산등","사무용비품","집기"})
UNIT={"원":1,"천원":1000,"백만원":1000000}

def norm(s):
    s=re.sub(r"\s+","",unicodedata.normalize("NFKC",s or ""))
    return re.sub(r"\(\*(?:\d+)?\)$","",s)

def amount(s,scale):
    s=norm(s)
    if s in {"-","–"}: return 0
    neg=s.startswith("(") and s.endswith(")")
    if neg: s=s[1:-1]
    if not re.fullmatch(r"-?(?:\d{1,20}|\d{1,3}(?:,\d{3})+)",s): return None
    v=int(s.replace(",",""))
    return (-v if neg else v)*scale

def asset_class(label,kind):
    x=norm(label)
    if x in TOTAL: return "total"
    if x in {"사용권자산","리스사용권자산","사용권자산합계제외"}: 
        return "rou" if x!="사용권자산합계제외" else None
    if x=="투자부동산": return "ip"
    if x in PPE:
        # Buildings/vehicles within a dedicated ROU/IP section are ROU/IP,
        # not owned PPE. A dedicated section is not enough to infer other classes.
        return kind if kind in {"rou","ip"} else "ppe"
    if kind=="rou" and x in {"토지와건물","토지및건물","기타사용권자산"}: return "rou"
    if kind=="ip" and x in {"토지와건물","토지및건물","기타투자부동산"}: return "ip"
    return None

def period_unit(s,period,scale,interim):
    # Strip known enumeration prefixes before NFKC.
    s=re.sub(r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|\([1-9]\))\s*","",s or "")
    p=norm(s)
    u=re.search(r"\(?단위[:：](원|천원|백만원)\)?",p)
    if u:
        scale=UNIT[u[1]]
        p=p[:u.start()]+p[u.end():]
    p=re.sub(r"^(?:\([1-9]\)|[①②③④⑤])","",p)
    curr={"당분기","당반기","당분기누적","당반기누적"} if interim else {"당기"}
    prior={"전분기","전반기","전분기누적","전반기누적"} if interim else {"전기"}
    if p in curr: period="current"
    elif p in prior: period="prior"
    elif p in {"당기","전기","당분기","전분기","당반기","전반기","당기말","전기말","당분기말","전분기말","당반기말","전반기말"}: period=None
    return period,scale

# Verbatim metadata-only titles observed in the archived filings.
# Do not accept general prose or classify any caption as a financial movement.
CAPTION_MODES={
    "유형자산에대한세부정보공시":None,
    "사용권자산에대한양적정보공시":None,
    "투자부동산에대한세부정보공시":None,
    "투자부동산의변동내역에대한공시":"net",
    "유형자산의변동내용에대한공시":"net",
    "유형자산(사용권자산포함)의변동내용에대한공시":"net",
    "리스계약관련인식된손익에대한공시":None,
    "사용권자산관련손익으로인식된금액의공시":None,
    "감가상각비의기능별배분":None,
}
PERIOD_LABELS={"당기","전기","당분기","전분기","당반기","전반기","당기말","전기말","당분기말","전분기말","당반기말","전반기말","당분기누적","전분기누적","당반기누적","전반기누적"}

def metadata_row(row,period,scale,interim,mode):
    """Consume only explicit metadata-only rows, never data columns."""
    tokens=[x for x in row if norm(x)]
    if not tokens:return None
    periods=[];units=[];modes=[];captions=[]
    for s in tokens:
        p=norm(re.sub(r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|\([1-9]\))\s*","",s))
        u=re.search(r"\(?단위[:：](원|천원|백만원)\)?",p)
        if u:
            units.append(UNIT[u[1]])
            p=p[:u.start()]+p[u.end():]
        if p in PERIOD_LABELS:
            periods.append(p)
        elif p in CAPTION_MODES:
            captions.append(p)
            if CAPTION_MODES[p]:modes.append(CAPTION_MODES[p])
        elif p:
            bm=basis(p)
            if not bm or len(p)>100:return None
            modes.append(bm)
    if not periods and not units and not modes and not captions:return None
    if len(set(periods))>1 or len(set(units))>1 or len(set(modes))>1:
        return None
    # A new caption without a period must not inherit a different table's
    # previous period. Unit may be inherited only within the same note.
    if captions and not periods:
        period=None
        mode=None
    if periods:
        period,_=period_unit(periods[0],None,scale,interim)
    if units:scale=units[0]
    if modes:mode=modes[0]
    return period,scale,mode


def basis(text):
    p=norm(text)
    if len(p)>220: return None
    if "감가상각누계액" in p:
        if any(x in p for x in ("손상차손","상각누계액및","상각누계액,","취득원가")): return "ambiguous"
        return "accum"
    if any(x in p for x in ("순장부금액","순장부가액","장부금액의변동","장부가액의변동","유형자산의변동","사용권자산의변동","투자부동산의변동")):
        return "net"
    return None

def movement(label):
    x=norm(label)
    if x in OPEN: return "open"
    if x in CLOSE: return "close"
    if x in DEP: return "dep"
    if x in MOVE: return "move"
    return None

def reconcile(vector,labels,mode):
    if labels.count("open")!=1 or labels.count("close")!=1 or labels.count("dep")!=1:
        return None
    if labels[0]!="open" or labels[-1]!="close" or any(v is None for v in vector):
        return None
    op,cl=vector[0],vector[-1]
    d=vector[labels.index("dep")]
    if not within(op+sum(vector[1:-1]),cl): return None
    if mode=="net":
        if op<0 or cl<0 or d>0: return None
    elif mode=="accum":
        if op>=0 and cl>=0 and d>=0: pass
        elif op<=0 and cl<=0 and d<=0: pass
        else: return None
    else: return None
    return abs(d)

def parse_matrix(rows,kind,period,scale,mode):
    """Raw rectangular leaf table; explicit class/amount header and total required."""
    if kind not in KINDS or period not in {"current","prior"} or scale not in UNIT.values():
        return None
    if not isinstance(rows,list) or not 3<=len(rows)<=200: return None
    if any(not isinstance(row,list) or len(row)>80 or any(not isinstance(c,str) for c in row) for row in rows): return None
    rows=[row for row in rows if any(norm(c) for c in row)]
    if not rows: return None
    h=rows[0]
    if len(h)<3 or any(len(row)!=len(h) for row in rows): return None
    head_classes=[asset_class(x,kind) for x in h[1:]]
    head_moves=[movement(x) for x in h[1:]]
    # Exact semantic labels, never infer orientation from numbers.
    if norm(h[0]) not in {"","구분","과목","항목","자산","자산의분류","유형자산의분류","감가상각누계액"}:
        return None
    if norm(h[0])=="감가상각누계액":
        if mode=="net": return None
        mode="accum"
    if mode=="ambiguous": return None
    if mode is None:
        # '기초/기말 장부금액' explicitly indicates net carrying value.
        names=[norm(x) for x in h[1:]]+[norm(row[0]) for row in rows[1:]]
        if any(x in {"기초장부금액","기초순장부금액","기초장부가액"} for x in names) and any(x in {"기말장부금액","기말순장부금액","기말장부가액"} for x in names):
            mode="net"
        elif "기초감가상각누계액" in names and "기말감가상각누계액" in names:
            mode="accum"
        else: return None
    if all(x is not None for x in head_classes) and head_classes[-1]=="total" and "total" not in head_classes[:-1]:
        orientation="classes_columns"
        classes=head_classes
        labels=[movement(row[0]) for row in rows[1:]]
        matrix=[[amount(c,scale) for c in row[1:]] for row in rows[1:]]
    elif all(x is not None for x in head_moves):
        orientation="classes_rows"
        classes=[asset_class(row[0],kind) for row in rows[1:]]
        if not classes or any(x is None for x in classes) or classes[-1]!="total" or "total" in classes[:-1]: return None
        labels=head_moves
        matrix=[[amount(row[j],scale) for row in rows[1:]] for j in range(1,len(h))]
    else: return None
    if len(classes)<2 or any(x is None for x in labels): return None
    if len(set(norm(x) for x in (h[1:] if orientation=="classes_columns" else [row[0] for row in rows[1:]])))!=len(classes): return None
    for row in matrix:
        if any(v is None for v in row) or not within(sum(row[:-1]),row[-1]): return None
    vals=[reconcile([row[j] for row in matrix],labels,mode) for j in range(len(classes))]
    if any(v is None for v in vals): return None
    # Disallow opposite-sign depreciation movements hidden by absolute values.
    dep_row=matrix[labels.index("dep")]
    if not (all(v>=0 for v in dep_row) or all(v<=0 for v in dep_row)): return None
    by={}
    for c,v in zip(classes[:-1],vals[:-1]): by[c]=by.get(c,0)+v
    if not within(sum(by.values()),vals[-1]): return None
    if kind in {"rou","ip"} and set(by)!={kind}: return None
    if kind=="ppe" and "ppe" not in by: return None
    return {"orientation":orientation,"basis":mode,"by_class":by,"total":vals[-1]}

def evidence(root,scope,fname,interim,diagnostics=None):
    from tools.dart_document_notes import blocks,cells,asset_heading,section_scope,major_heading,local
    expected="연결" if scope=="CFS" else "별도"
    active=None; inherited=None; period=None; scale=None; mode=None; title=""
    out=[]; seen=set()
    for i,(tag,v) in enumerate(blocks(root)):
        if tag=="text":
            s=section_scope(v); h=asset_heading(v,inherited)
            if s:
                inherited=s; active=None; continue
            if h:
                active=h[1] if h[0]==expected else None
                period=scale=mode=None; title=v
                if active: seen.add(active)
                continue
            if major_heading(v): active=None
            if active:
                period,scale=period_unit(v,period,scale,interim)
                mode=basis(v) or mode
            continue
        if not active: continue
        raw=list(cells(v))
        metadata_context=[]
        rows=[]; spec=[]; data_started=False; bad=False; local_mode=mode
        lp,ls=period,scale
        trs=[tr for tr in v.iter() if local(tr.tag).upper()=="TR"]
        for row,tr in zip(raw,trs):
            if not any(norm(c) for c in row): continue
            caption=metadata_row(row,lp,ls,interim,local_mode) if not data_started else None
            if caption is not None:
                lp,ls,local_mode=caption
                metadata_context.append(row)
                continue
            data_started=True
            try:
                spans=[[x,int(c.get("ROWSPAN",c.get("rowspan","1"))),int(c.get("COLSPAN",c.get("colspan","1")))]
                       for x,c in zip(row,[c for c in tr if local(c.tag).upper() in {"TD","TH","TE","TU"}])]
            except ValueError:
                spans=[]; bad=True
            if len(spans)!=len(row):bad=True
            spec.append(spans)
            rows.append(row)
        # Only a metadata-only table may update inherited labels.
        if not rows:
            period,scale,mode=lp,ls,local_mode
            continue
        has_spans=any(c[1:]!=[1,1] for row in spec for c in row)
        parsed=None if bad or has_spans else parse_matrix(rows,active,lp,ls,local_mode)
        normalized=None
        if not parsed and not bad:
            normalized=normalize_grid(spec,active,lp,ls,local_mode)
            if normalized:
                parsed={k:normalized[k] for k in ("orientation","basis","by_class","total")}
        if parsed:
            rec={"kind":active,"scope":scope,"period":lp,"scale":ls,"mode":local_mode,"title":title,
                 "file":fname,"block":i,"rows":rows,**parsed}
            if normalized:
                rec.update(rows=normalized["rows"],mode=normalized["mode"],
                           source_mode=local_mode,source_cells=spec)
            out.append(rec)
        elif diagnostics is not None and len(diagnostics)<60 and any("감가상각" in norm(c) for row in rows for c in row):
            diagnostics.append({"kind":active,"title":title,"block":i,"period":lp,"scale":ls,
                 "basis":local_mode,"metadata_rows":metadata_context,"reason":"INVALID_SPAN" if bad else "MISSING_PERIOD_OR_UNIT" if lp is None or ls is None else "UNSUPPORTED_OR_UNRECONCILED_MATRIX",
                 "header":[[c[:100] for c in row[:25]] for row in rows[:4]],"row_count":len(rows),
                 "span_count":sum(c[1:]!=[1,1] for row in spec for c in row),
                 "depreciation_rows":[[c[:100] for c in row[:25]] for row in rows if any("감가상각" in norm(c) for c in row)][:4]})
    return out,seen

def valid_matrix(e):
    if not isinstance(e,dict) or e.get("scope") not in {"CFS","OFS"} or not e.get("title") or not e.get("file") or type(e.get("block")) is not int: return False
    if "source_cells" in e:
        n=normalize_grid(e["source_cells"],e.get("kind"),e.get("period"),e.get("scale"),e.get("source_mode"))
        return n is not None and all(e.get(k)==v for k,v in n.items())
    p=parse_matrix(e.get("rows"),e.get("kind"),e.get("period"),e.get("scale"),e.get("mode"))
    return p is not None and all(e.get(k)==v for k,v in p.items())

def build_coverage(entries,receipt,scope,period,dep,ip_cash,seen):
    """Deterministic class coverage, not a numerical subset search.
    Prefer an explicitly embedded class over standalone copies; all copies
    must agree. No missing ROU/IP zero inferred. IP cash row is separate if present.
    """
    es=[e for e in entries if e.get("period")==period]
    if not es: return None
    if any(not valid_matrix(e) or e.get("scope")!=scope for e in es): return None
    if len({(e["file"],e["block"]) for e in es})!=len(es): return None
    vals={}; providers={}
    # Every independent class amount must agree; reject contradictory proofs.
    for e in es:
        for k,v in e["by_class"].items():
            if k in vals and not (within(v,vals[k]) and within(vals[k],v)): return None
            vals.setdefault(k,v)
            providers.setdefault(k,[]).append({"file":e["file"],"block":e["block"],"title":e["title"]})
    if not {"ppe","rou"}<=set(vals): return None
    if ip_cash is not None and ("ip" in vals and not within(vals["ip"],ip_cash)): return None
    if ip_cash is None and "ip" in seen and "ip" not in vals: return None
    includes=["ppe","rou"]+(["ip"] if ip_cash is None and "ip" in vals else [])
    if not within(sum(vals[k] for k in includes),dep): return None
    # A separate cash IP row is preserved; never re-add it to the aggregate.
    return {"method":"asset_class_coverage_v1","receipt":receipt,"scope":scope,"period":period,
            "dep_won":dep,"ip_cash_won":ip_cash,"includes":includes,"by_class":vals,
            "providers":providers,"seen":sorted(seen),"entries":es}

def valid_coverage(proof,receipt,scope,period,dep,ip_cash):
    if not isinstance(proof,dict) or proof.get("method")!="asset_class_coverage_v1": return False
    if (proof.get("receipt"),proof.get("scope"),proof.get("period"),proof.get("dep_won"),proof.get("ip_cash_won"))!=(receipt,scope,period,dep,ip_cash): return False
    entries=proof.get("entries")
    seen=proof.get("seen")
    if not isinstance(entries,list) or not entries or len(entries)>20 or any(not isinstance(e,dict) for e in entries) or not isinstance(seen,list) or not set(seen)<=KINDS: return False
    if len({e.get("file") for e in entries})!=1 or any(e.get("period")!=period for e in entries): return False
    return build_coverage(entries,receipt,scope,period,dep,ip_cash,set(seen))==proof


def legacy_compatible(proof,entries,period,dep,ip_cash):
    """Existing exact receipt proofs can survive incomplete parsing, never
    contradictory parsed class amounts. Legacy does not establish embedded IP."""
    if proof is None:return False
    vals={}
    for e in entries:
        if e.get("period")!=period:continue
        for k,v in e["by_class"].items():
            if k in vals and not (within(v,vals[k]) and within(vals[k],v)):return False
            vals[k]=v
    if "ip" in vals:
        if ip_cash is None and vals["ip"]>0:return False
        if ip_cash is not None and not within(vals["ip"],ip_cash):return False
    if proof.get("method")=="asset_rollforward_sum":
        for k in ("ppe","rou"):
            if k in vals and not within(vals[k],proof[k]["value"]):return False
    elif any(vals[k]>dep for k in ("ppe","rou") if k in vals):return False
    return True
