"""DB-024 / C008-01 / IA009-03: 법인(corp_code)과 상장 증권(stock_code)의 시점별 연결 근거.

원칙
- 법인(재무 사실의 주체) · 상장 증권 · 거래소 종목코드를 구분한다. 재무 사실은 법인(corp_key)에만 붙고 증권마다 복제하지 않는다.
- 연결 한 건 = 근거 한 줄. 효력 구간 [valid_from, valid_to) 과 그 연결이 알려진 날 known_at 을 따로 둔다.
  · CURRENT_SNAPSHOT (현재 상태 조회. 예: M1 company_info.json 의 seen_at)
      발행일이 없는 '지금 상태' 관찰이다. 과거로 소급하지 않는다: valid_from = known_at = 관찰 날짜(KST).
  · DATED_DOCUMENT (발행일이 있는 문서. 예: 상장 공시·KRX 상장 공고·정정 공시)
      known_at = 문서가 처음 공개된 날(public_from). valid_from/valid_to 는 문서가 말하는 효력 구간.
- 구간 경계: valid_from <= t < valid_to (KRX listed_asof 의 start <= t < end 와 같은 반열린 구간).
  알려진 날: known_at < t (공시 조회의 filed_date < t, available_at < t 와 같다).
- 같은 종목코드가 상장폐지 후 재상장(다른 법인 재사용 포함)되면 별개의 상장 구간(episode)이다. 이전상장(전 구간 종료일 = 다음 구간 시작일)은
  같은 구간으로 잇는다. 근거의 효력은 그 근거가 속한 상장 구간을 넘지 못한다(초과 주장 = INTERVAL_CONFLICT).
- 근거 없이 채우지 않는다. 근거 문서 위치(evidence_ref)와 SHA-256 이 없는 행은 거부하고 거부 사유를 남긴다.
- 원장은 추가 전용(append-only)이다. 현재 스냅샷이 덮어써져도 과거 관찰은 원장에 남아 과거 조회가 바뀌지 않는다.

사용 (원장에 현재 스냅샷 관찰을 덧붙이기):
  python security_links.py append-snapshot LEDGER_CSV COMPANY_INFO_JSON
"""
import csv
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

LEDGER_COLS = ["corp_code", "stock_code", "security_role", "valid_from", "valid_to", "known_at", "acquired_at",
               "evidence_type", "evidence_ref", "evidence_sha256"]
ROLES = ("PRIMARY", "SECONDARY")
TYPES = ("CURRENT_SNAPSHOT", "DATED_DOCUMENT")
KST = timezone(timedelta(hours=9))
HOLD_REASONS = ("INTERVAL_CONFLICT", "SECURITY_CLAIMED_BY_MULTIPLE_CORPS", "MULTIPLE_PRIMARY_CANDIDATES")


def _iso_date(s):
    try:
        return date.fromisoformat(s).isoformat() if s and len(s) == 10 else None
    except ValueError:
        return None


def kst_date(seen_at):
    """관찰 시각(오프셋 포함 ISO 8601) → KST 날짜. 오프셋이 없으면 시간대를 알 수 없으므로 None(근거 없음)."""
    if not isinstance(seen_at, str) or not seen_at:
        return None
    try:
        dt = datetime.fromisoformat(seen_at)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(KST).date().isoformat()


def _row_sha(payload):
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def snapshot_rows(company_info, ref="company_info.json"):
    """company_info.json 의 현재 종목코드를 관찰 시각 기준 CURRENT_SNAPSHOT 근거로 만든다. seen_at 이 없거나 시간대가 없으면 근거가 아니다.
    evidence_sha256 은 파일 전체가 아니라 행 내용(slug·corp_code·stock_code·seen_at)의 지문이다 → 다른 행이 바뀌어도 이 근거의 지문은 그대로."""
    rows, rejected = [], []
    for slug in sorted(company_info):
        c = company_info[slug] or {}
        cc, sc, seen = c.get("corp_code"), c.get("stock_code"), c.get("seen_at")
        if not sc:
            continue
        k = kst_date(seen)
        if not cc or k is None:
            rejected.append({"slug": slug, "corp_code": cc, "stock_code": sc, "reason": "SNAPSHOT_WITHOUT_OBSERVATION_TIME"})
            continue
        rows.append({"corp_code": cc, "stock_code": sc, "security_role": "PRIMARY", "valid_from": k, "valid_to": "",
                     "known_at": k, "acquired_at": seen, "evidence_type": "CURRENT_SNAPSHOT",
                     "evidence_ref": f"{ref}#{slug}",
                     "evidence_sha256": _row_sha({"slug": slug, "corp_code": cc, "stock_code": sc, "seen_at": seen})})
    return rows, rejected


