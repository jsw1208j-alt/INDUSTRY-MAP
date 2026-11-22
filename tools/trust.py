"""신뢰 등급(Tier)과 사건 상태 — 모든 사실에 '무엇을 근거로 하나'와 '어디까지 진행됐나'를 붙이고, 빠지면 싣지 않는다.

등급 (tier) — 이 사실이 무엇에 기대고 있나
  1 공식      : 출처에 DART·SEC·정부(.go.kr/.gov) 원문 링크가 있거나, DART 공급계약 장부로 같은 계약이 확인됨(dart)
  2 시세·통계 : 지수·유가·환율·선물·수출입·물가·거래가격처럼 나중에 숫자로 다시 맞춰 볼 수 있는 관측값 (전망 문장은 제외)
  3 보도      : 그 밖의 언론 보도·인용·전망
  4 추정      : 한다리가 공급망 지도로 계산한 것(번지는 곳·숨은 수혜·조용한 종목·레이더). 사실에는 붙지 않고 화면이 붙인다
  보도(3)는 내용이 공시를 다뤄도 1로 올리지 않는다. 원문 링크가 붙거나 장부로 확인될 때만 1이다.

상태 (state) — 사건이 지금 어디까지 왔나 (앞의 것이 이긴다)
  denied   : 당사자가 부인·일축·해명 (공급망으로 번지지 않는다)
  forecast : 전망·관측·추정 단계
  official : 공식 원문으로 확인 (tier 1)
  reported : 언론 2곳 이상이 보도
  single   : 한 곳만 보도 (확인 중)
  고친 사실은 data/corrections.json 이 따로 가진다 (화면의 '고침').

발행 전 검사 (digest.py check 가 부른다)
  unit_errors   : 문장의 '443조'가 근거에선 '443억'인 것처럼 숫자는 같은데 단위(조·억·만)나 통화(원·달러…)가 다른 것
  leader_weak   : 대표·CEO 사임·선임·교체 같은 경영진 변경인데 공식 원문도 없고 언론도 한 곳뿐 → 싣되 weak="leader"
                  ('근거 약함' 표시, 공급망으로 번지지 않음). 틀린 게 아니라 확인이 덜 된 것이라 막지는 않는다
  schema_errors : 실린 사실에 id·문장·출처·날짜·등급·상태가 다 있는지 (publish 직전에 전부 본다. 하나라도 빠지면 저장 안 함)

  python tools/trust.py            # data/digest.json · digest_month.json 에 등급·상태를 다시 붙여 저장
  python tools/trust.py --check    # 저장 없이 검사만 (빠진 것이 있으면 종료 코드 1)
  python -m unittest test_trust.py
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORES = [os.path.join(ROOT, "data", "digest.json"), os.path.join(ROOT, "data", "digest_month.json")]

TIERS = (1, 2, 3)          # 사실에 붙는 등급. 4(추정)는 화면이 계산 결과에 붙인다
STATES = ("denied", "forecast", "official", "reported", "single")

OFFICIAL_URL = re.compile(r"^https?://([^/]*\.)?(dart\.fss\.or\.kr|kind\.krx\.co\.kr|sec\.gov|[a-z0-9-]+\.go\.kr|[a-z0-9-]+\.gov)(/|$)", re.I)

# 2등급: 숫자로 다시 맞춰 볼 수 있는 시세·통계 (문장에 숫자가 있어야 한다)
STAT = re.compile(r"코스피|코스닥|나스닥|S&P\s*500|다우|필라델피아\s*반도체|닛케이|항셍|지수가|지수는|지수도|"
                  r"유가|브렌트|WTI|두바이유|환율|원[·/]달러|달러[·/]원|선물\s*(가격|값)|선물이|국채|금리가|"
                  r"수출(이|은|액|물량|물가)|수입(액|물가)|소비자물가|생산자물가|PPI|CPI|"
                  r"고정\s*거래\s*가격|현물\s*가격|평균\s*판매\s*가격|거래가격|순매도|순매수|사이드카|서킷브레이커")
FORECAST = re.compile(r"전망|예상|관측|추정|추산|내다봤|내다본|목표주가|가이던스|할\s*것으로|될\s*것으로|거론|물망")
DENY = re.compile(r"부인했|부인하며|부인하고|부인한\s|부인한다|일축했|일축하며|일축한|사실무근|사실이\s*아니|사실과\s*다르|"
                  r"검토하지\s*않|결정된\s*바\s*(가\s*)?없|정해진\s*바\s*(가\s*)?없|확정된\s*바\s*(가\s*)?없|논의한\s*(적|바)\s*(이\s*)?없")
NUMBER = re.compile(r"\d")


def is_official(url):
    return bool(OFFICIAL_URL.match(url or ""))


def tier_of(f):
    if f.get("dart") or any(is_official(s.get("url")) for s in f.get("sources") or []):
        return 1
    text = f.get("text") or ""
    if NUMBER.search(text) and STAT.search(text) and not FORECAST.search(text) and f.get("kind") in (None, "", "market"):
        return 2
    return 3


def state_of(f, tier=None):
    text = f.get("text") or ""
    tier = tier_of(f) if tier is None else tier
    if DENY.search(text):
        return "denied"
    if f.get("kind") == "view" or f.get("basis") == "expected" or FORECAST.search(text):
        return "forecast"
    if tier == 1:
        return "official"
    return "reported" if f.get("status") == "confirmed" else "single"


def annotate(f):
    """사실 하나에 붙일 {'tier', 'state'} (+ 근거가 약하면 'weak')"""
    t = tier_of(f)
    out = {"tier": t, "state": state_of(f, t)}
    if leader_weak(f):
        out["weak"] = "leader"
    return out


# ── 단위·통화 검사
MAG = {"조": "조", "억": "억", "만": "만", "천억": "천억", "천만": "천만"}
CUR = r"원|달러|위안|엔(?![비지진])|유로|파운드"
# 숫자 + 크기 단위 (443조, 8000억, 1조2500억 의 1·2500)
NUM_MAG = re.compile(r"(\d+(?:[.,]\d+)*)\s*(천억|천만|조|억|만)(?![가-힣]*(명|건|대|척|톤|가구|개|주|배럴|곳))")
# 금액 끝의 통화: '443조8000억원' 의 첫 숫자 443 과 '원'
MONEY = re.compile(r"(\d+(?:[.,]\d+)*)\s*(?:천억|천만|조|억|만)?(?:\s*\d+(?:[.,]\d+)*\s*(?:천억|천만|억|만))?\s*(" + CUR + r")")
EN_MAG = re.compile(r"(\$|US\$|USD\s*)?(\d+(?:[.,]\d+)*)\s*(trillion|billion|million|tn|bn|mn)\b", re.I)


def _n(s):
    return s.replace(",", "")


def _en_norm(pool):
    """영어 근거의 '$1.4 trillion' → '1.4조달러', '$5.5 billion' → '55억달러' 로 바꿔 같은 잣대로 본다."""
    def rep(m):
        cur = "달러" if m.group(1) else ""
        x = float(_n(m.group(2)))
        unit = m.group(3).lower()
        if unit in ("trillion", "tn"):
            v, u = x, "조"
        elif unit in ("billion", "bn"):
            v, u = x * 10, "억"
        else:
            v, u = x * 100, "만"
        v = ("%f" % v).rstrip("0").rstrip(".")
        return v + u + cur
    pool = EN_MAG.sub(rep, pool)
    return re.sub(r"(?:US)?\$\s*(\d+(?:[.,]\d+)*)", r"\1달러", pool)


def _pairs(rx, s, ni=1, ui=2):
    out = {}
    for m in rx.finditer(s or ""):
        out.setdefault(_n(m.group(ni)), set()).add(m.group(ui))
    return out


def unit_errors(text, pool):
    """문장의 (숫자, 단위)가 근거에서는 같은 숫자에 다른 단위로만 나오면 오류. 근거에 그 숫자의 단위가 없으면 따지지 않는다."""
    pool = _en_norm(" ".join(pool) if isinstance(pool, (list, tuple)) else (pool or ""))
    errs = []
    for rx, what in ((NUM_MAG, "단위"), (MONEY, "통화")):
        have = _pairs(rx, pool)
        for num, units in _pairs(rx, text).items():
            if num in have and not (units & have[num]):
                errs.append(f"숫자 {num} 의 {what}가 근거와 다름: 문장 {'/'.join(sorted(units))} · 근거 {'/'.join(sorted(have[num]))}")
    return errs


# ── 경영진 변경
LEADER = re.compile(r"(CEO|최고경영자|대표이사|대표|사장|회장|부회장|의장|CFO|COO)[^.]{0,30}"
                    r"(물러|사임|사퇴|해임|경질|퇴진|교체|선임|내정|취임|임명|승진)")


def leader_weak(f):
    """경영진 변경인데 공식 원문도 없고 언론도 한 곳뿐이면 True (싣되 '근거 약함')"""
    text = f.get("text") or ""
    if not LEADER.search(text) or FORECAST.search(text) or DENY.search(text):
        return False
    srcs = f.get("sources") or []
    names = {(s.get("name") or "").strip() for s in srcs} - {""}
    return not (len(names) >= 2 or any(is_official(s.get("url")) for s in srcs))


# ── 실린 사실 형식
def schema_errors(f, monthly=False):
    errs = []
    if not re.match(r"^[0-9a-f]{12}$", str(f.get("id") or "")):
        errs.append("id 없음")
    if len((f.get("text") or "").strip()) < 4:
        errs.append("문장 없음")
    if not isinstance(f.get("companies"), list):
        errs.append("companies 가 목록이 아님")
    srcs = f.get("sources") or []
    if not srcs or any(not re.match(r"^https?://", s.get("url") or "") or not (s.get("name") or "").strip() for s in srcs):
        errs.append("출처(이름·링크) 없음")
    if monthly:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", f.get("date") or ""):
            errs.append("날짜 없음")
    elif not (f.get("window_to") or f.get("date")):
        errs.append("날짜·수집 구간 없음")
    if f.get("tier") not in TIERS:
        errs.append(f"등급(tier) 없음: {f.get('tier')!r}")
    if f.get("state") not in STATES:
        errs.append(f"상태(state) 없음: {f.get('state')!r}")
    return errs


def stamp(store):
    """저장본의 모든 사실에 등급·상태를 다시 붙인다 (규칙이 바뀌어도 늘 같은 결과). 바뀐 수를 돌려준다."""
    n = 0
    for rows in (store.get("chains") or {}).values():
        for f in rows:
            a = annotate(f)
            if f.get("tier") != a["tier"] or f.get("state") != a["state"] or f.get("weak") != a.get("weak"):
                n += 1
            f.pop("weak", None)      # 나중에 다른 언론·공식 원문이 붙으면 표시가 풀린다
            f.update(a)
    return n


def store_errors(store, monthly=False):
    out = []
    for chain, rows in (store.get("chains") or {}).items():
        for i, f in enumerate(rows):
            out.extend(f"{chain}[{i}] {f.get('id')} {e}" for e in schema_errors(f, monthly))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="저장 없이 검사만")
    a = ap.parse_args(argv)
    bad = 0
    for path in STORES:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            store = json.load(fh)
        monthly = path.endswith("digest_month.json")
        if not a.check:
            n = stamp(store)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(store, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
            os.replace(tmp, path)
            print(f"{os.path.relpath(path, ROOT)}: 등급·상태 {n}건 바꿈")
        errs = store_errors(store, monthly)
        for e in errs[:30]:
            print("✗", os.path.basename(path), e)
        bad += len(errs)
    print("검사 통과" if not bad else f"형식 오류 {bad}건")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
