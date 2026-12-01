"""Conservative OpenDART XBRL cash-flow note D&A fallback (research only).

No remote taxonomy fetch, no archive extraction, no LLM, no missing-to-zero.
Only explicit IFRS consolidated/separate contexts, KRW, exact duration and
entity matched by the full-statement API's CFO can produce accepted amounts.
Unmapped extension tags and non-reconciliation notes are diagnostic candidates.
"""
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal, InvalidOperation

X = "http://www.xbrl.org/2003/instance"
D = "http://xbrl.org/2006/xbrldi"
L = "http://www.xbrl.org/2003/linkbase"
XL = "http://www.w3.org/1999/xlink"
XS = "http://www.w3.org/2001/XMLSchema"
ISO = "http://www.xbrl.org/2003/iso4217"
MAX_ZIP = 50 * 1024 * 1024
MAX_XML = 24 * 1024 * 1024
MAX_TOTAL = 120 * 1024 * 1024
MAX_FILES = 1000
ADJUSTMENTS = {
    "AdjustmentsForDepreciationAndAmortisationExpense": "total",
    "AdjustmentsForDepreciationAndAmortizationExpense": "total",
    "AdjustmentsForDepreciationExpense": "dep",
    "AdjustmentsForAmortisationExpense": "amort",
    "AdjustmentsForAmortizationExpense": "amort",
}
GENERIC = {
    "DepreciationAndAmortisationExpense": "total",
    "DepreciationAndAmortizationExpense": "total",
    "DepreciationExpense": "dep",
    "AmortisationExpense": "amort",
    "AmortizationExpense": "amort",
}
CFO = {"CashFlowsFromUsedInOperatingActivities",
       "NetCashFlowsFromUsedInOperatingActivities"}
REPORT_CODES = {"11013", "11012", "11014", "11011"}


class NoteError(ValueError):
    pass


def local(tag):
    return tag.rsplit("}", 1)[-1]


def namespace(tag):
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def ifrs(ns):
    return bool(re.fullmatch(r"https?://xbrl\.ifrs\.org/taxonomy/\d{4}-\d\d-\d\d/ifrs-full", ns))


def parse_xml(raw):
    # Only UTF-8/ASCII XML supported initially. Reject DTDs before parsing.
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise NoteError("UNSUPPORTED_XML_ENCODING")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", decoded, re.I) or "\x00" in decoded:
        raise NoteError("UNSAFE_XML")
    # ElementTree does not retain QName namespace declarations. Track scoped
    # maps so a local prefix redefinition cannot spoof an IFRS dimension/unit.
    ns, stack, pending = {}, [], {}
    try:
        parser = ET.iterparse(io.StringIO(decoded), events=("start", "end", "start-ns"))
        for ev, value in parser:
            if ev == "start-ns":
                pending[value[0]] = value[1]
            elif ev == "start":
                current = dict(stack[-1] if stack else {})
                current.update(pending)
                pending.clear()
                stack.append(current)
                if value.tag in {f"{{{D}}}explicitMember", f"{{{X}}}measure"}:
                    ns[id(value)] = current
            else:
                stack.pop()
        return parser.root, ns
    except ET.ParseError:
        raise NoteError("INVALID_XML")