def validate(row):
    """원장 한 행의 형식 검사. 문제 없으면 None, 있으면 거부 사유."""
    if not re.fullmatch(r"[0-9]{8}", row.get("corp_code") or ""):
        return "BAD_CORP_CODE"
    if not re.fullmatch(r"[0-9A-Z]{6}", row.get("stock_code") or ""):
        return "BAD_STOCK_CODE"
    if row.get("security_role") not in ROLES:
        return "BAD_SECURITY_ROLE"
    if row.get("evidence_type") not in TYPES:
        return "BAD_EVIDENCE_TYPE"
    if not (row.get("evidence_ref") or "").strip():
        return "MISSING_EVIDENCE_REF"
    if not re.fullmatch(r"[0-9a-f]{64}", (row.get("evidence_sha256") or "").strip().lower()):
        return "MISSING_EVIDENCE_SHA256"
    vf, kn = _iso_date(row.get("valid_from")), _iso_date(row.get("known_at"))
    vt = row.get("valid_to") or ""
    if vf is None or kn is None or (vt and _iso_date(vt) is None):
        return "BAD_DATE"
    if vt and vt <= vf:
        return "EMPTY_OR_REVERSED_INTERVAL"
    if row["evidence_type"] == "CURRENT_SNAPSHOT" and (vf != kn or vt):
        return "SNAPSHOT_BACKDATED_OR_BOUNDED"  # 현재 스냅샷을 과거로 소급하거나 끝을 미리 정하는 행은 받지 않는다
    return None


