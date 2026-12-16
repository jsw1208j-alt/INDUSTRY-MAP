"""DB-024 후속: 법인 단위 '상장 시장' 시점 근거 원장 (DATED_DOCUMENT, DART XBRL DEI).

무엇을 증명하나
- 각 정기보고서 XBRL 의 문서 정보(dart-gcd)에는 법인 고유번호(EntityCentralIndexKey)와 국내 상장 시장(DomesticExchange)이 있다.
  이 값은 제출 당시 제출인이 적은 것이고, 공시 접수일(rcept_dt)에 공개됐다. 따라서 '그 법인이 그 날 어느 시장 상장법인이었는가'의
  날짜 있는 근거다. known_at = 접수일(공시 조회의 filed_date 와 같은 규칙: known_at < t 여야 쓴다).
- 증명하지 않는 것: 종목코드. XBRL 에는 종목코드가 없다. 그래서 이 원장은 security_link(법인-증권 연결)를 만들지 않고,
  법인의 상장 상태만 따로 둔다(법인·증권·종목코드 분리 원칙).

읽는 범위 (개인정보 보호)
- XBRL 에는 담당자 이름·전화·이메일 같은 개인 연락처 태그가 있다. 이 모듈은 아래 TAGS 목록의 태그만 정규식으로 읽고,
  그 밖의 태그 값은 읽지도 저장하지도 않는다. 원장에는 법인 고유번호·시장 구분·공시 번호·날짜·파일 지문만 남는다.

시장 구분 (market_class)
- KOSPI: 유가증권시장상장법인 / Listed Company on KRX Stock Market
- KOSDAQ: 코스닥시장상장법인 / Listed Company on KOSDAQ
- KONEX: 코넥스시장상장법인
- OTHER: 기타법인·비상장 등 상장 아님
- UNKNOWN: 태그 없음·알 수 없는 값·국문과 영문이 서로 다름 → 상장 판단에 쓰지 않음
상장(listed)으로 보는 것은 KOSPI·KOSDAQ 뿐이다(KRX 상장 구간 자료 krx_listing_intervals 와 같은 범위).

거절(reject) 사유: 고유번호 불일치(XBRL 과 접수 색인), 접수번호 앞 8자리와 접수일 불일치, 파일 지문 불일치, XBRL 파일 없음.
"""
import csv
import re

LEDGER_COLS = ["corp_code", "market_class", "known_at", "observed_period_end", "rcept_no", "report_kind",
               "evidence_type", "evidence_ref", "evidence_sha256", "exchange_ko", "exchange_en", "reject_reason"]
EVIDENCE_TYPE = "DATED_DOCUMENT_XBRL_DEI"
LISTED_CLASSES = ("KOSPI", "KOSDAQ")
TAGS = ("DomesticExchange", "EntityCentralIndexKey")
CLASSES = ("KOSPI", "KOSDAQ", "KONEX", "OTHER", "UNKNOWN")
VERSION = "entity-listing-0.1.0-pilot"
# 시점 t 에 쓸 수 있는 가장 최근 관찰의 최대 나이(일). 정기보고서 간격(반기·사업보고서 사이 최대 약 7~9개월)과
# 제출 지연을 덮도록 400일로 둔다. 이보다 오래된 관찰만 있으면 그 시점 상장 근거가 없는 것으로 본다(소급 금지).
MAX_AGE_DAYS = 400

_KO = {"유가증권시장상장법인": "KOSPI", "코스닥시장상장법인": "KOSDAQ", "코넥스시장상장법인": "KONEX", "기타법인": "OTHER"}


def classify_en(s: str) -> str:
    t = (s or "").strip().lower()
    if not t:
        return "UNKNOWN"
    if "kosdaq" in t:
        return "KOSDAQ"
    if "konex" in t:
        return "KONEX"
    if "krx stock market" in t or "kospi" in t or "securities market" in t:
        return "KOSPI"
    if "other" in t or "unlisted" in t or "non-listed" in t or t in ("n/a", "none"):
        return "OTHER"
    return "UNKNOWN"


def classify_ko(s: str) -> str:
    t = re.sub(r"\s+", "", s or "")
    if not t:
        return "UNKNOWN"
    for k, v in _KO.items():
        if k in t:
            return v
    if "비상장" in t or "해당사항없음" in t:
        return "OTHER"
    return "UNKNOWN"


def market_class(ko: str, en: str) -> str:
    a, b = classify_ko(ko), classify_en(en)
    if a != "UNKNOWN" and b != "UNKNOWN" and a != b:
        return "UNKNOWN"   # 국문·영문 불일치 → 판단 보류
    return a if a != "UNKNOWN" else b