def unpack(blob):
    if not isinstance(blob, bytes) or len(blob) > MAX_ZIP:
        raise NoteError("ZIP_SIZE_LIMIT")
    if not zipfile.is_zipfile(io.BytesIO(blob)):
        # DART sometimes responds with status XML rather than a ZIP.
        try:
            root, _ = parse_xml(blob)
            status = root.findtext("status")
        except NoteError:
            status = None
        raise NoteError("DART_STATUS_" + status if status and re.fullmatch(r"\d{3}", status)
                        else "NOT_XBRL_ZIP")
    result = []
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            infos = z.infolist()
            if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_TOTAL:
                raise NoteError("ZIP_EXPANSION_LIMIT")
            names = set()
            for info in infos:
                name = info.filename
                if info.is_dir() or not name.lower().endswith((".xbrl", ".xml", ".xsd")):
                    continue
                if name in names or info.flag_bits & 1:
                    raise NoteError("DUPLICATE_OR_ENCRYPTED_MEMBER")
                names.add(name)
                if info.file_size > MAX_XML:
                    raise NoteError("XML_SIZE_LIMIT")
                with z.open(info) as handle:
                    raw = handle.read(MAX_XML + 1)
                if len(raw) > MAX_XML:
                    raise NoteError("XML_SIZE_LIMIT")
                root, ns = parse_xml(raw)
                result.append((name, root, ns))
    except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError):
        raise NoteError("ZIP_READ_FAILED")
    if not result:
        raise NoteError("EMPTY_XBRL")
    return result


def qname(text, node, ns):
    text = (text or "").strip()
    if ":" not in text:
        return ns.get(id(node), {}).get("", ""), text
    prefix, name = text.split(":", 1)
    return ns.get(id(node), {}).get(prefix, ""), name


def exact_integer(text):
    # XBRL numeric values are unscaled in an instance, decimals describes
    # accuracy; do not multiply by 10**decimals. No iXBRL scale support.
    s = (text or "").strip()
    if not re.fullmatch(r"[+-]?\d{1,20}(?:\.\d{1,12})?", s):
        return None
    try:
        v = Decimal(s)
        return int(v) if v == v.to_integral_value() else None
    except InvalidOperation:
        return None


def contexts(root, ns, scope):
    result = {}
    bad = set()
    for ctx in root.findall(f"{{{X}}}context"):
        cid = ctx.get("id")
        if not cid:
            continue
        if cid in result or cid in bad:
            result.pop(cid, None)
            bad.add(cid)
            continue
        bad.add(cid)  # also rejects duplicate invalid contexts
        entity = ctx.find(f"{{{X}}}entity/{{{X}}}identifier")
        period = ctx.find(f"{{{X}}}period")
        if entity is None or not entity.text or not entity.get("scheme") or period is None:
            continue
        start = period.findtext(f"{{{X}}}startDate")
        end = period.findtext(f"{{{X}}}endDate")
        if not start or not end or len(period) != 2:
            continue
        try:
            if date.fromisoformat(start) >= date.fromisoformat(end):
                continue
        except ValueError:
            continue
        members = list(ctx.iter(f"{{{D}}}explicitMember"))
        # Only the scope axis is allowed. Any other dimension, typed member,
        # segment/scenario data, or default scope is withheld in this version.
        if len(members) != 1 or list(ctx.iter(f"{{{D}}}typedMember")):
            continue
        if any(child.tag != f"{{{D}}}explicitMember"
               for area in ctx.iter() if area.tag in {f"{{{X}}}segment", f"{{{X}}}scenario"}
               for child in area):
            continue
        m = members[0]
        axis_ns, axis = qname(m.get("dimension"), m, ns)
        member_ns, member = qname(m.text, m, ns)
        if not ifrs(axis_ns) or axis_ns != member_ns or axis != "ConsolidatedAndSeparateFinancialStatementsAxis":
            continue
        if member != {"CFS": "ConsolidatedMember", "OFS": "SeparateMember"}[scope]:
            continue
        result[cid] = ((entity.get("scheme"), entity.text.strip()), start, end)
    return result


def krw_units(root, ns):
    counts = {}
    approved = set()
    for unit in root.findall(f"{{{X}}}unit"):
        uid = unit.get("id")
        counts[uid] = counts.get(uid, 0) + 1
        if len(unit) == 1 and unit[0].tag == f"{{{X}}}measure" and qname(unit[0].text, unit[0], ns) == (ISO, "KRW"):
            approved.add(uid)
    return {u for u in approved if u and counts[u] == 1}


