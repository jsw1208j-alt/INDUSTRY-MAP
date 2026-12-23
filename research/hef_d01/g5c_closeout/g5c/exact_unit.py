"""Bounded G5-C R3 XBRL proof checker, separate from operating eligibility."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re
import xml.etree.ElementTree as ET

XBI="http://www.xbrl.org/2003/instance"
XBD="http://xbrl.org/2006/xbrldi"
XSI="http://www.w3.org/2001/XMLSchema-instance"
ISO4217="http://www.xbrl.org/2003/iso4217"
DART_CIK="http://dart.fss.or.kr/ifrs/CIK"
IFRS=re.compile(r"https?://xbrl\.(?:ifrs|iasb)\.org/taxonomy/[0-9]{4}-[0-9]{2}-[0-9]{2}/ifrs(?:-full)?")
DART=re.compile(r"https?://(?:dart|opendart)\.fss\.or\.kr/taxonomy/[0-9]{4}-[0-9]{2}-[0-9]{2}/(?:ifrs/dart|dart)")
NC=r"[A-Za-z_][A-Za-z0-9_.-]*"
REF=re.compile(NC)
QNAME=re.compile(rf"({NC}):({NC})")
DEC=re.compile(r"[+-]?[0-9]{1,19}(?:\.[0-9]{1,12})?")
PREC=re.compile(r"(?:INF|-?(?:0|[1-9]|1[0-2]))")
HEX=re.compile(r"[0-9a-f]{64}")
CORP=re.compile(r"[0-9]{8}")
DAY=re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
XML_SPACE=" \n\t\r"
SCOPES={"CONSOLIDATED":"ConsolidatedMember","SEPARATE":"SeparateMember"}
MIN_I64=-(2**63)
MAX_I64=2**63-1
POLICY="G5C_R3_EXACT_KRW_DURATION_V1"
POLICY_SEGMENT="G5C_R3_EXACT_KRW_DURATION_SEGMENT_V1"

def tag(uri, name):
    return f"{{{uri}}}{name}"

class EvidenceRejected(ValueError):
    def __init__(self, code):
        self.code=code
        super().__init__(code)

def need(ok, code):
    if not ok:
        raise EvidenceRejected(code)

@dataclass(frozen=True)
class FactPin:
    instance_sha256: str
    entity: str
    start: str
    end: str
    scope: str
    concept: str
    context_id: str
    unit_id: str
    decimals: str
    amount_won: int

@dataclass(frozen=True)
class VerifiedFact:
    pin: FactPin
    measure: str
    lexical_amount: str
    decimal_amount: Decimal
    policy: str=POLICY

def txt(el):
    return (el.text or "").strip(XML_SPACE)

def exact_date(raw):
    try:
        return DAY.fullmatch(raw) is not None and date.fromisoformat(raw).isoformat()==raw
    except (TypeError,ValueError):
        return False

def parse_scoped(data):
    """Compute lexical QName bindings only at elements whose text/attrs use QNames."""
    try:
        text=data.decode("utf-8-sig", "strict")
    except UnicodeDecodeError as e:
        raise EvidenceRejected("ENCODING_OUT_OF_SCOPE") from e
    need("\x00" not in text,"ENCODING_OUT_OF_SCOPE")
    encoding=re.match(r"<\?xml\b[^?]*?encoding\s*=\s*(['\"])(.*?)\1",text,re.I)
    need(encoding is None or encoding.group(2).lower()=="utf-8","ENCODING_OUT_OF_SCOPE")
    need(re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b",text,re.I) is None,"XML_DECLARATION_OUT_OF_SCOPE")
    stack=[]; pending={}; envs={}; n=0
    try:
        parser=ET.iterparse(BytesIO(data),events=("start-ns","start","end"))
        for event,value in parser:
            if event=="start-ns":
                prefix,uri=value
                pending[prefix]=uri
            elif event=="start":
                n+=1
                need(n<=500_000 and len(stack)<128,"XML_RESOURCE_BOUND")
                # Use an inherited dict by reference; only copy when entering a scope that declares a binding.
                env=stack[-1] if stack else {"xml":"http://www.w3.org/XML/1998/namespace"}
                if pending:
                    env=env|pending
                    pending={}
                stack.append(env)
                if value.tag in (tag(XBI,"measure"),tag(XBD,"explicitMember")):
                    envs[value]=env
            else:
                stack.pop()
        return parser.root,envs
    except (ET.ParseError,LookupError) as e:
        raise EvidenceRejected("MALFORMED_XML") from e

def qexpand(el, raw, envs):
    m=QNAME.fullmatch(raw)
    need(m is not None,"UNSUPPORTED_LEXICAL_QNAME")
    prefix,name=m.groups()
    namespace=envs[el].get(prefix)
    need(bool(namespace),"UNBOUND_QNAME")
    return namespace,name

def uniq(root, name, identifier):
    matches=[e for e in root if e.tag==tag(XBI,name) and e.get("id")==identifier]
    need(len(matches)==1, f"{name.upper()}_MISSING_OR_DUPLICATE")
    return matches[0]

def child_tags(el, names):
    return [e.tag for e in el]==[tag(XBI,n) for n in names]

def context_parts(ctx):
    """(entity, period, 차원 요소, 모양). DART는 2023년 이후 작성기에서 차원을 scenario가 아니라
    entity/segment에 넣는다. 둘 중 정확히 한 모양만 받고 섞인 것은 거절한다."""
    if child_tags(ctx,["entity","period","scenario"]) and child_tags(ctx[0],["identifier"]):
        return ctx[0],ctx[1],ctx[2],"scenario"
    if child_tags(ctx,["entity","period"]) and child_tags(ctx[0],["identifier","segment"]):
        return ctx[0],ctx[1],ctx[0][1],"segment"
    return None

def supports(concept):
    x=re.fullmatch(r"\{([^}]+)\}([A-Za-z_][A-Za-z0-9_.-]*)",concept)
    if not x:
        return False
    ns,name=x.groups()
    return (name=="Revenue" and IFRS.fullmatch(ns) is not None) or (name=="OperatingIncomeLoss" and DART.fullmatch(ns) is not None)

def verify_monetary_fact(data:bytes, p:FactPin)->VerifiedFact:
    """Validation only. Pins must be taken from independently verified immutable provenance."""
    need(type(data) is bytes and len(data)<=30_000_000,"INSTANCE_SIZE_OR_TYPE")
    need(isinstance(p,FactPin) and all(type(x) is str for x in (p.instance_sha256,p.entity,p.start,p.end,p.scope,p.concept,p.context_id,p.unit_id,p.decimals)), "PIN_SYNTAX")
    need(HEX.fullmatch(p.instance_sha256) is not None and sha256(data).hexdigest()==p.instance_sha256,"INSTANCE_HASH_MISMATCH")
    need(CORP.fullmatch(p.entity) is not None and exact_date(p.start) and exact_date(p.end) and p.start<=p.end,"PIN_SYNTAX")
    need(p.scope in SCOPES and REF.fullmatch(p.context_id) is not None and REF.fullmatch(p.unit_id) is not None,"PIN_SYNTAX")
    need(type(p.amount_won) is int and MIN_I64<=p.amount_won<=MAX_I64 and PREC.fullmatch(p.decimals) is not None,"PIN_SYNTAX")
    need(supports(p.concept),"ACCOUNT_OUT_OF_SCOPE")
    root,envs=parse_scoped(data)
    need(root.tag==tag(XBI,"xbrl"),"NOT_PLAIN_XBRL")
    ctx=uniq(root,"context",p.context_id)
    unit=uniq(root,"unit",p.unit_id)
    parts=context_parts(ctx)
    need(parts is not None and set(ctx.attrib)=={"id"},"CONTEXT_SHAPE_OUT_OF_SCOPE")
    entity,period,scenario,shape=parts
    need(not (entity.attrib or period.attrib or scenario.attrib),"CONTEXT_SHAPE_OUT_OF_SCOPE")
    ident=entity[0]
    need(ident.attrib=={"scheme":DART_CIK} and not len(ident) and txt(ident)==p.entity,"ENTITY_MISMATCH")
    need(child_tags(period,["startDate","endDate"]) and not any(c.attrib or len(c) for c in period),"PERIOD_OUT_OF_SCOPE")
    need((txt(period[0]),txt(period[1]))==(p.start,p.end),"PERIOD_MISMATCH")
    need(len(scenario)==1 and scenario[0].tag==tag(XBD,"explicitMember"),"SCOPE_OUT_OF_SCOPE")
    member=scenario[0]
    need(set(member.attrib)=={"dimension"} and not len(member),"SCOPE_OUT_OF_SCOPE")
    dimension_ns,axis=qexpand(member,member.attrib["dimension"],envs)
    member_ns,scope=qexpand(member,txt(member),envs)
    need(dimension_ns==member_ns and IFRS.fullmatch(dimension_ns) is not None and axis=="ConsolidatedAndSeparateFinancialStatementsAxis" and scope==SCOPES[p.scope],"SCOPE_MISMATCH")
    need(set(unit.attrib)=={"id"} and child_tags(unit,["measure"]) and not txt(unit),"UNIT_NOT_SINGLE_MEASURE")
    measure=unit[0]
    need(not measure.attrib and not len(measure) and not (measure.tail or "").strip(XML_SPACE),"UNIT_NOT_SINGLE_MEASURE")
    need(qexpand(measure,txt(measure),envs)==(ISO4217,"KRW"),"UNIT_NOT_EXACT_ISO_KRW")
    matches=[e for e in root if e.tag==p.concept and e.get("contextRef")==p.context_id]
    need(len(matches)==1,"FACT_MISSING_OR_DUPLICATE")
    f=matches[0]
    need(tag(XSI,"nil") not in f.attrib,"NIL_OR_UNSUPPORTED_FACT")
    need(set(f.attrib)<= {"id","contextRef","unitRef","decimals"} and not len(f),"NIL_OR_UNSUPPORTED_FACT")
    need(f.get("unitRef")==p.unit_id,"UNIT_REFERENCE_MISMATCH")
    need(f.get("decimals")==p.decimals,"DECIMALS_MISMATCH")
    lexical=txt(f)
    need(DEC.fullmatch(lexical) is not None,"NONCANONICAL_NUMERIC_SYNTAX")
    amount=Decimal(lexical)
    need(amount==amount.to_integral_value(),"FRACTIONAL_WON_OUT_OF_SCOPE")
    need(MIN_I64<=amount<=MAX_I64,"INT64_OVERFLOW")
    need(amount==p.amount_won,"VALUE_MISMATCH")
    return VerifiedFact(p,tag(ISO4217,"KRW"),lexical,amount,POLICY if shape=="scenario" else POLICY_SEGMENT)