def parse_dei(xbrl_text: str) -> dict:
    """대상 태그(TAGS)만 읽는다. 언어별 값을 돌려준다. 값이 여럿이면 서로 다를 때 모두 남겨 불일치로 처리한다."""
    out = {}
    for tag in TAGS:
        vals = {}
        for m in re.finditer(r"<dart-gcd:%s\b([^>]*)>(.*?)</dart-gcd:%s>" % (tag, tag), xbrl_text, re.S):
            lang = re.search(r'xml:lang="([^"]+)"', m.group(1))
            key = lang.group(1).lower()[:2] if lang else "xx"
            v = re.sub(r"\s+", " ", m.group(2)).strip()
            vals.setdefault(key, set()).add(v)
        out[tag] = vals
    return out


def observation(corp_code: str, rcept_no: str, rcept_dt: str, period_end: str, report_kind: str,
                evidence_ref: str, evidence_sha256: str, dei: dict | None, sha_ok: bool = True) -> dict:
    """접수 하나 → 원장 한 행. dei 가 None 이면 XBRL 파일 없음."""
    kd = f"{rcept_dt[:4]}-{rcept_dt[4:6]}-{rcept_dt[6:8]}" if re.fullmatch(r"\d{8}", rcept_dt or "") else ""
    row = {"corp_code": corp_code, "market_class": "UNKNOWN", "known_at": kd, "observed_period_end": period_end or "",
           "rcept_no": rcept_no, "report_kind": report_kind or "", "evidence_type": EVIDENCE_TYPE,
           "evidence_ref": evidence_ref, "evidence_sha256": evidence_sha256, "exchange_ko": "", "exchange_en": "",
           "reject_reason": ""}
    reasons = []
    if not kd:
        reasons.append("NO_RECEIPT_DATE")
    elif not (rcept_no or "").startswith(rcept_dt):
        reasons.append("RECEIPT_DATE_MISMATCH")
    if not sha_ok:
        reasons.append("FILE_SHA_MISMATCH")
    if dei is None:
        reasons.append("NO_XBRL_INSTANCE")
    else:
        ciks = set().union(*dei.get("EntityCentralIndexKey", {}).values()) if dei.get("EntityCentralIndexKey") else set()
        if ciks != {corp_code}:
            reasons.append("CORP_CODE_MISMATCH" if ciks else "NO_CORP_CODE_IN_XBRL")
        ex = dei.get("DomesticExchange", {})
        ko = sorted(ex.get("ko", set()))
        en = sorted(ex.get("en", set()))
        row["exchange_ko"] = "|".join(ko)
        row["exchange_en"] = "|".join(en)
        if len(ko) > 1 or len(en) > 1:
            row["market_class"] = "UNKNOWN"
        else:
            row["market_class"] = market_class(ko[0] if ko else "", en[0] if en else "")
    if reasons:
        row["reject_reason"] = "|".join(reasons)
        row["market_class"] = "UNKNOWN"
    return row


def write_ledger(rows, path: str) -> int:
    rows = sorted(rows, key=lambda r: (r["corp_code"], r["known_at"], r["rcept_no"]))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LEDGER_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def load_for_store(path: str):
    """저장소 적재용. 원장 행을 다시 검사해 형식이 어긋난 행은 거절 사유를 붙인다(원장 파일은 바꾸지 않음).
    반환: (행 목록, 적재 때 새로 거절한 행 수)."""
    rows, extra = [], 0
    for r in read_ledger(path):
        r = {c: (r.get(c) or "") for c in LEDGER_COLS}
        why = []
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["known_at"]):
            why.append("BAD_KNOWN_AT")
        elif not re.fullmatch(r"\d{14}", r["rcept_no"]) or r["rcept_no"][:8] != r["known_at"].replace("-", ""):
            why.append("RECEIPT_DATE_MISMATCH")
        if not re.fullmatch(r"\d{8}", r["corp_code"]):
            why.append("BAD_CORP_CODE")
        if r["market_class"] not in CLASSES:
            why.append("BAD_MARKET_CLASS")
        if r["evidence_type"] != EVIDENCE_TYPE:
            why.append("BAD_EVIDENCE_TYPE")
        if why and not r["reject_reason"]:
            extra += 1
        if why:
            r["reject_reason"] = "|".join([x for x in r["reject_reason"].split("|") if x] + why)
            r["market_class"] = "UNKNOWN"
        rows.append(r)
    return rows, extra


def read_ledger(path: str) -> list:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        missing = [c for c in LEDGER_COLS if c not in r]
        if missing:
            raise ValueError(f"entity listing ledger missing columns {missing}")
    return rows
