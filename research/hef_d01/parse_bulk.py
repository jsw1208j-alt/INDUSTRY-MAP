"""HEF-D01 DART 재무정보 일괄다운로드 파서 v0.2 (L1: 원본 행·위치 보존).

출력 세 가지 (모두 원천파일 sha256으로 연결)
- rows      : 원본 줄 전체 (member, line_no, raw_line) — 잘라내지 않음
- values    : 값 단위 long 형식 (line_no, col_index, header_raw, role, raw_value, value_int)
- quarantine: 자동 처리하지 않은 값·줄과 사유 (원본 줄 전체 포함)

원칙
- 원본 문자열을 고치지 않는다. 숫자는 정수(Int64)로 저장한다 (float 금지).
- 빈 칸은 값 행을 만들지 않는다 (결측 ≠ 0). 빈 칸 위치는 rows.raw_line 으로 복원 가능.
- 등록되지 않은 헤더(스키마)는 자동 정상 처리하지 않고 격리한다.
- 헤더가 잘못 붙은 알려진 변형은 근거를 남겨 명시적으로만 처리한다.
- 자본변동표(CE)는 전용 파서 전까지 RAW_ONLY — 완료(DONE)로 보지 않는다.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile

PARSER_VERSION = "hef-d01-bulk-0.2.0"
SCHEMA_VERSION = "l1-v2"

ID_COLS = ["재무제표종류", "종목코드", "회사명", "시장구분", "업종", "업종명",
           "결산월", "결산기준일", "보고서종류", "통화", "항목코드", "항목명"]
VARIANTS = ("금융기타", "보험", "은행", "증권")
INT_RE = re.compile(r"^\(?-?\d{1,3}(,\d{3})*\)?$|^\(?-?\d+\)?$")
DEC_RE = re.compile(r"^\(?-?[\d,]+\.\d+\)?$")
MAGNITUDE_SUSPECT = 2 * 10**15  # 2,000조원. 국내 최대 금융지주 자산(약 750조)의 2배 이상

# 헤더 이름(공백 정규화) → 역할. 분기 표기(1분기/반기/3분기)는 Q로 치환해 등록한다.
ROLE_MAP = {
    "BS": {"당기 Q말": "cur_balance", "전기말": "prev_fy_balance", "전전기말": "prev2_fy_balance",
           "당기": "cur_balance", "전기": "prev_fy_balance", "전전기": "prev2_fy_balance"},
    "PL": {"당기 Q 3개월": "cur_3m", "당기 Q 누적": "cur_cum", "전기 Q 3개월": "prev_3m",
           "전기 Q 누적": "prev_cum", "당기": "cur_cum", "전기": "prev_annual", "전전기": "prev2_annual"},
    "CF": {"당기 Q": "cur_cum", "전기 Q": "prev_cum",
           "당기": "cur_cum", "전기": "prev_annual", "전전기": "prev2_annual"},
}
# 알려진 헤더 오표기: 손익·현금흐름 파일에 재무상태표식 '당기 Q말' 헤더가 붙은 경우 (2026 3Q 금융업 변형 등).
# 근거: Gate 2 대조에서 '당기 3분기말' 값이 fshist 누적값(v2)과 일치. 나머지 열은 근거가 없어 격리한다.
MISLABEL_OVERRIDE = {"PL": {"당기 Q말": "cur_cum"}, "CF": {"당기 Q말": "cur_cum"}}
MISLABEL_EVIDENCE = "HEADER_MISLABEL: '당기 Q말' 헤더를 누적값으로 처리 (Gate2 fshist 누적값 대조 근거)"
Q_RE = re.compile(r"(1분기|반기|3분기)")


def norm_header(h: str) -> str:
    h = re.sub(r"\s+", " ", h.strip())
    h = re.sub(r"(당기|전기)(1분기|반기|3분기)", r"\1 \2", h)  # '당기3분기' → '당기 3분기'
    return Q_RE.sub("Q", h)


def member_name(info: zipfile.ZipInfo) -> str:
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def parse_member_name(name: str) -> dict:
    parts = name.rsplit(".", 1)[0].split("_")
    return {"member_scope": "CFS" if "연결" in parts else "OFS",
            "industry_variant": next((v for v in VARIANTS if v in parts), "일반")}


def scope_from_kind(kind: str):
    if "연결" in kind:
        return "CFS"
    if "별도" in kind or "개별" in kind:
        return "OFS"
    return None


def parse_number(s: str):
    """정수로 변환. 반환 (int|None, status). 소수는 원문만 보존(DECIMAL)."""
    t = s.strip()
    if t == "":
        return None, "EMPTY"
    if t in ("-", "−"):
        return None, "DASH"
    if INT_RE.match(t):
        neg = t.startswith("(") and t.endswith(")")
        v = int(t.strip("()").replace(",", ""))
        return (-v if neg else v), "OK"
    if DEC_RE.match(t):
        return None, "DECIMAL"
    return None, "NOT_NUMERIC"


def assign_roles(statement: str, header: list, first_val: int):
    """값 열의 역할을 정한다. 반환 (cols, schema_status). cols: [(index, header_raw, role|None)]."""
    roles = ROLE_MAP[statement]
    cols, unknown, mislabel = [], [], False
    named = [(i, header[i]) for i in range(first_val, len(header)) if header[i].strip()]
    names = [norm_header(h) for _, h in named]
    is_mislabel = any(n.endswith("말") for n in names) and statement in MISLABEL_OVERRIDE
    for i in range(first_val, len(header)):
        raw = header[i]
        if not raw.strip():
            cols.append((i, raw, None))  # 이름 없는 열: 값이 나오면 격리
            continue
        n = norm_header(raw)
        if is_mislabel:
            role = MISLABEL_OVERRIDE[statement].get(n)
            mislabel = True
            cols.append((i, raw, role or "UNVERIFIED"))
            continue
        role = roles.get(n)
        if role is None:
            unknown.append(raw)
        cols.append((i, raw, role))
    if unknown:
        return cols, "UNKNOWN_SCHEMA:" + "|".join(unknown)
    return cols, ("HEADER_MISLABEL" if mislabel else "OK")


def parse_member(raw: bytes, meta: dict, statement: str) -> dict:
    text = raw.decode("cp949", errors="replace")
    lines = text.splitlines()
    out = {"rows": [], "values": [], "quarantine": [], "decode_errors": text.count("�"),
           "n_lines": len(lines), "header": lines[0] if lines else ""}
    header = lines[0].split("\t") if lines else []
    idx = {h: i for i, h in enumerate(header) if h in ID_COLS}
    missing = [c for c in ID_COLS if c not in idx]
    first_val = (idx["항목명"] + 1) if "항목명" in idx else len(header)
    if missing:
        status = "UNKNOWN_SCHEMA:missing_id:" + ",".join(missing)
        cols = []
    else:
        cols, status = assign_roles(statement, header, first_val)
    out["schema_status"] = status
    q = out["quarantine"]
    for ln, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        out["rows"].append({**meta, "line_no": ln, "raw_line": line})
        if status.startswith("UNKNOWN_SCHEMA"):
            q.append({**meta, "line_no": ln, "col_index": -1, "reason": status, "raw_value": "", "raw_line": line})
            continue
        cells = line.split("\t")
        if len(cells) < first_val:
            q.append({**meta, "line_no": ln, "col_index": -1, "reason": "SHORT_ROW", "raw_value": "", "raw_line": line})
            continue
        base = {c: cells[idx[c]].strip() for c in ID_COLS}
        kind_scope = scope_from_kind(base["재무제표종류"])
        scope_ok = not (kind_scope and kind_scope != meta["member_scope"])
        for ci, hraw, role in cols:
            rawv = cells[ci] if ci < len(cells) else ""
            v, st = parse_number(rawv)
            if st == "EMPTY":
                continue
            reason = None
            if role is None:
                reason = "VALUE_IN_UNNAMED_COLUMN"
            elif role == "UNVERIFIED":
                reason = "HEADER_MISLABEL_UNVERIFIED_COLUMN"
            elif not scope_ok:
                reason = "SCOPE_CONFLICT"
            elif st != "OK":
                reason = "VALUE_" + st
            if reason:
                q.append({**meta, "line_no": ln, "col_index": ci, "reason": reason, "raw_value": rawv, "raw_line": line})
                continue
            flags = []
            if status == "HEADER_MISLABEL":
                flags.append("HEADER_OVERRIDE")
            if abs(v) >= MAGNITUDE_SUSPECT:
                flags.append("MAGNITUDE_SUSPECT")
            out["values"].append({
                **meta, "line_no": ln, "col_index": ci, "header_raw": hraw, "role": role,
                "fs_kind_raw": base["재무제표종류"], "scope": meta["member_scope"],
                "stock_code": base["종목코드"].strip("[]"), "corp_name": base["회사명"], "market": base["시장구분"],
                "ind_code": base["업종"], "ind_name": base["업종명"], "fy_end_month": base["결산월"],
                "period_end": base["결산기준일"], "report_type": base["보고서종류"], "currency": base["통화"],
                "item_code": base["항목코드"], "item_name": base["항목명"].strip(),
                "raw_value": rawv, "value_int": v, "flags": "|".join(flags),
            })
    return out


def parse_zip(data: bytes, file_name: str, statement: str) -> dict:
    sha = hashlib.sha256(data).hexdigest()
    z = zipfile.ZipFile(io.BytesIO(data))
    res = {"sha256": sha, "rows": [], "values": [], "quarantine": [], "members": []}
    for info in z.infolist():
        name = member_name(info)
        meta = {"src_zip": file_name, "src_sha256": sha, "member": name, "parser_version": PARSER_VERSION,
                **parse_member_name(name)}
        raw = z.read(info)
        if statement == "CE":
            text = raw.decode("cp949", errors="replace")
            for ln, line in enumerate(text.splitlines()[1:], start=2):
                if line.strip():
                    res["rows"].append({**meta, "line_no": ln, "raw_line": line})
            res["members"].append({"member": name, "schema_status": "RAW_ONLY_CE", "values": 0, "quarantine": 0})
            continue
        r = parse_member(raw, meta, statement)
        res["rows"] += r["rows"]
        res["values"] += r["values"]
        res["quarantine"] += r["quarantine"]
        res["members"].append({"member": name, "schema_status": r["schema_status"], "values": len(r["values"]),
                               "quarantine": len(r["quarantine"]), "decode_errors": r["decode_errors"],
                               "header": r["header"]})
    st = [m["schema_status"] for m in res["members"]]
    if statement == "CE":
        res["file_status"] = "RAW_ONLY"
    elif any(s.startswith("UNKNOWN_SCHEMA") for s in st):
        res["file_status"] = "PARTIAL"
    else:
        res["file_status"] = "PARSED"
    return res
