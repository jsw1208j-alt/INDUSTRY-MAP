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
                  {"dep_incl_rou","amort"},{"dep_incl_rou","amort","ip"})
CURRENT = {"당기", "당분기", "당반기", "당기누적", "당분기누적", "당반기누적"}
PRIOR = {"전기", "전분기", "전반기", "전기누적", "전분기누적", "전반기누적"}
UNIT = {"원": 1, "천원": 1000, "백만원": 1000000}
HEAD = re.compile(r"^\d{1,3}[.．]\s*(?:(연결|별도)\s*)?현금흐름표\s*(?:[-–]\s*(연결|별도)\s*)?(?:\((연결|별도)\))?$")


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
    return bool(re.match(r"^\d{1,3}[.．](?!\d)\s*\S", text))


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
                    if adjustment_subsection(t):
                        adj_section = True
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
                    comparable = [k for k in available if v[k] is not None]
                    if not comparable:
                        diag["reason"]="NOTE_ANCHOR_ABSENT"
                        continue
                    if any(abs(v[k]-available[k])*2>v["scale"] for k in comparable):
                        diag["reason"]="NOTE_ANCHOR_MISMATCH"
                        continue
                    anchor_kind = "cash" if "cash" in comparable else "adjustments"
                    g = v["values"]
                    if any(len(a) != 1 or a[0] < 0 for a in g.values()):
                        diag["reason"] = "DUPLICATE_OR_NEGATIVE_COMPONENT"
                        continue
                    # No missing-zero inference. Reclassify only independently reviewed,
                    # receipt/period/scope/amount-matched depreciation already in the note.
                    proof = None
                    if set(g) in ({"dep","amort"},{"dep","amort","ip"}):
                        proof = reviewed_proof(receipt, scope, key, g["dep"][0])
                        if proof:
                            g = dict(g)
                            g["dep_incl_rou"] = g.pop("dep")
                            diag["rou_inclusion_evidence"] = proof
                    if set(g) not in COMPONENT_SETS:
                        diag["reason"] = "INCOMPLETE_OR_OVERLAPPING_COMPONENTS"
                        diag["reported_components"] = {k:a[0] for k,a in g.items()}
                        continue
                    values = {k: a[0] for k, a in g.items()}
                    found.setdefault(key, []).append({"value": sum(values.values()), "components": values,
                        "file": fname, "title": title, "scale": v["scale"], "cash": v["cash"],
                        "anchor_kind":anchor_kind, "anchor_value":v[anchor_kind],
                        "rou_inclusion_evidence":proof,
                        "anchor_checks":{k:{"note":v[k],"api":available[k]} for k in comparable}})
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
        for old, new in ((current.get("dna"), c), (current.get("_prev", {}).get("dna"), p), (annual.get("dna"), n)):
            if old is not None and new is not None and old != new:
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
