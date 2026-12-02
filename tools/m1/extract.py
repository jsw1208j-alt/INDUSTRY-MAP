"""M1 손익 추출기 (매출·영업이익). 원본 응답 행(fnlttSinglAcntAll list)만 받아 같은 결과를 내는 순수 함수.
버전이 바뀌면 cf_backfill 이 저장된 원본 응답 전체로 모든 보고서를 다시 만든다 (값이 이미 있어도 건너뛰지 않음).

우선순위 (2026-12-02 연구소 검토 반영)
  1) 표준 계정 ID — 매출 ifrs-full_Revenue / ifrs_Revenue(옛 분류체계), 영업이익 dart_OperatingIncomeLoss 등.
     ID 가 맞아도 계정명이 원가·총이익·기타·금융 등이면 쓰지 않는다 (ID 오용 방지)
  2) 계정명 '정확히 일치' — 공백·번호(Ⅰ., 1.)·주석 괄호만 지우고 비교. 앞부분 일치(startswith)는 쓰지 않는다
     (v1 결함: '매출' 로 시작하는 '매출원가' 를 매출로 집음)
  3) 못 찾으면 결측. 비슷한 이름으로 채우지 않는다
검사 (값을 지우거나 고치지 않는다 — flags 를 달고, 중대 경보면 status=quarantine 으로 격리해 원본 대조 대상으로)
  중대: REV_NONPOS 매출 ≤ 0 · OP_GT_REV 영업이익 > 매출 > 0 · CUM_LT_Q 누적 < 해당 분기(매출 > 0)
        CONFLICT 같은 우선순위 후보가 서로 다른 값 · OP_NAME_LOSS_ONLY 이름이 '영업손실' 뿐(부호 모호)
  참고: NAME_ONLY 표준 ID 없이 이름으로 찾음 · NAME_PATTERN '영업수익(매출)' 꼴 이름으로 찾음 · ID_NAME_CONFLICT 이름은 맞는데 ID 가 다른 개념
        CUR_NOT_KRW 원화 아님 · CUR_MIXED 한 응답에 통화 둘 이상 · NO_REV · NO_OP
"""
import re

VERSION = "m1x-2026.12.02c"   # c: 전기 3개월(frmtrm_q)·전전기(bfefrmtrm) 비교값 추가

REV_IDS = ("ifrs-full_Revenue", "ifrs_Revenue")
OP_IDS = ("dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities", "ifrs_ProfitLossFromOperatingActivities")
REV_NAMES = ("매출액", "수익(매출액)", "영업수익", "매출", "수익", "매출액합계", "영업수익합계")
OP_NAMES = ("영업이익", "영업이익(손실)", "영업손익", "영업이익(영업손실)")
OP_LOSS_NAMES = ("영업손실", "영업손실(이익)")
BAD_WORDS = ("원가", "총이익", "총손익", "기타", "금융", "이자", "배당", "채권", "외수익", "영업외", "비용", "법인세")
REV_PATTERN = re.compile(r"^(영업수익|매출액?|수익)\(.*매출.*\)?$|^매출.*\(영업수익\)$")   # 영업수익(매출), 매출과지분법손익(영업수익)
_NUM = re.compile(r"^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX]+|\d+|[가-하])[\.\)]")
_NOTE = re.compile(r"\((?:주석?|註)?[\s\d,\.~\-및]*\)$")


def amt(s):
    if s in (None, "", "-"):
        return None
    s = str(s).replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = int(float(s))
    except ValueError:
        return None
    return -v if neg else v


def norm(nm):
    nm = re.sub(r"\s", "", nm or "")
    nm = _NUM.sub("", nm)
    while True:
        m = _NOTE.search(nm)
        if not m or m.start() == 0:
            break
        nm = nm[:m.start()]
    return nm