def reconciliation_roles(docs):
    """Only presentation roles explicitly describing operating cash reconciliation.
    A linkbase is evidence of concept placement, not proof of fact dimensions.
    """
    definitions = {}
    for _, root, _ in docs:
        for role in root.iter(f"{{{L}}}roleType"):
            uri = role.get("roleURI")
            definition = role.findtext(f"{{{L}}}definition") or ""
            if uri:
                definitions.setdefault(uri, set()).add(definition)
    eligible = set()
    for uri, texts in definitions.items():
        if len(texts) != 1:
            continue
        desc = re.sub(r"[\W_]+", "", next(iter(texts))).lower()
        if any(s in desc for s in (
            "영업활동으로인한현금흐름", "영업활동에서창출된현금",
            "영업에서창출된현금", "영업활동현금흐름의조정",
            "현금흐름표의조정", "reconciliationofprofitlosstonetcashflows",
            "reconciliationofprofitlosstocashflows", "cashgeneratedfromoperations",
            "adjustmentstoreconcileprofitloss", "adjustmentsforoperatingcashflows",
        )):
            eligible.add(uri)
    # Resolve standard IFRS concept locator fragments only. Extension taxonomy
    # names are deliberately not auto-mapped by substring or Korean label.
    roles = {}
    for _, root, _ in docs:
        for link in root.iter(f"{{{L}}}presentationLink"):
            uri = link.get(f"{{{XL}}}role")
            if uri not in eligible:
                continue
            for loc in link.findall(f"{{{L}}}loc"):
                fragment = (loc.get(f"{{{XL}}}href") or "").rsplit("#", 1)[-1]
                if fragment.startswith("ifrs-full_"):
                    roles.setdefault(fragment[len("ifrs-full_"):], set()).add(uri)
    return roles


