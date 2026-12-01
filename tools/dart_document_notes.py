"""DART document.xml cash reconciliation note fallback, deliberately narrow.
Accept only explicitly scoped numbered cash-flow notes, labeled periods/units,
complete D&A components and cash-generated-from-operations cross-check.
"""
import re
import io
import zipfile
import unicodedata
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from tools.dna_rou_evidence import reviewed_proof
from tools.dna_accounting_proofs import valid_asset_proof, valid_split_proof, valid_rounding_proof
from tools.dna_materiality import POLICY, within, comparison
from tools.dna_asset_coverage import evidence as class_evidence, build_coverage, legacy_compatible
from tools.dart_xbrl_notes import parse_xml, local, NoteError, receipt_from_rows, MAX_ZIP, MAX_XML, MAX_TOTAL, MAX_FILES

NAMES = {
    "감가상각비": "dep", "유형자산감가상각비": "dep", "유형자산의감가상각비": "dep",
    "사용권자산감가상각비": "rou", "사용권자산상각비": "rou",
    "무형자산상각비": "amort", "무형자산의상각비": "amort",
    "투자부동산감가상각비": "ip", "투자부동산상각비": "ip",
    "감가상각비(사용권자산포함)": "dep_incl_rou", "유형자산감가상각비(사용권자산포함)": "dep_incl_rou",
    "감가상각비및무형자산상각비": "total", "감가상각비와상각비": "total",
}
CASH = {"영업활동에서창출된현금", "영업에서창출된현금", "영업활동으로창출된현금",
        "영업활동에서창출된현금흐름", "영업에서창출된현금흐름",
        "영업으로부터창출된현금", "영업으로부터창출된현금흐름",
        "영업활동으로인한현금흐름창출액"}
CASH_IDS = {"ifrs-full_CashFlowsFromUsedInOperations", "dart_NetCashflowsFromUsedInOperations"}
ADJ_IDS = {"ifrs-full_AdjustmentsForReconcileProfitLoss", "dart_AdjustmentsForReconcileProfitLoss"}
ADJ_API_NAMES = {"기타현금의유출없는수익비용등", "기타현금의유출없는수익비용", "비현금항목의조정",
                 "당기순이익조정을위한가감", "당기순손익조정을위한가감", "분기순손익조정을위한가감"}
ADJ = {"비현금항목의조정", "비현금항목의조정소계", "비현금항목의조정합계",
       "손익조정사항", "손익조정사항합계", "조정사항", "조정사항합계", "조정",
       "수익비용의조정", "수익비용의조정합계",
       "당기순이익조정을위한가감", "당기순이익조정을위한가감합계",
       "당기순손익조정을위한가감", "당기순손익조정을위한가감합계",
       "분기순손익조정을위한가감", "분기순손익조정을위한가감합계",
       "반기순손익조정을위한가감", "반기순손익조정을위한가감합계",
       "당기순이익조정을위한가감", "당기순이익조정을위한가감합계"}
for _name, _kind in tuple(NAMES.items()):
    if _kind != "total":
        NAMES[_name+"에대한조정"] = _kind
        NAMES[_name+"조정"] = _kind
NAMES["감가상각비및상각비"] = "total"
NAMES["감가상각비와무형자산상각비"] = "total"
NAMES["감가상각비및무형자산상각비에대한조정"] = "total"
COMPONENT_SETS = ({"dep","rou","amort"},{"dep","rou","amort","ip"},
                  {"dep_incl_rou","amort"},{"dep_incl_rou","amort","ip"}, {"dep_incl_rou_ip","amort"})
CURRENT = {"당기", "당분기", "당반기", "당기누적", "당분기누적", "당반기누적"}
PRIOR = {"전기", "전분기", "전반기", "전기누적", "전분기누적", "전반기누적"}
UNIT = {"원": 1, "천원": 1000, "백만원": 1000000}
HEAD = re.compile(r"^\d{1,3}[.．]\s*(?:(연결|별도)\s*)?현금흐름표\s*(?:[-–]\s*(연결|별도)\s*)?(?:\((연결|별도)\))?$")


ASSET_HEAD = re.compile(r"^\d{1,3}[.．]\s*(?:(연결|별도)\s*)?(유형자산|리스|사용권자산|투자부동산)\s*(?:[-–]\s*(연결|별도)\s*)?(?:\((연결|별도)\))?$")
# Source: archived LX Semicon FY2025 filing 20260318001308.
# Only the ROU subsection is accepted; the lease liability subsection is a boundary.
ROU_SUBHEAD = re.compile(r"^\d{1,3}[-–]\d{1,2}[.．]\s*리스\s*[-–]\s*사용권자산\s*및\s*관련\s*손익\s*(?:\((연결|별도)\))?$")
NUMBERED_SUBHEAD = re.compile(r"^\d{1,3}[-–]\d{1,2}[.．]\s*\S")


def asset_heading(text, inherited):
    sub=ROU_SUBHEAD.fullmatch(text)
    if sub:
        scope=sub.group(1) or inherited
        return (scope if not inherited or not sub.group(1) or scope==inherited else None), "rou"
    h=ASSET_HEAD.fullmatch(text)
    if not h:
        return None
    tags={h.group(i) for i in (1,3,4) if h.group(i)}
    scope=next(iter(tags)) if len(tags)==1 else inherited if not tags else None
    if inherited and tags and scope!=inherited:
        scope=None
    return scope, {"유형자산":"ppe","투자부동산":"ip","리스":"rou","사용권자산":"rou"}[h.group(2)]