def _cands(rows, ids, names, bad=True, pattern=None):
    """(우선순위, 행). 1 = 표준 ID + 이름 정상, 2 = 이름 정확 일치, 3 = 괄호 설명이 붙은 매출 이름(정해진 꼴만)"""
    out = []
    for x in rows:
        if x.get("sj_div") not in ("IS", "CIS"):
            continue
        aid = x.get("account_id") or ""
        nm = norm(x.get("account_nm"))
        if aid in ids and not (bad and any(w in nm for w in BAD_WORDS) and nm not in names):
            out.append((1, x))
        elif nm in names:
            out.append((2, x))
        elif pattern and pattern.match(nm) and not any(w in nm for w in BAD_WORDS):
            out.append((3, x))
    return out


def _pick(rows, ids, names, field, flags, pattern=None):
    c = _cands(rows, ids, names, pattern=pattern)
    if not c:
        return None
    best = min(p for p, _ in c)
    top = [x for p, x in c if p == best]
    # IS 와 CIS 에 같은 줄이 둘 다 있으면 IS 우선. 값이 다르면 충돌
    top.sort(key=lambda x: 0 if x.get("sj_div") == "IS" else 1)
    vals = {(amt(x.get("thstrm_amount")), amt(x.get("thstrm_add_amount"))) for x in top
            if x.get("sj_div") == top[0].get("sj_div")}
    if len(vals) > 1:
        flags.add("CONFLICT")
    x = top[0]
    if best >= 2:
        flags.add("NAME_ONLY" if best == 2 else "NAME_PATTERN")
        aid = x.get("account_id") or ""
        if aid.startswith(("ifrs", "dart")) and aid not in ids:
            flags.add("ID_NAME_CONFLICT")
    return {"q": amt(x.get("thstrm_amount")), "cum": amt(x.get("thstrm_add_amount")),
            "prev": amt(x.get("frmtrm_amount")), "prev_q": amt(x.get("frmtrm_q_amount")),
            "prev_cum": amt(x.get("frmtrm_add_amount")), "prev2": amt(x.get("bfefrmtrm_amount")),
            "id": x.get("account_id"), "nm": x.get("account_nm"), "sj": x.get("sj_div"), "rank": best}


def income(rows, reprt_code=None):
    """→ {"v": VERSION, "rev": {...}|None, "op": {...}|None, "cur": "KRW"|..., "flags": [...], "status": "ok"|"quarantine"}"""
    flags = set()
    rev = _pick(rows, REV_IDS, REV_NAMES, "rev", flags, REV_PATTERN)
    op = _pick(rows, OP_IDS, OP_NAMES, "op", flags)
    if op is None:
        alt = [x for x in rows if x.get("sj_div") in ("IS", "CIS") and norm(x.get("account_nm")) in OP_LOSS_NAMES]
        if alt:
            flags.add("OP_NAME_LOSS_ONLY")
    cs = sorted({x.get("currency") for x in rows if x.get("currency")})
    cur = cs[0] if len(cs) == 1 else (None if not cs else "MIXED")
    if len(cs) > 1:
        flags.add("CUR_MIXED")
    elif cs and cs[0] != "KRW":
        flags.add("CUR_NOT_KRW")
    if rev is None:
        flags.add("NO_REV")
    if op is None:
        flags.add("NO_OP")
    r, o = (rev or {}).get("q"), (op or {}).get("q")
    if r is not None and r <= 0:
        flags.add("REV_NONPOS")
    if r is not None and o is not None and r > 0 and o > r:
        flags.add("OP_GT_REV")
    if reprt_code in ("11012", "11014") and rev and rev["cum"] is not None and r is not None and r > 0 and rev["cum"] < r:
        flags.add("CUM_LT_Q")
    hard = {"REV_NONPOS", "OP_GT_REV", "CUM_LT_Q", "CONFLICT", "OP_NAME_LOSS_ONLY", "CUR_MIXED"}
    return {"v": VERSION, "rev": rev, "op": op, "cur": cur, "flags": sorted(flags),
            "status": "quarantine" if flags & hard else "ok"}
