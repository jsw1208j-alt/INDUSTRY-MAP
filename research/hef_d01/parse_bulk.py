"""HEF-D01 DART 재무정보 일괄다운로드 파서 (L1: 원본 행 보존).

입력: DART 일괄다운로드 ZIP (BS·PL·CF; CE는 원본 셀만 보존)
출력: 값 단위 long 형식 Parquet. 원본 문자열(raw_value)과 변환값(value)을 함께 둔다.

원칙
- 원본 문자열을 고치지 않는다. 숫자 변환 실패는 parse_status 로 남기고 값은 null.
- 결측을 0으로 바꾸지 않는다. 빈 칸은 value=null, parse_status='EMPTY'.
- 연결/별도는 멤버 파일명과 '재무제표종류' 문자열 두 곳에서 읽고, 서로 다르면 SCOPE_CONFLICT.
- 금융업 변형(은행·보험·증권·금융기타)은 industry_variant 로 구분한다.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass

PARSER_VERSION = "hef-d01-bulk-0.1.0"

ID_COLS = ["재무제표종류", "종목코드", "회사명", "시장구분", "업종", "업종명",
           "결산월", "결산기준일", "보고서종류", "통화", "항목코드", "항목명"]
VARIANTS = ("금융기타", "보험", "은행", "증권")
NUM_RE = re.compile(r"^\(?-?[\d,]+(\.\d+)?\)?$")


def member_name(info: zipfile.ZipInfo) -> str:
    """ZIP 멤버 이름은 CP949 바이트가 cp437로 해석돼 들어온다."""
    if info.flag_bits & 0x800:  # UTF-8 플래그
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def parse_member_name(name: str) -> dict:
    stem = name.rsplit(".", 1)[0]
    parts = stem.split("_")
    scope_m = "CFS" if "연결" in parts else "OFS"
    variant = next((v for v in VARIANTS if v in parts), "일반")
    return {"member_scope": scope_m, "industry_variant": variant,
            "member_gen_date": parts[-1] if parts[-1].isdigit() else None}


def scope_from_kind(kind: str) -> str | None:
    if "연결" in kind:
        return "CFS"
    if "별도" in kind or "개별" in kind:
        return "OFS"
    return None


def parse_number(s: str):
    """('1,234' → 1234), ('(1,234)' → -1234), ('-1,234' → -1234). 실패 시 (None, status)."""
    t = s.strip()
    if t == "":
        return None, "EMPTY"
    if t in ("-", "−"):
        return None, "DASH"
    if not NUM_RE.match(t):
        return None, "NOT_NUMERIC"
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").replace(",", "")
    try:
        v = float(t) if "." in t else int(t)
    except ValueError:
        return None, "NOT_NUMERIC"
    if neg:
        v = -v
    return v, "OK"


@dataclass
class MemberResult:
    rows: list
    quarantine: list
    header: list
    value_cols: list
    n_lines: int
    decode_errors: int


def parse_member(raw: bytes, meta: dict) -> MemberResult:
    text = raw.decode("cp949", errors="replace")
    decode_errors = text.count("�")
    lines = text.splitlines()
    header = lines[0].split("\t") if lines else []
    # 헤더의 빈 칸 열은 버리지 않고 위치를 기록한다 (값 열 이름이 비면 '_col<i>').
    idx = {h: i for i, h in enumerate(header) if h in ID_COLS}
    missing = [c for c in ID_COLS if c not in idx]
    first_val = (idx["항목명"] + 1) if "항목명" in idx else len(header)
    value_cols = [(i, (header[i].strip() or f"_col{i}")) for i in range(first_val, len(header))]
    rows, quarantine = [], []
    for ln, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cells = line.split("\t")
        if missing:
            quarantine.append({**meta, "line_no": ln, "reason": "HEADER_MISSING:" + ",".join(missing),
                               "raw_line": line[:2000]})
            continue
        if len(cells) < first_val:
            quarantine.append({**meta, "line_no": ln, "reason": "SHORT_ROW", "raw_line": line[:2000]})
            continue
        base = {c: cells[idx[c]].strip() for c in ID_COLS}
        kind_scope = scope_from_kind(base["재무제표종류"])
        scope_status = "OK"
        if kind_scope and kind_scope != meta["member_scope"]:
            scope_status = "SCOPE_CONFLICT"
        stock = base["종목코드"].strip("[]")
        for ci, cname in value_cols:
            rawv = cells[ci] if ci < len(cells) else ""
            v, st = parse_number(rawv)
            if st == "EMPTY":
                continue  # 빈 칸은 행을 만들지 않는다 (결측 = 행 없음, 0 아님)
            rows.append({
                **meta,
                "line_no": ln,
                "fs_kind_raw": base["재무제표종류"],
                "scope": meta["member_scope"],
                "scope_status": scope_status,
                "stock_code": stock,
                "corp_name": base["회사명"],
                "market": base["시장구분"],
                "ind_code": base["업종"],
                "ind_name": base["업종명"],
                "fy_end_month": base["결산월"],
                "period_end": base["결산기준일"],
                "report_type": base["보고서종류"],
                "currency": base["통화"],
                "item_code": base["항목코드"],
                "item_name": base["항목명"].strip(),
                "col_name": cname,
                "raw_value": rawv,
                "value": float(v) if v is not None else None,
                "parse_status": st,
            })
    return MemberResult(rows, quarantine, header, [c for _, c in value_cols], len(lines), decode_errors)


def parse_zip(path: str, statement: str):
    """한 ZIP 전체를 파싱. CE(자본변동표)는 열 구조가 달라 원본 줄만 격리 보존한다."""
    data = open(path, "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    z = zipfile.ZipFile(io.BytesIO(data))
    out_rows, out_q, members = [], [], []
    for info in z.infolist():
        name = member_name(info)
        meta = {"src_zip": path.rsplit("/", 1)[-1], "src_sha256": sha, "member": name,
                "parser_version": PARSER_VERSION, **parse_member_name(name)}
        raw = z.read(info)
        if statement == "CE":
            txt = raw.decode("cp949", errors="replace")
            members.append({"member": name, "lines": txt.count("\n"), "header": txt.split("\n", 1)[0][:300],
                            "status": "RAW_ONLY_CE"})
            continue
        r = parse_member(raw, meta)
        out_rows += r.rows
        out_q += r.quarantine
        members.append({"member": name, "lines": r.n_lines, "values": len(r.rows),
                        "quarantine": len(r.quarantine), "decode_errors": r.decode_errors,
                        "header": "\t".join(r.header), "value_cols": "|".join(r.value_cols),
                        "status": "OK"})
    return sha, out_rows, out_q, members
