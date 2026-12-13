"""판 판정·대조 공통 규칙 (HEF-D01 Gate 5-A 보완, 감사 G4-A01~A07).

build_store.py · compare_old_new.py · gate4_metrics.py 가 모두 이 모듈만 쓴다 (규칙 한 곳).
"""
from __future__ import annotations

import re
from datetime import datetime

from filing_evidence import PUBLICATION_EVIDENCE

# ---------- 공시 제목 분류 (G4-A03) ----------
KIND_RE = re.compile(r"^(?P<prefix>(\[[^\]]+\])*)\s*(?P<kind>사업보고서|반기보고서|분기보고서)\s*\((?P<y>\d{4})\.(?P<m>\d{2})\)")
CONTENT_AMEND = "기재정정"          # 본문(재무 수치 포함 가능) 정정
ATTACH_AMEND = ("첨부정정", "첨부추가")  # 첨부서류 정정·추가 (재무제표 본문 수치 변경 아님으로 간주하되 기록)
KNOWN_TAGS = frozenset((CONTENT_AMEND,) + ATTACH_AMEND)  # G5-AUDIT A01: 이 밖의 태그는 정정 여부를 알 수 없다 → 격리(U)
REPORT_CODE = {"11013": ("분기보고서", "03"), "11012": ("반기보고서", "06"), "11014": ("분기보고서", "09"),
               "11011": ("사업보고서", "12")}


def classify_title(title: str):
    """제목 → (보고서종류, 'YYYY.MM', 정정유형 목록) 또는 None (정기보고서 아님, 예: 제출기한연장신고서)."""
    m = KIND_RE.match(title.strip())
    if not m:
        return None
    tags = re.findall(r"\[([^\]]+)\]", m.group("prefix") or "")
    # Do not silently discard trailing annotations. Unknown annotations
    # are deliberately classified as unknown, never as original filings.
    suffix = title.strip()[m.end():].strip()
    if suffix:
        trailing = re.findall(r"\[([^\]]+)\]", suffix)
        tags.extend(trailing)
        if re.sub(r"\[[^\]]+\]", "", suffix).strip():
            tags.append("UNCLASSIFIED_TITLE_SUFFIX")
    return m.group("kind"), f"{m.group('y')}.{m.group('m')}", tags


def period_filings(filings, year: str, reprt_code: str):
    """filings: [[rcept_no, YYYYMMDD, title], ...] → 해당 기간 정기보고서 목록 (분류 포함, 접수일·번호 순)."""
    kind, mm = REPORT_CODE[reprt_code]
    out = []
    for rc, d, t in filings:
        c = classify_title(t)
        if c and c[0] == kind and c[1] == f"{year}.{mm}":
            out.append({"rcept_no": rc, "date": d, "title": t, "tags": c[2]})
    return sorted(out, key=lambda f: (f["date"], f["rcept_no"]))