def load_ledger(path):
    rows, rejected = [], []
    if not path:
        return rows, rejected
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        missing = [c for c in LEDGER_COLS if c not in (rd.fieldnames or [])]
        if missing:
            raise SystemExit(f"security link ledger {path}: missing columns {missing}")
        for i, r in enumerate(rd, start=2):
            r = {c: (r.get(c) or "").strip() for c in LEDGER_COLS}
            why = validate(r)
            if why:
                rejected.append({**r, "line": i, "reason": why})
            else:
                rows.append(r)
    return rows, rejected


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def append_snapshot(ledger_path, company_info_path):
    """원장에 현재 스냅샷 관찰을 덧붙인다. 기존 줄은 한 글자도 바꾸지 않는다(append-only). 같은 근거 행은 다시 넣지 않는다."""
    with open(company_info_path, encoding="utf-8") as fh:
        ci = json.load(fh)
    new_rows, rejected = snapshot_rows(ci, os.path.basename(company_info_path))
    exists = os.path.exists(ledger_path)
    before = _read_bytes(ledger_path) if exists else b""
    have = set()
    if exists:
        rows, bad = load_ledger(ledger_path)
        have = {tuple(r[c] for c in LEDGER_COLS) for r in rows} | {tuple(r.get(c, "") for c in LEDGER_COLS) for r in bad}
    add = [r for r in new_rows if tuple(r[c] for c in LEDGER_COLS) not in have]
    with open(ledger_path, "a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LEDGER_COLS, lineterminator="\n")
        if not exists:
            w.writeheader()
        w.writerows(add)
    after = _read_bytes(ledger_path)
    if after[:len(before)] != before:
        raise SystemExit("append-only violation: existing ledger bytes changed")
    return {"appended": len(add), "already_present": len(new_rows) - len(add), "rejected": rejected}


def krx_episodes(krx_rows):
    """KRX 상장 구간 → 종목코드별 상장 episode [(start, end_or_None)]. 이전상장(앞 구간 end == 뒤 구간 start)은 한 episode 로 잇는다."""
    by = {}
    for r in krx_rows:
        s = (r.get("start") or "").strip()
        if not s:
            continue
        by.setdefault(r["stock_code"], []).append((s, (r.get("end") or "").strip() or None))
    out = {}
    for code, ivs in by.items():
        ivs.sort(key=lambda x: (x[0], x[1] or "9999-12-31"))
        eps = []
        for s, e in ivs:
            if eps and eps[-1][1] is not None and eps[-1][1] == s:
                eps[-1] = (eps[-1][0], e)
            elif eps and (eps[-1][1] is None or eps[-1][1] > s):
                # 겹치는 구간(자료 이상): 합쳐서 더 넓게 잡지 않고 별도 episode 로 둔다
                eps.append((s, e))
            else:
                eps.append((s, e))
        out[code] = eps
    return out


def _episode_at(eps, d):
    for s, e in eps or ():
        if s <= d and (e is None or d < e):
            return (s, e)
    return None


def resolve(rows, episodes):
    """근거 행 → 저장소 security_link 행. valid_to 를 상장 episode 끝·이후 스냅샷 관찰로 닫는다(효력의 상한일 뿐 t 시점 조회에는 노출하지 않는다)."""
    seen = {}
    for r in rows:
        k = tuple(r[c] for c in LEDGER_COLS)
        seen.setdefault(k, r)
    rows = [seen[k] for k in sorted(seen)]
    snaps = [r for r in rows if r["evidence_type"] == "CURRENT_SNAPSHOT"]
    out = []
    for r in rows:
        vf, vt = r["valid_from"], r["valid_to"] or None
        basis = "EVIDENCE" if vt else None
        conflict = False
        eps = episodes.get(r["stock_code"])
        ep = _episode_at(eps, vf)
        if ep is not None and ep[1] is not None and (vt is None or vt > ep[1]):
            # 문서가 공개된 날(known_at)에 이미 끝난 상장 구간을 넘어 연결이 이어진다고 주장 → 그 시점에 알 수 있던 사실과 충돌.
            # 공개 뒤에 끝난 구간은 충돌이 아니다(그때 알 수 없었다). 그 경우는 구간 끝에서 효력만 닫는다.
            # 이렇게 하면 충돌 판정에 쓰는 KRX 종료일은 항상 근거 공개일 이전 값이라, t 이후 상장 정보를 잘라도 결과가 같다.
            if r["evidence_type"] == "DATED_DOCUMENT" and ep[1] <= r["known_at"]:
                conflict = True
            vt, basis = ep[1], "KRX_EPISODE_END"
        if r["evidence_type"] == "CURRENT_SNAPSHOT":
            for o in snaps:
                if o is r or o["known_at"] <= vf:
                    continue
                same_corp_other_code = (o["corp_code"] == r["corp_code"] and o["security_role"] == r["security_role"]
                                        and o["stock_code"] != r["stock_code"])
                same_code_other_corp = o["stock_code"] == r["stock_code"] and o["corp_code"] != r["corp_code"]
                # 관찰 o 는 known_at < t 일 때부터 쓰인다. 그래서 이전 연결은 o 를 쓸 수 있게 되는 날(o.known_at + 1일)에 닫는다.
                # o.known_at 당일에 닫으면 t = o.known_at 에서 아직 쓸 수 없는 당일 관찰이 결과를 바꾸고(경계 누수), 1일 공백이 생긴다.
                closes = (date.fromisoformat(o["known_at"]) + timedelta(days=1)).isoformat()
                if (same_corp_other_code or same_code_other_corp) and (vt is None or closes < vt):
                    vt, basis = closes, "SUPERSEDED_BY_LATER_SNAPSHOT"
        out.append({**r, "valid_to": vt, "valid_to_basis": basis, "krx_episode_start": ep[0] if ep else None,
                    "interval_conflict": conflict})
    return out


def link_table(company_info, ledger_path, krx_rows):
    """build_store 용: 원장 + 현재 스냅샷 → (security_link 행, 거부 행, 모드)."""
    led, rej = load_ledger(ledger_path)
    snap, srej = snapshot_rows(company_info)
    ok = []
    for r in snap:  # 현재 스냅샷 행도 원장 행과 같은 형식 검사를 거친다
        why = validate(r)
        (srej.append({**r, "reason": why}) if why else ok.append(r))
    snap = ok
    mode = "LEDGER+SNAPSHOT" if ledger_path else "SNAPSHOT_ONLY"
    rows = resolve(led + snap, krx_episodes(krx_rows or []))
    return rows, rej + srej, mode


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "append-snapshot":
        print(json.dumps(append_snapshot(sys.argv[2], sys.argv[3]), ensure_ascii=False))
    else:
        raise SystemExit(__doc__)