def extract_dna(blob, *, scope, periods, receipt):
    """periods: named {start,end,cfo} with exact API CFO anchor for each duration.
    Output integer KRW with evidence, never a total inferred from balance changes.
    """
    out = {"receipt": receipt, "scope": scope, "status": "HOLD", "periods": {}}
    try:
        if scope not in ("CFS", "OFS") or not isinstance(receipt, str) or not re.fullmatch(r"\d{14}", receipt):
            raise NoteError("BAD_SCOPE_OR_RECEIPT")
        if not periods:
            raise NoteError("NO_PERIODS")
        for p in periods.values():
            if type(p.get("cfo")) is not int or date.fromisoformat(p["start"]) >= date.fromisoformat(p["end"]):
                raise NoteError("BAD_PERIOD_OR_CFO_ANCHOR")
        docs = unpack(blob)
        roles = reconciliation_roles(docs)
        # We only accept one economic entity per archive/period. Files that
        # contain different entities or conflicting facts stay HOLD.
        facts, candidates = [], set()
        rejected = {}
        for fname, root, ns in docs:
            if root.tag != f"{{{X}}}xbrl":
                continue
            cs, us = contexts(root, ns, scope), krw_units(root, ns)
            for fact in root:
                concept, tax = local(fact.tag), namespace(fact.tag)
                if not ifrs(tax) and ("depreciat" in concept.lower() or "amortis" in concept.lower() or "amortiz" in concept.lower()):
                    if len(candidates) < 100:
                        candidates.add(concept)
                relevant = concept in ADJUSTMENTS.keys() | GENERIC.keys() or any(
                    word in concept.lower() for word in ("depreciat", "amortis", "amortiz"))
                def reject(reason):
                    if relevant:
                        key = (concept, reason)
                        if key in rejected or len(rejected) < 200:
                            rejected[key] = rejected.get(key, 0) + 1
                if not ifrs(tax) or concept not in ADJUSTMENTS.keys() | GENERIC.keys() | CFO:
                    reject("UNMAPPED_CONCEPT")
                    continue
                cid = fact.get("contextRef")
                if cid not in cs:
                    reject("CONTEXT_SCOPE_OR_DIMENSIONS")
                    continue
                if fact.get("unitRef") not in us or len(fact):
                    reject("UNIT_OR_NONSCALAR")
                    continue
                v = exact_integer(fact.text)
                if v is None:
                    reject("NONINTEGER_OR_MISSING")
                    continue
                if concept in GENERIC and not roles.get(concept):
                    reject("NO_RECONCILIATION_ROLE")
                facts.append({"concept": concept, "value": v, "context": cid,
                              "entity": cs[cid][0], "start": cs[cid][1], "end": cs[cid][2],
                              "file": fname, "decimals": fact.get("decimals"),
                              "roles": sorted(roles.get(concept, ()))})
        out["candidate_extension_concepts"] = sorted(candidates)
        out["rejected_concepts"] = [{"concept": k[0], "reason": k[1], "count": n} for k,n in sorted(rejected.items())]
        bound_entities = set()
        for name, p in periods.items():
            matched = [f for f in facts if f["start"] == p["start"] and f["end"] == p["end"]]
            anchors = [f for f in matched if f["concept"] in CFO]
            # No approximate match, no cross-entity/period substitution.
            entities = {f["entity"] for f in anchors}
            if len(entities) != 1 or {f["value"] for f in anchors} != {p["cfo"]}:
                out["periods"][name] = {"status": "HOLD", "reason": "CFO_SCOPE_PERIOD_ANCHOR_UNVERIFIED"}
                continue
            entity = next(iter(entities))
            bound_entities.add(entity)
            eligible = [f for f in matched if f["entity"] == entity
                        and (f["concept"] in ADJUSTMENTS or
                             f["concept"] in GENERIC and f["roles"])]
            if any(f["value"] < 0 for f in eligible):
                out["periods"][name] = {"status": "HOLD", "reason": "NEGATIVE_DNA_FACT"}
                continue
            groups = {}
            for f in eligible:
                kind = ADJUSTMENTS.get(f["concept"]) or GENERIC[f["concept"]]
                groups.setdefault(kind, []).append(f)
            def unique(kind):
                return {f["value"] for f in groups.get(kind, [])}
            v, evidence, reason = None, [], "NO_ELIGIBLE_DNA"
            if groups:
                if any(len(unique(k)) != 1 for k in groups):
                    reason = "CONFLICTING_DNA_FACTS"
                elif "total" in groups:
                    v = next(iter(unique("total")))
                    if any(next(iter(unique(k))) > v for k in groups if k != "total") or (
                        {"dep", "amort"} <= groups.keys() and
                        next(iter(unique("dep"))) + next(iter(unique("amort"))) != v):
                        v, reason = None, "TOTAL_COMPONENT_CONFLICT"
                    else:
                        evidence, reason = groups["total"], "TOTAL"
                elif {"dep", "amort"} <= groups.keys():
                    # Separate components need the same reconciliation role,
                    # or both must be explicit cash-flow adjustment concepts.
                    a, b = groups["dep"], groups["amort"]
                    both_adjustments = any(f["concept"] in ADJUSTMENTS for f in a) and any(f["concept"] in ADJUSTMENTS for f in b)
                    common_role = {r for f in a for r in f["roles"]} & {r for f in b for r in f["roles"]}
                    if both_adjustments or common_role:
                        v, evidence, reason = next(iter(unique("dep"))) + next(iter(unique("amort"))), a + b, "COMPONENT_SUM"
                    else:
                        reason = "COMPONENT_ROLE_MISMATCH"
                else:
                    reason = "PARTIAL_COMPONENTS"
            out["periods"][name] = {"status": "OK" if v is not None else "HOLD", "reason": reason,
                                    "value": v, "evidence": evidence}
        if len(bound_entities) > 1:
            out["periods"] = {}
            out["reason"] = "ENTITY_CHANGED"
        elif all(p["status"] == "OK" for p in out["periods"].values()):
            out["status"] = "OK"
        else:
            out["reason"] = "INCOMPLETE_PERIODS"
    except (NoteError, ValueError, KeyError, TypeError, AttributeError) as exc:
        out["reason"] = str(exc) if isinstance(exc, NoteError) else "INVALID_INPUT"
    return out