def section_scope(text):
    """Only explicit note-section headings; never infer scope by note order."""
    s = re.sub(r"^\d{1,2}[.．]\s*", "", text.strip())
    s = re.sub(r"\s+", "", s)
    if s in {"연결재무제표주석", "연결재무제표에대한주석", "연결재무제표의주석"}:
        return "연결"
    if s in {"재무제표주석", "재무제표에대한주석", "재무제표의주석",
             "별도재무제표주석", "별도재무제표에대한주석"}:
        return "별도"
    return None


def note_scope(head, inherited):
    tags = {x for x in head.groups() if x}
    if len(tags) > 1:
        return None
    if tags:
        return next(iter(tags))
    return inherited


# Repair only a literal ampersand not already forming an entity reference.
# Unknown named entities and malformed numeric references remain parse errors.
# Comments and CDATA are left unchanged; no DTD or external entity processing.
_AMP = re.compile(rb"<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|&(?![A-Za-z_:][A-Za-z0-9_.:-]*;|#)")

def escape_literal_ampersands(raw):
    n = 0
    def sub(match):
        nonlocal n
        if match.group() == b"&":
            n += 1
            return b"&amp;"
        return match.group()
    return _AMP.sub(sub, raw), n


class _NoteFragments(HTMLParser):
    """Locate exact source spans only; never accept numbers from HTML recovery.
    Each selected span is subsequently parsed by the strict XML parser.
    """
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.offsets = [0]
        for match in re.finditer("\n", source):
            self.offsets.append(match.end())
        self.events = []
        self.table = None
        self.depth = 0
        self.block = None

    def pos(self):
        line, col = self.getpos()
        return self.offsets[line-1] + col

    def endpos(self):
        end = self.source.find(">", self.pos())
        if end < 0:
            raise NoteError("UNCLOSED_FRAGMENT")
        return end+1

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self.table is None:
                self.table, self.depth = self.pos(), 1
            else:
                self.depth += 1
        elif self.table is None and tag in {"p", "title", "subtitle", "caption", "span"}:
            if self.block is None:
                self.block = [tag, self.pos(), [], 1]
            elif self.block[0] == tag:
                self.block[3] += 1

    def handle_data(self, data):
        if self.table is None and self.block is not None:
            self.block[2].append(data)

    def handle_endtag(self, tag):
        if tag == "table" and self.table is not None:
            self.depth -= 1
            if self.depth == 0:
                self.events.append(("table", "", self.source[self.table:self.endpos()]))
                self.table = None
        elif self.table is None and self.block is not None and tag == self.block[0]:
            self.block[3] -= 1
            if self.block[3] == 0:
                _, start, text, _ = self.block
                self.events.append(("text", " ".join("".join(text).split()),
                                    self.source[start:self.endpos()]))
                self.block = None


def major_heading(text):
    return bool(re.match(r"^\d{1,3}[.．](?!\d)\s*\S", text) or NUMBERED_SUBHEAD.match(text))


def adjustment_subsection(text):
    # Generic "합계" is meaningful only inside an explicitly named adjustment
    # subsection of a scoped cash-flow note; another subsection resets it.
    p = re.sub(r"^\d{1,3}[.．]\d{1,2}\s*", "", text.strip())
    q = compact(p)
    return any(q.startswith(k) for k in (
        "비현금항목의조정", "당기순이익조정을위한가감",
        "당기순손익조정을위한가감", "분기순손익조정을위한가감")) or (
        len(q)<240 and "영업활동으로인한현금흐름중손익조정내역" in q)


def extract_note_fragments(raw, scope):
    """When unrelated document XML is malformed, isolate a scoped note.
    A tolerant locator provides boundaries only. All selected elements must
    independently pass strict XML parsing; malformed target tables HOLD.
    """
    source = raw.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", source, re.I) or "\x00" in source:
        raise NoteError("UNSAFE_XML")
    if not re.search(r"<DOCUMENT(?:\s|>)", source) or not re.search(r"</DOCUMENT>\s*$", source):
        raise NoteError("DOCUMENT_BOUNDARY_UNVERIFIED")
    if set(re.findall(r"&([A-Za-z_:][A-Za-z0-9_.:-]*);", source)) - {"amp","lt","gt","quot","apos"}:
        raise NoteError("UNKNOWN_NAMED_ENTITY")
    scanner = _NoteFragments(source)
    scanner.feed(source)
    scanner.close()
    expected = "연결" if scope == "CFS" else "별도"
    root = ET.Element("DOCUMENT")
    active = False
    count = 0
    inherited, section_fragment = None, None
    for kind, text, fragment in scanner.events:
        if kind == "text":
            section = section_scope(text)
            if section:
                inherited, section_fragment, active = section, fragment, False
                continue
            head = HEAD.fullmatch(text)
            if head:
                active = note_scope(head, inherited) == expected
                if active:
                    count += 1
                    if not any(head.groups()) and section_fragment:
                        node, _ = parse_xml(section_fragment.encode("utf-8"))
                        root.append(node)
            elif major_heading(text):
                active = False
        if active:
            node, _ = parse_xml(fragment.encode("utf-8"))
            root.append(node)
    if count != 1:
        raise NoteError("SCOPED_NOTE_COUNT_" + str(count))
    # Reuse the same strict fragment boundaries for independent asset notes.
    # A malformed asset fragment invalidates only its own evidence, not cash notes.
    asset_nodes, active, inherited, section_fragment = [], False, None, None
    bad = False
    def flush():
        if asset_nodes and not bad:
            for n in asset_nodes:
                root.append(n)
    for kind,text,fragment in scanner.events:
        if kind=="text":
            section=section_scope(text)
            ah=asset_heading(text,inherited)
            if section or major_heading(text) or ah:
                flush()
                asset_nodes,active,bad=[],False,False
                if section:
                    inherited,section_fragment=section,fragment
                elif ah and ah[0]==expected:
                    active=True
                    if section_fragment:
                        try:
                            n,_=parse_xml(section_fragment.encode("utf-8"))
                            asset_nodes.append(n)
                        except NoteError:
                            bad=True
        if active:
            try:
                n,_=parse_xml(fragment.encode("utf-8"))
                asset_nodes.append(n)
            except NoteError:
                bad=True
    flush()
    return root