def valid_yyyymmdd(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{8}", value) is None:
        return False
    try:
        datetime.strptime(value, "%Y%m%d")
    except ValueError:
        return False
    return True


def date_supported(receipt, filed_date):
    if not isinstance(receipt, str) or re.fullmatch(r"[0-9]{14}", receipt) is None:
        return False
    if not valid_yyyymmdd(receipt[:8]) or not valid_yyyymmdd(filed_date):
        return False
    return (receipt[:8] == filed_date or
            (receipt in PUBLICATION_EVIDENCE and PUBLICATION_EVIDENCE[receipt][0] == filed_date))


def _grade(rcept_no: str, pf):
    """공시 목록 pf(이미 해당 기간·정렬) 만 보고 판 등급을 정한다."""
    if any(f["rcept_no"] == rcept_no and not date_supported(rcept_no, f["date"]) for f in pf):
        return {"grade": "U", "available_at": None, "original_rcept_no": None, "amend_tags": "",
                "reason": "RECEIPT_DATE_CONFLICT"}
    pf = [f for f in pf if date_supported(f["rcept_no"], f["date"])]
    originals = [f for f in pf if not f["tags"]]
    if not pf:
        return {"grade": "U", "available_at": None, "original_rcept_no": None, "amend_tags": "", "reason": "NO_FILING_FOR_PERIOD"}
    unknown = sorted({t for f in pf for t in f["tags"] if t not in KNOWN_TAGS})
    if unknown:  # 미확인 태그는 정정으로도, 무관으로도 보지 않는다. 그 기간 전체를 확인 불가로 격리하고 사유를 남긴다.
        return {"grade": "U", "available_at": None, "original_rcept_no": None, "amend_tags": "|".join(unknown),
                "reason": "UNKNOWN_AMEND_TAG"}
    if len(originals) != 1:
        return {"grade": "U", "available_at": None, "original_rcept_no": None,
                "amend_tags": "|".join(sorted({t for f in pf for t in f["tags"]})),
                "reason": "NO_ORIGINAL_IN_HISTORY" if not originals else "MULTIPLE_ORIGINALS"}
    orig = originals[0]
    amends = [f for f in pf if f["tags"]]
    if any(f["date"] < orig["date"] for f in amends):
        return {"grade": "U", "available_at": None, "original_rcept_no": orig["rcept_no"], "amend_tags": "",
                "reason": "AMENDMENT_BEFORE_ORIGINAL"}
    tags = "|".join(sorted({t for f in amends for t in f["tags"]}))
    if rcept_no == orig["rcept_no"] and any(f["date"] == orig["date"] and CONTENT_AMEND in f["tags"] for f in amends):
        # 같은 날 정정: 일 단위 as-of(available_at < t) 에서는 원본 값이 쓰일 구간이 없다. 원본 등급을 주지 않는다 (G5 증거: 058630·084870).
        return {"grade": "U", "available_at": None, "original_rcept_no": orig["rcept_no"], "amend_tags": tags,
                "reason": "SAME_DAY_AMENDMENT"}
    if rcept_no == orig["rcept_no"]:
        return {"grade": "A2R" if amends else "A2", "available_at": orig["date"], "original_rcept_no": orig["rcept_no"],
                "amend_tags": tags, "reason": None}
    for f in amends:
        if f["rcept_no"] == rcept_no:
            return {"grade": "B", "available_at": f["date"], "original_rcept_no": orig["rcept_no"], "amend_tags": tags,
                    "reason": None}
    return {"grade": "U", "available_at": None, "original_rcept_no": orig["rcept_no"], "amend_tags": tags,
            "reason": "RCEPT_NOT_IN_PERIOD_HISTORY"}


def grade_version(rcept_no: str, filings, year: str, reprt_code: str):
    """값이 온 접수번호의 판 등급 — 시점(PIT) 판정 (HEF-D01-G5A-CLOSEOUT-002 의무 2).
    그 값을 낸 공시의 접수일까지(같은 날 포함) 나온 공시만 본다. 그 뒤에 나온 정정·미확인 태그·두 번째 원공시는
    이 값의 등급을 소급해 바꾸지 않는다. 뒤 공시가 값을 바꿨을 수 있는 구간은 value_asof 가 filing 표(filed_date < t)로 시점별로 막는다.
    원본 = 정정 태그 없는 제목. 원본이 정확히 하나가 아니면 이력 불완전/모호 → U.
    A2: 값=원본(그 시점까지 정정 없음) · A2R: 값=원본, 같은 시점까지 정정 있음 · B: 값=정정본 · U: 확인 불가.
    반환 dict(grade, available_at, original_rcept_no, amend_tags, reason)."""
    pf = period_filings(filings, year, reprt_code)
    own = [f for f in pf if f["rcept_no"] == rcept_no]
    cut = own[0]["date"] if own else rcept_no[:8]  # 기간 이력에 없는 접수번호는 접수번호 앞 8자리(접수일)로 자른다 → 어차피 U
    g = _grade(rcept_no, [f for f in pf if f["date"] <= cut])
    if not own and pf and g["reason"] == "NO_FILING_FOR_PERIOD":
        # 기간 이력은 있는데 그 접수번호가 없다 — 사유를 '이력 없음'이 아니라 '접수번호가 이력에 없음'으로 남긴다
        g = dict(g, reason="RCEPT_NOT_IN_PERIOD_HISTORY")
    return g


def grade_version_expost(rcept_no: str, filings, year: str, reprt_code: str):
    """사후(전체 이력) 판 등급 — 감사·QC 기록용. 시점 적격 판정에는 쓰지 않는다."""
    return _grade(rcept_no, period_filings(filings, year, reprt_code))


# ---------- 대조 판정 (G4-A04) ----------
def compare_verdict(old, new_vals, currency: str | None = None):
    """old: 기존 값(int|None), new_vals: 신규 후보 값 목록(중복 제거 전 가능).
    신규 후보가 서로 다른 값 둘 이상이면 하나가 일치해도 EXACT 아님 → MULTI_CANDIDATE."""
    nv = sorted({v for v in (new_vals or []) if v is not None})
    if old is None and not nv:
        return "NONE"
    if not nv:
        return "ONLY_OLD"
    if old is None:
        return "ONLY_NEW"
    if len(nv) > 1:
        return "MULTI_CANDIDATE"
    d = abs(nv[0] - old)
    if d == 0:
        return "EXACT"
    tol = tolerance(currency, old)
    return "NEAR" if tol is not None and d <= tol else "DIFF"


# ---------- 허용오차 (G4-A06) ----------
def tolerance(currency: str | None, ref_value: int | None = None):
    """원화만 반올림 허용오차(100만원 또는 값의 1e-6 중 큰 값). 원화가 아니거나 통화 미확인이면 허용오차 없음(None=정확 일치만)."""
    if currency != "KRW":
        return None
    return max(10**6, abs(ref_value or 0) // 10**6)


# ---------- 통화·단위 (G4-A01) ----------
ALLOWED_CURRENCIES = frozenset(  # 실데이터 관측 6종(KRW USD JPY CNY GBP HKD) + 상장사 보고에 쓰일 수 있는 ISO 4217 주요 통화
    "KRW USD JPY CNY GBP HKD EUR AUD CAD SGD CHF TWD VND IDR THB MYR".split())


def currency_unit(cur: str | None):
    """DART 재무 API·일괄다운로드 금액은 해당 통화의 기본 단위 정수.
    통화가 비었거나 공백·소문자·형식 불량·허용목록 밖이면 미확인 → 격리 (G5-AUDIT A02: 입력을 고쳐 읽지 않는다)."""
    if not isinstance(cur, str) or cur != cur.strip() or cur not in ALLOWED_CURRENCIES:
        return None, "UNCONFIRMED", "CURRENCY_UNCONFIRMED"
    return cur, f"{cur}_base_unit", None