def receipt_from_rows(rows):
    receipts = {str(r.get("rcept_no") or "") for r in rows}
    return next(iter(receipts)) if len(receipts) == 1 and re.fullmatch(r"\d{14}", next(iter(receipts))) else None


def collect(dart, rows, report, scope, periods):
    receipt = receipt_from_rows(rows)
    if not receipt or report not in REPORT_CODES:
        return {"status": "HOLD", "reason": "RECEIPT_OR_REPORT_UNVERIFIED"}
    try:
        blob = dart.raw("fnlttXbrl.xml", rcept_no=receipt, reprt_code=report)
    except Exception:
        # Existing Dart.raw exception text can contain the API URL. Never log it.
        return {"status": "HOLD", "reason": "XBRL_FETCH_FAILED", "receipt": receipt}
    return extract_dna(blob, scope=scope, periods=periods, receipt=receipt)


def recover_ttm(dart, *, current_rows, annual_rows, current, annual, year, report, scope):
    """Opt-in bridge to build_cards. Calendar fiscal year only in v1.
    Require XBRL for every needed period and agreement with any known API value.
    Never mutate existing inputs on HOLD.
    """
    out = {"status": "HOLD", "reason": "UNVERIFIED", "current": None, "annual": None}
    try:
        y = int(year)
        suffix = {"11013": "03-31", "11012": "06-30", "11014": "09-30", "11011": "12-31"}[report]
        current_p = {"current": {"start": f"{y}-01-01", "end": f"{y}-{suffix}", "cfo": current.get("cfo")}}
        if report != "11011":
            current_p["prior_ytd"] = {"start": f"{y-1}-01-01", "end": f"{y-1}-{suffix}",
                                      "cfo": current.get("_prev", {}).get("cfo")}
            annual_p = {"annual": {"start": f"{y-1}-01-01", "end": f"{y-1}-12-31", "cfo": annual.get("cfo")}}
        else:
            annual_p = {}
        if any(type(p["cfo"]) is not int for p in list(current_p.values()) + list(annual_p.values())):
            out["reason"] = "MISSING_CFO_ANCHORS"
            return out
        a = collect(dart, current_rows, report, scope, current_p)
        out["current"] = a
        if a["status"] != "OK":
            out["reason"] = "CURRENT_XBRL_HOLD"
            return out
        b = collect(dart, annual_rows, "11011", scope, annual_p) if annual_p else None
        out["annual"] = b
        if b is not None and b["status"] != "OK":
            out["reason"] = "ANNUAL_XBRL_HOLD"
            return out
        # Require the same economic entity across the two independently fetched archives.
        if b is not None:
            entities = {tuple(f["entity"]) for report_result in (a, b)
                        for p in report_result["periods"].values() for f in p["evidence"]}
            if len(entities) != 1:
                out["reason"] = "ENTITY_CHANGED_ACROSS_REPORTS"
                return out
        c = a["periods"]["current"]["value"]
        prev = a["periods"].get("prior_ytd", {}).get("value")
        ann = b["periods"]["annual"]["value"] if b else None
        for old, new in ((current.get("dna"), c), (current.get("_prev", {}).get("dna"), prev), (annual.get("dna"), ann)):
            if old is not None and new is not None and old != new:
                out["reason"] = "API_XBRL_CONFLICT"
                return out
        ttm = c if b is None else c + ann - prev
        if ttm < 0:
            out["reason"] = "NEGATIVE_TTM"
            return out
        out.update(status="OK", reason="VERIFIED_XBRL", dna=c, prior_ytd=prev, prior_annual=ann, ttm=ttm)
    except (KeyError, TypeError, ValueError, AttributeError):
        out["reason"] = "INVALID_REPORT_INPUT"
    return out