def unpack_document(blob, receipt, scope):
    """DART XML may contain a bare external DTD declaration. Strip only that
    exact declaration; never load it, and reject internal subsets/entities."""
    if not isinstance(blob, bytes) or len(blob) > MAX_ZIP or not zipfile.is_zipfile(io.BytesIO(blob)):
        raise NoteError("INVALID_DOCUMENT_ZIP")
    docs = []
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        infos = z.infolist()
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_TOTAL:
            raise NoteError("ZIP_EXPANSION_LIMIT")
        members = [i for i in infos if not i.is_dir() and i.filename.lower().endswith(".xml")]
        primary = [i for i in members if i.filename == receipt + ".xml"]
        if len(primary) == 1:
            members = primary
        elif len(members) != 1:
            raise NoteError("PRIMARY_DOCUMENT_UNVERIFIED")
        names = set()
        for info in members:
            if info.filename in names or info.flag_bits & 1 or info.file_size > MAX_XML:
                raise NoteError("DOCUMENT_MEMBER_INVALID")
            names.add(info.filename)
            with z.open(info) as f:
                raw = f.read(MAX_XML + 1)
            if len(raw) > MAX_XML:
                raise NoteError("XML_SIZE_LIMIT")
            # Permit only the standard DART document external DTD syntax.
            # No general external DOCTYPE or internal entity declaration.
            raw = re.sub(rb"""<!DOCTYPE\s+DOCUMENT\s+SYSTEM\s+(['"])dart[0-9]*\.dtd\1\s*>""",
                         b"", raw, count=1, flags=re.I)
            raw, repairs = escape_literal_ampersands(raw)
            mode = "strict_document"
            try:
                root, ns = parse_xml(raw)
            except NoteError as exc:
                if str(exc) != "INVALID_XML":
                    raise
                root = extract_note_fragments(raw, scope)
                mode = "strict_note_fragments"
            if local(root.tag).upper() != "DOCUMENT":
                raise NoteError("UNEXPECTED_DOCUMENT_ROOT")
            docs.append((info.filename, root, repairs, mode))
    if not docs:
        raise NoteError("EMPTY_DOCUMENT")
    return docs


def compact(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def txt(node):
    return " ".join("".join(node.itertext()).split())


def money(s, scale):
    s = compact(s)
    negative = s.startswith("(") and s.endswith(")")
    if negative:
        s = s[1:-1]
    if not re.fullmatch(r"-?(?:\d{1,20}|\d{1,3}(?:,\d{3})+)", s):
        return None
    n = int(s.replace(",", ""))
    return (-n if negative else n) * scale


def cells(table):
    for tr in table.iter():
        if local(tr.tag).upper() != "TR":
            continue
        yield [txt(c) for c in tr if local(c.tag).upper() in {"TD", "TH", "TE", "TU"}]


def blocks(root):
    """Emit each leaf table once, preserving surrounding text and note order.
    Layout-wrapper tables cannot be interpreted as financial data tables.
    """
    tag = local(root.tag).upper()
    nested = any(c is not root and local(c.tag).upper() == "TABLE" for c in root.iter()) if tag in {"TABLE","P","TITLE","SUBTITLE","CAPTION","SPAN"} else False
    if tag == "TABLE" and not nested:
        yield "table", root
    elif tag in {"P", "TITLE", "SUBTITLE", "CAPTION", "SPAN"} and not nested:
        yield "text", txt(root)
    else:
        if root.text and root.text.strip():
            yield "text", root.text.strip()
        for c in root:
            yield from blocks(c)
            if c.tail and c.tail.strip():
                yield "text", c.tail.strip()


def row_value(row, scale):
    vals = [money(x, scale) for x in row if compact(x)]
    return [v for v in vals if v is not None]


def normalized_label(name):
    s = compact(name)
    s = re.sub(r"^(?:[ⅠⅡⅢⅣⅤⅥIVX]+[.]|\d+[.]|\(\d+\))", "", s)
    s = re.sub(r"\((?:주석?|\*)?\d+(?:,\d+)*\)$", "", s)
    return re.sub(r"[ㆍ·ᆞ･・]", "", s)


def anchor_details(rows, field):
    """Typed source anchors; cash-generated is NOT net operating cash flow.
    Noncash adjustments are a separate subtotal, never a cash substitute.
    """
    groups = {"cash":[], "adjustments":[]}
    for r in rows:
        if r.get("sj_div") != "CF":
            continue
        name, aid = normalized_label(r.get("account_nm")), r.get("account_id")
        kind = ("cash" if aid in CASH_IDS else "adjustments" if aid in ADJ_IDS else
                "cash" if name in CASH else "adjustments" if name in ADJ_API_NAMES else None)
        if kind is None:
            continue
        # An explicit conflicting standard ID must not be overridden by a label.
        if aid == "ifrs-full_CashFlowsFromUsedInOperatingActivities":
            continue
        v = money(r.get(field), 1)
        if v is not None:
            groups[kind].append({"value":v,"account_id":aid,"name":r.get("account_nm")})
    out = {}
    for k, rs in groups.items():
        vals = {r["value"] for r in rs}
        if len(vals)==1:
            out[k] = {"value":next(iter(vals)), "rows":rs}
    return out


def find_anchor(rows, field):
    return anchor_details(rows,field).get("cash",{}).get("value")


def all_anchors(rows, field):
    return {k:v["value"] for k,v in anchor_details(rows,field).items()}


def detailed_adjustment_rows(table,scale):
    """Recognize the explicit profit/adjustment/WC/cash bridge only.
    A rounded subtotal is supported only if every displayed detail adds to it.
    """
    if scale not in (1000,1000000):
        return None
    rows=[]
    for row in cells(table):
        if len(row)!=2:
            continue
        label=normalized_label(row[0])
        value=money(row[1],scale)
        if value is None and compact(row[1]) in {"-","–"}:
            value=0
        rows.append((label,value))
    names=(
        {"분기순이익(손실)","분기순이익","당기순이익","당기순이익(손실)","당기순손익"},
        {"조정","수익비용의조정","손익조정사항","조정사항"},
        {"운전자본조정","운전자본의조정","영업활동으로인한자산부채의변동"},
        CASH,
    )
    indices=[]
    for choices in names:
        found=[i for i,(name,val) in enumerate(rows) if name in choices and type(val) is int]
        if len(found)!=1:
            return None
        indices.append(found[0])
    i,j,k,q=indices
    if not i<j<k<q or j!=i+1:
        return None
    details=[v for name,v in rows[j+1:k]]
    profit,subtotal,wc,cash=[rows[n][1] for n in indices]
    if not 2<=len(details)<=200 or any(type(v) is not int for v in details):
        return None
    if sum(details)!=subtotal or profit+subtotal+wc!=cash:
        return None
    return {"rows":details,"profit":profit,"subtotal":subtotal,"working_capital":wc,"cash":cash}


def inspect_table(table, scale, period, adjustment_section=False):
    # The first pass supports period-separated two/three-column disclosure tables.
    # An explicit period marker can be in a cell inside the table.
    result = {"period": period, "scale": scale, "values": {}, "cash": None, "adjustments": None, "reason": None}
    explicit_period, explicit_scale = None, None
    seen_data = False
    for row in cells(table):
        for cell in row:
            p = compact(cell)
            if p in CURRENT | PRIOR:
                new = "current" if p in CURRENT else "prior"
                if seen_data or explicit_period not in (None, new):
                    result["reason"] = "MULTIPLE_PERIOD_COLUMNS"
                    return result
                explicit_period = result["period"] = new
            u = re.fullmatch(r"\(?단위[:：](원|천원|백만원)\)?", p)
            if u:
                new = UNIT[u[1]]
                if seen_data or explicit_scale not in (None, new):
                    result["reason"] = "UNIT_CONFLICT"
                    return result
                explicit_scale = result["scale"] = new
        if result["scale"] is None:
            continue
        labels = [(i, NAMES.get(normalized_label(c))) for i, c in enumerate(row) if normalized_label(c) in NAMES]
        cash = [i for i, c in enumerate(row) if normalized_label(c) in CASH]
        adj = [i for i, c in enumerate(row) if normalized_label(c) in ADJ or
               (adjustment_section and normalized_label(c) == "합계")]
        # A row can repeat a parent subtotal label before its child item.
        if labels or cash:
            adj = []
        if not labels and not cash and not adj:
            continue
        seen_data = True
        if len(labels) + len(cash) + len(adj) != 1:
            result["reason"] = "AMBIGUOUS_ROW"
            return result
        i = labels[0][0] if labels else (cash[0] if cash else adj[0])
        if adj and any(compact(x) and money(x,result["scale"]) is None for x in row[i+1:]):
            continue
        vals = row_value(row[i+1:], result["scale"])
        if adj and not vals and not any(compact(x) for x in row[i+1:]):
            continue
        if len(vals) != 1:
            result["reason"] = "AMBIGUOUS_VALUE"
            return result
        if labels:
            result["values"].setdefault(labels[0][1], []).append(vals[0])
        else:
            k = "cash" if cash else "adjustments"
            if result[k] is not None and result[k] != vals[0]:
                result["reason"] = "ANCHOR_CONFLICT"
                return result
            result[k] = vals[0]
    result["rounding_detail"]=detailed_adjustment_rows(table,result["scale"])
    return result


def inspect_period_tables(table, scale, period, adjustment_section=False):
    """Normalize two explicit period columns. Unit/header merges are not data merges.
    Strictly reject merged or irregular data rows rather than shifting amounts.
    """
    rr = list(cells(table))
    trs = [tr for tr in table.iter() if local(tr.tag).upper()=="TR"]
    header = None
    for i, row in enumerate(rr[:12]):
        if len(row)==3 and compact(row[1]) in CURRENT and compact(row[2]) in PRIOR:
            if compact(row[0]) not in {"구분","과목","항목","내역",""}:
                continue
            header = i
            break
    if header is None:
        return [inspect_table(table,scale,period,adjustment_section)]
    units=set()
    for row in rr[:header+1]:
        for cell in row:
            match=re.fullmatch(r"\(?단위[:：](원|천원|백만원)\)?",compact(cell))
            if match:
                units.add(UNIT[match[1]])
    if len(units)>1:
        return [dict(period=period,scale=None,values={},cash=None,adjustments=None,reason="UNIT_CONFLICT")]
    if units:
        scale=next(iter(units))
    if scale is None:
        return [inspect_table(table,scale,period,adjustment_section)]
    rest=rr[header+1:]
    # Header merges for a unit caption are harmless. Data-cell merges are not.
    def merged(tr):
        return any(c.get("ROWSPAN",c.get("rowspan","1"))!="1" or c.get("COLSPAN",c.get("colspan","1"))!="1"
                   for c in tr if local(c.tag).upper() in {"TD","TH","TE","TU"})
    if merged(trs[header]) or any(
        (len(row)!=3 or merged(tr)) for row,tr in zip(rest,trs[header+1:]) if any(compact(x) for x in row)
    ):
        return [dict(period=period,scale=scale,values={},cash=None,adjustments=None,reason="AMBIGUOUS_DATA_COLUMNS")]
    out=[]
    for j,key in ((1,"current"),(2,"prior")):
        single=ET.Element("TABLE")
        for row in rest:
            if not any(compact(x) for x in row):
                continue
            tr=ET.SubElement(single,"TR")
            ET.SubElement(tr,"TD").text=row[0]
            ET.SubElement(tr,"TD").text=row[j]
        out.append(inspect_table(single,scale,key,adjustment_section))
    return out



def metadata(text, period, scale):
    p=compact(text)
    u=re.search(r"\(?단위[:：](원|천원|백만원)\)?",p)
    if u:
        scale=UNIT[u[1]]
        p=p[:u.start()]+p[u.end():]
    p=re.sub(r"^[①②③④⑤⑴⑵⑶⑷]|^\(\d+\)","",p)
    if p in CURRENT|PRIOR:
        period="current" if p in CURRENT else "prior"
    return period,scale


def rollforward(table, period, scale, kind, title, fname):
    """Exact net-book-value rollforward only. Never use accumulated depreciation."""
    rows=list(cells(table))
    for row in rows[:4]:
        for c in row:
            period,scale=metadata(c,period,scale)
    if period is None or scale is None:
        return None
    # Only one unambiguous total amount column. Complex dimensional tables HOLD.
    header=[(i,row) for i,row in enumerate(rows[:5]) if compact(row[-1] if row else "") in
            {"공시금액","합계","자산의분류합계","장부금액합계","자산합계","유형자산합계","사용권자산합계"}]
    if len(header)!=1:
        return None
    ix,h=header[0]
    width=len(h)
    if width<2:
        return None
    # Header label cells are not numeric classes. Exact known label prefix.
    class_count=sum(bool(compact(c)) for c in h)
    if compact(h[0]) in {"구분","과목","항목"}:
        class_count-=1
    if class_count>1 and any("사용권자산" in compact(c) for c in h[:-1]) and kind=="ppe":
        return None  # cannot sum a PPE total already containing ROU with a separate ROU total
    opening=closing=None
    dep_index=None
    moves=[]
    for row in rows[ix+1:]:
        if not any(compact(c) for c in row):
            continue
        labels=[normalized_label(x) for x in row[:-1] if compact(x)]
        if not labels:
            continue
        # First identify the row label immediately before all numeric class columns.
        # This supports grouped labels/rowspans without inferring a missing number.
        if closing is not None and normalized_label(row[0]) in {
            "유형자산기타변동에대한기술","사용권자산기타변동에대한기술"}:
            continue
        if normalized_label(row[0]) in {"유형자산의변동에대한조정","사용권자산의변동에대한조정"} and not compact(row[-1]):
            continue
        amounts=[]
        for cell in reversed(row):
            v=money(cell,scale)
            if v is None and compact(cell) in {"-","–"}:
                v=0
            if v is None:
                break
            amounts.insert(0,v)
        if not amounts or len(amounts)!=class_count or len(row)<=len(amounts):
            return None
        label=normalized_label(row[-len(amounts)-1])
        if class_count>1 and not within(sum(amounts[:-1]),amounts[-1]):
            return None
        n=money(row[-1],scale)
        if n is None:
            if compact(row[-1]) in {"-","–"}:
                n=0 # a displayed nil movement, never a missing D&A value
            else:
                return None
        if len(row)>width or closing is not None:
            return None
        if label in {"기초","기초장부금액","기초순장부금액","기초장부가액"}:
            if opening is not None:
                return None
            opening=n
        elif label in {"기말","기말장부금액","기말순장부금액","기말장부가액"}:
            if opening is None:
                return None
            closing=n
        elif opening is not None:
            if label in {"감가상각","감가상각비","사용권자산감가상각비","유형자산감가상각비",
                         "감가상각비,유형자산","감가상각비,사용권자산"}:
                if dep_index is not None or n>=0:
                    return None
                dep_index=len(moves)
            moves.append(n)
    if opening is None or closing is None or dep_index is None or not within(opening+sum(moves),closing):
        return None
    return {"kind":kind,"period":period,"value":-moves[dep_index],"opening":opening,"closing":closing,
            "movements":moves,"dep_movement_index":dep_index,"scale":scale,"title":title,"file":fname}


def asset_evidence(root, scope, fname):
    expected="연결" if scope=="CFS" else "별도"
    inherited,active,period,scale,title=None,None,None,None,""
    found={}
    for k,v in blocks(root):
        if k=="text":
            s=section_scope(v)
            h=asset_heading(v,inherited)
            if s:
                inherited,active=s,None
                continue
            if h:
                active=h[1] if h[0]==expected else None
                title,period,scale=v,None,None
                continue
            if major_heading(v):
                active=None
            if active:
                period,scale=metadata(v,period,scale)
            continue
        if not active:
            continue
        a=rollforward(v,period,scale,active,title,fname)
        if a:
            found.setdefault((a["period"],active),[]).append(a)
        else:
            for row in list(cells(v))[:3]:
                for c in row:
                    period,scale=metadata(c,period,scale)
    return found


def automatic_asset_proof(evidence,receipt,scope,period,dep):
    a,b=evidence.get((period,"ppe"),[]),evidence.get((period,"rou"),[])
    if len(a)!=1 or len(b)!=1:
        return None
    proof={"method":"asset_rollforward_sum","receipt":receipt,"scope":scope,"period":period,
           "dep_won":dep,"ppe":a[0],"rou":b[0]}
    return proof if valid_asset_proof(proof,receipt,scope,period,dep) else None


def split_section(text):
    q=compact(text)
    if len(q)>240:
        return None
    if "현금의유출이없는비용" in q and "가산" in q:
        return "expense"
    if "현금의유입이없는수익" in q and "차감" in q:
        return "income"
    return None


def split_subtotals(table, scale, kind):
    rows=list(cells(table))
    header=None
    units=set()
    for i,row in enumerate(rows[:8]):
        for c in row:
            u=re.fullmatch(r"\(?단위[:：](원|천원|백만원)\)?",compact(c))
            if u: units.add(UNIT[u[1]])
        if len(row)==3 and compact(row[1]) in CURRENT and compact(row[2]) in PRIOR:
            header=i
            break
    if len(units)>1 or header is None:
        return {}
    if units: scale=next(iter(units))
    if scale is None:
        return {}
    trs=[tr for tr in table.iter() if local(tr.tag).upper()=="TR"]
    if any(c.get("ROWSPAN",c.get("rowspan","1"))!="1" or c.get("COLSPAN",c.get("colspan","1"))!="1"
           for tr in trs[header:] for c in tr if local(c.tag).upper() in {"TD","TH","TE","TU"}):
        return {}
    data=[row for row in rows[header+1:] if any(compact(x) for x in row)]
    if len(data)<2 or any(len(row)!=3 for row in data) or normalized_label(data[-1][0]) not in {"합계","소계"}:
        return {}
    if any(normalized_label(row[0]) in {"합계","소계"} for row in data[:-1]):
        return {}
    if kind=="income" and any(normalized_label(row[0]) in NAMES for row in data[:-1]):
        return {}
    out={}
    for j,key in ((1,"current"),(2,"prior")):
        vals=[]
        for row in data:
            v=money(row[j],scale)
            if v is None and compact(row[j]) in {"-","–"}: v=0
            if v is None: break
            vals.append(v)
        if len(vals)!=len(data) or not within(sum(vals[:-1]),vals[-1]):
            continue
        sign=1 if kind=="expense" else -1
        if any(v*sign<0 for v in vals):
            continue
        out[key]={"scale":scale,"rows":vals[:-1],"subtotal":vals[-1]}
    return out


def split_evidence(root,scope,receipt,fname):
    expected="연결" if scope=="CFS" else "별도"
    inherited,active,kind,scale,title=None,False,None,None,""
    found={}
    for tag,v in blocks(root):
        if tag=="text":
            s=section_scope(v)
            h=HEAD.fullmatch(v.strip())
            if s:
                inherited,active=s,False
                continue
            if h:
                active=note_scope(h,inherited)==expected
                title,kind,scale=v,None,None
                continue
            if major_heading(v):
                active=False
            if active:
                k=split_section(v)
                if k:
                    kind=k
                elif re.match(r"^\s*\(\d+\)",v) or adjustment_subsection(v):
                    kind=None
                _,scale=metadata(v,None,scale)
            continue
        if active and kind:
            for p,x in split_subtotals(v,scale,kind).items():
                found.setdefault((title,p,kind),[]).append(x)
            kind=None # a subsection binds to exactly the next amount table
    result={}
    for title,p,k in found:
        if k!="expense": continue
        a,b=found[(title,p,k)],found.get((title,p,"income"),[])
        if len(a)!=1 or len(b)!=1 or a[0]["scale"]!=b[0]["scale"]: continue
        proof={"method":"signed_noncash_subtotals","receipt":receipt,"scope":scope,"period":p,
               "file":fname,"title":title,"scale":a[0]["scale"],"expense":a[0],"income":b[0],
               "net":a[0]["subtotal"]+b[0]["subtotal"]}
        if valid_split_proof(proof,receipt,scope,p,proof["scale"]):
            result[(title,p)]=proof
    return result


def extract_document(blob, *, scope, anchors, receipt):
    out = {"status": "HOLD", "receipt": receipt, "scope": scope, "periods": {}, "diagnostics": []}
    try:
        if scope not in ("CFS", "OFS") or not re.fullmatch(r"\d{14}", receipt or ""):
            raise NoteError("BAD_SCOPE_OR_RECEIPT")
        if not anchors or any(not (type(v) is int or (isinstance(v,dict) and v and
                set(v)<={"cash","adjustments"} and all(type(n) is int for n in v.values()))) for v in anchors.values()):
            raise NoteError("MISSING_CASH_GENERATED_ANCHOR")
        docs = unpack_document(blob, receipt, scope)
        expected = "연결" if scope == "CFS" else "별도"
        found = {}
        for fname, root, repairs, mode in docs:
            out.setdefault("xml_repairs", []).append({"file": fname, "literal_ampersands": repairs, "parse_mode": mode})
            assets=asset_evidence(root,scope,fname)
            classified, seen_assets=class_evidence(root,scope,fname,"prior" in anchors,out.setdefault("asset_layout_diagnostics",[]))
            out.setdefault("asset_class_summary",[]).extend({"kind":a["kind"],"period":a["period"],"basis":a["basis"],"orientation":a["orientation"],"by_class":a["by_class"],"title":a["title"],"block":a["block"]} for a in classified)
            splits=split_evidence(root,scope,receipt,fname)
            active, period, scale, title = False, None, None, ""
            adj_section = False
            inherited = None
            for kind, data in blocks(root):
                if kind == "text":
                    t = data.strip()
                    section = section_scope(t)
                    if section:
                        inherited = section
                        active, period, scale, adj_section = False, None, None, False
                        continue
                    head = HEAD.fullmatch(t)
                    if head:
                        active = note_scope(head, inherited) == expected
                        title, period, scale = t, None, None
                        adj_section = False
                        continue
                    if major_heading(t):
                        active, period, scale = False, None, None
                        adj_section = False
                    if not active:
                        continue
                    p = compact(t)
                    if adjustment_subsection(t) or split_section(t)=="expense":
                        adj_section = True
                    elif split_section(t)=="income":
                        adj_section = False
                    elif re.match(r"^\d{1,3}[.．]\d{1,2}\s*", t) or p.startswith(("영업활동으로인한자산","운전자본","중요한비현금","재무활동에서")):
                        adj_section = False
                    # Separate period/unit on one line is common.
                    u = re.search(r"\(?단위[:：](원|천원|백만원)\)?", p)
                    if u:
                        scale = UNIT[u[1]]
                        p = p[:u.start()] + p[u.end():]
                    if p in CURRENT | PRIOR:
                        period = "current" if p in CURRENT else "prior"
                    continue
                if not active:
                    continue
                for v in inspect_period_tables(data, scale, period, adj_section):
                    if not v["values"]:
                        if not v["reason"]:
                            period, scale = v["period"], v["scale"]
                        elif len(out["diagnostics"]) < 100:
                            out["diagnostics"].append({"file":fname,"title":title,"period":v["period"],
                                "scale":v["scale"],"reason":v["reason"],"groups":[]})
                        continue
                    key = v["period"]
                    diag = {"file": fname, "title": title, "period": key, "reason": v["reason"],
                            "scale": v["scale"], "groups": sorted(v["values"]), "cash": v["cash"]}
                    out["diagnostics"].append(diag)
                    diag["adjustments"] = v["adjustments"]
                    if v["reason"] or key not in anchors or v["scale"] is None:
                        continue
                    available = {"cash":anchors[key]} if type(anchors[key]) is int else anchors[key]
                    split=splits.get((title,key))
                    if split and "adjustments" in available and v["adjustments"]==split["expense"]["subtotal"] and v["scale"]==split["scale"]:
                        v["adjustments"]=split["net"]
                        diag["split_adjustment_evidence"]=split
                    else:
                        split=None
                    comparable = [k for k in available if v[k] is not None]
                    if not comparable:
                        diag["reason"]="NOTE_ANCHOR_ABSENT"
                        continue
                    checks={k:{"note":v[k],"api":available[k]} for k in comparable}
                    audit={k:comparison(v[k],available[k]) for k in comparable}
                    diag["materiality_checks"]=audit
                    if not all(c["passed"] for c in audit.values()):
                        diag["reason"]="NOTE_ANCHOR_MISMATCH"
                        diag["anchor_differences_won"]={k:v[k]-available[k] for k in comparable}
                        continue
                    rounding=None
                    anchor_kind = "cash" if "cash" in comparable else "adjustments"
                    g = v["values"]
                    if any(len(a) != 1 or a[0] < 0 for a in g.values()):
                        diag["reason"] = "DUPLICATE_OR_NEGATIVE_COMPONENT"
                        continue
                    # No missing-zero inference. Reclassify only independently reviewed,
                    # receipt/period/scope/amount-matched depreciation already in the note.
                    proof = None
                    if set(g) in ({"dep","amort"},{"dep","amort","ip"}):
                        proof = build_coverage(classified,receipt,scope,key,g["dep"][0],
                                               g["ip"][0] if "ip" in g else None,seen_assets)
                        if proof is None:
                            # Do not bypass contradictory classified evidence by falling back.
                            # If the new engine cannot yet establish both classes, legacy
                            # evidence remains eligible, subject to independent review.
                            known={c for a in classified if a["period"]==key for c in a["by_class"]}
                            if not {"ppe","rou"}<=known:
                                proof = (automatic_asset_proof(assets,receipt,scope,key,g["dep"][0]) or
                                         reviewed_proof(receipt, scope, key, g["dep"][0]))
                            else:
                                diag["asset_coverage_conflict"]=True
                            if proof and not legacy_compatible(proof,classified,key,g["dep"][0],g["ip"][0] if "ip" in g else None):
                                proof=None
                                diag["asset_coverage_conflict"]=True
                        if proof:
                            g = dict(g)
                            label="dep_incl_rou_ip" if proof.get("method")=="asset_class_coverage_v1" and "ip" in proof["includes"] else "dep_incl_rou"
                            g[label] = g.pop("dep")
                            diag["rou_inclusion_evidence"] = proof
                            if proof.get("method")=="asset_rollforward_sum":
                                diag["asset_sum_check"]=comparison(proof["ppe"]["value"]+proof["rou"]["value"],g["dep_incl_rou"][0])
                    if set(g) not in COMPONENT_SETS:
                        diag["reason"] = "INCOMPLETE_OR_OVERLAPPING_COMPONENTS"
                        diag["reported_components"] = {k:a[0] for k,a in g.items()}
                        continue
                    values = {k: a[0] for k, a in g.items()}
                    found.setdefault(key, []).append({"value": sum(values.values()), "components": values,
                        "file": fname, "title": title, "scale": v["scale"], "cash": v["cash"],
                        "anchor_kind":anchor_kind, "anchor_value":v[anchor_kind],
                        "rou_inclusion_evidence":proof,"split_adjustment_evidence":split,
                        "rounding_evidence":rounding,"anchor_checks":checks,
                        "materiality_policy":POLICY,"materiality_checks":audit})
        for key in anchors:
            choices = found.get(key, [])
            if len(choices) == 1:
                out["periods"][key] = choices[0]
        if set(out["periods"]) == set(anchors):
            out["status"], out["reason"] = "OK", "CASH_NOTE_VERIFIED"
        else:
            out["reason"] = "NOTE_PERIODS_UNVERIFIED"
    except (NoteError, ValueError, TypeError, KeyError) as e:
        out["reason"] = str(e) if isinstance(e, NoteError) else "INVALID_DOCUMENT"
    return out


def recover_document(dart, *, current_rows, annual_rows, current, annual, year, report, scope):
    out = {"status": "HOLD", "reason": "UNVERIFIED", "current": None, "annual": None}
    receipt = receipt_from_rows(current_rows)
    ar = receipt_from_rows(annual_rows) if report != "11011" else None
    if report not in {"11013", "11012", "11014", "11011"}:
        out["reason"] = "UNSUPPORTED_REPORT"
        return out
    if not receipt or (report != "11011" and not ar):
        out["reason"] = "RECEIPT_UNVERIFIED"
        return out
    # Exact report dates and legal entity bound by same full-statement API receipt.
    anchors = {"current": all_anchors(current_rows, "thstrm_amount")}
    if report != "11011":
        anchors["prior"] = all_anchors(current_rows, "frmtrm_amount")
        aa = {"current": all_anchors(annual_rows, "thstrm_amount")}
    else:
        aa = {}
    if any(not v for v in list(anchors.values()) + list(aa.values())):
        out["reason"] = "MISSING_RECONCILIATION_ANCHOR"
        return out
    try:
        a = extract_document(dart.raw("document.xml", rcept_no=receipt), scope=scope, anchors=anchors, receipt=receipt)
        out["current"] = a
        if a["status"] != "OK":
            out["reason"] = "CURRENT_DOCUMENT_HOLD"
            return out
        b = extract_document(dart.raw("document.xml", rcept_no=ar), scope=scope, anchors=aa, receipt=ar) if aa else None
        out["annual"] = b
        if b is not None and b["status"] != "OK":
            out["reason"] = "ANNUAL_DOCUMENT_HOLD"
            return out
        c = a["periods"]["current"]["value"]
        p = a["periods"].get("prior", {}).get("value")
        n = b["periods"]["current"]["value"] if b else None
        out["api_dna_checks"]={}
        for key, old, new in (("current",current.get("dna"), c), ("prior_ytd",current.get("_prev", {}).get("dna"), p), ("prior_annual",annual.get("dna"), n)):
            if old is not None and new is not None:
                out["api_dna_checks"][key]=comparison(new,old)
            if old is not None and new is not None and not within(new,old):
                out["reason"] = "API_DOCUMENT_CONFLICT"
                return out
        ttm = c if b is None else c + n - p
        if ttm < 0:
            out["reason"] = "NEGATIVE_TTM"
            return out
        out.update(status="OK", reason="VERIFIED_DOCUMENT", dna=c, prior_ytd=p, prior_annual=n, ttm=ttm)
    except Exception as e:
        out["reason"], out["error_type"] = "DOCUMENT_FETCH_OR_PARSE_FAILED", type(e).__name__
    return out
