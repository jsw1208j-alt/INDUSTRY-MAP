"""사실 요약 검사 2단계 — 재탕과 '숫자는 맞는데 뜻이 틀린' 문장을 막는다 (digest.py check 가 부른다)

digest.py 1단계 검사(숫자가 근거에 있나, 기사 문장을 베꼈나)를 통과해도 남는 거짓말이 있다.
평가단(2026-11)이 찾은 실제 사례마다 막는 규칙이 하나씩 있다.

  A. 성격 보존 (modality)  — 근거에서 '전망·계획·잠정·평가'로 나온 숫자·사건을 끝난 사실처럼 쓰면 떨어진다
       · 엔비디아 '매출 75% 증가' (근거: 내년 매출 75% 증가 전망) → 숫자 75 주변에 전망 말이 없음
       · 앤트로픽 '나스닥에 상장했다' (근거: 상장을 앞두고 공모가 확정) → 근거는 '앞두고', 문장은 '상장했다'
       · 리노공업 '단체협약을 맺었다' (근거: 잠정합의안 가결) → 근거는 '잠정', 문장은 끝난 일
       · SKT '15.7배 수익을 냈다' (근거: 지분 평가가치 15.7배) → 평가이익을 실현한 것처럼
  B. 누구 말인가 (attribution) — '전망이 나왔다·예상된다·관측된다'는 말한 주체(증권사·회사·기관)가 문장에 있어야 한다
  C. 숫자 이어짐 (counter)    — 같은 회사의 '파업 N일째'·'올해 N척째'가 지난 사실과 날짜만큼 이어지지 않으면 떨어진다
       · 리노공업 파업 11.16 '50일' → 11.19 '62일' (사흘 사이 12일)
  D. 재탕 (late/repeat)       — 이미 공개된 일을 새 일처럼 싣지 않는다
       · 이미 실린 사실과 같다 (같은 회사 + 큰 숫자가 같거나 문장이 비슷) → update_of 로 이어 쓰고 새로 바뀐 점이 있어야 한다
       · DART 공급계약 장부에 같은 회사·같은 금액(±8%) 계약이 며칠 전 이미 공시됨 → late (HD건설기계 PSI 1600억 = 11.10 공시)
       · 근거에 '앞서 밝힌·지난달·컨퍼런스콜에서' 같은 단서가 있으면 처음 공개된 날(event_date)을 적어야 하고,
         그날이 요약 구간보다 사흘 넘게 앞이면 late (SK하이닉스 '3년치 물량' = 10.28 컨콜)
       late 인 사실은 실리되 '이미 공개된 일'로 보이고, 공급망으로 번지지 않으며, 오늘의 핵심·조용한 종목에 들지 않는다.
  E. 원문 확인 (basis)        — 호재·악재 방향을 붙이려면 언론사 원문이나 DART 링크가 하나는 있어야 한다.
                                 구글 뉴스 링크뿐이면 '제목만 확인'(basis=title)이라 방향을 붙일 수 없다.
       기대·관측·가능성·검토 단계의 사실은 basis=expected: 이름이 나온 회사만 표시하고 옆으로 번지지 않는다.

  python -m unittest test_factcheck.py
"""
import datetime as dt
import glob
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 말 묶음
MOD_SRC_FORECAST = r"전망|예상|추정|관측|가이던스|목표치|컨센서스|예측|내다봤|내다본|추산"
MOD = {
    "전망": re.compile(MOD_SRC_FORECAST),
    "계획": re.compile(r"예정|앞두고|계획|추진|검토|방침|하기로|할\s*것|나선다|나설|제안|공개\s*매수|협상|타진|논의|목표로"),
    "잠정": re.compile(r"잠정|합의안|초안|가합의|MOU|양해\s*각서|의향서|LOI|우선\s*협상|예비|가계약|조건부"),
    "평가": re.compile(r"평가\s*(이익|차익|액|가치|익)|지분\s*가치|장부\s*가|평가했|가치가|시가\s*총액|환산"),
}
DONE = re.compile(r"(했다|됐다|마쳤다|맺었다|끝냈다|이뤘다|완료했|완료됐|체결했|체결됐|상장했|인수했|합병했|타결됐|타결했|가결됐|가결했|확정했|확정됐|선정됐)")
EVENT_NOUN = re.compile(r"상장|인수|합병|체결|타결|계약|협약|가결|승인|출시|양산|착공|준공|선정|매각|공개매수")
ATTRIB_NEED = re.compile(r"전망이\s*(나왔|나온다|나와)|전망된다|예상된다|관측된다|관측이\s*나왔|것으로\s*보인다|것으로\s*예상|것으로\s*전망|예측이\s*나왔")
ATTRIB_WHO = re.compile(r"증권|투자|자산운용|연구원|리서치|애널리스트|회사는|회사가|회사측|측은|측이|정부|부는|부가|청은|청이|위원회|은행|기관|"
                        r"무디스|피치|S&P|IEA|OPEC|트렌드포스|옴디아|가트너|카운터포인트|SEMI|IDC|클락슨|에\s*따르면|밝혔|가이던스|"
                        r"CEO|최고경영자|대표|사장|회장|CFO")
# 사실의 줄기가 '기대·관측' 단계인 문장 (기대 때문에 올랐다, 가능성이 높다, 관측이 나온다, 검토한다, 거론된다 …)
EXPECT = re.compile(r"기대(감)?(에|으로|로)\s*[^.]{0,32}(올랐|뛰었|급등|상승|강세|들썩)|가능성(이|을)\s*(높|크|거론|제기|점치|봤|보|열어)|"
                    r"관측(이|도)\s*(나|제기)|전망이\s*(나왔|나온|나와)|검토(하고|한다|하는|중|에\s*들어)|거론(된|되고|됐)|물망|루머|소문|"
                    r"할\s*듯|것으로\s*보인|설(이|도)\s*(나|돌|제기)")
# 문장 쪽에서 '앞일·남의 말'로 읽히는 말 (전망 묶음 + 미래형·인용형)
FUTURE_TEXT = re.compile(MOD_SRC_FORECAST + r"|것이라|것으로|할\s*것|이를\s*것|될\s*것|낼\s*것|봤다|본다|내다|예정|전했다")
REALIZED_CLAIM = re.compile(r"(수익|이익|차익)을\s*(냈|거뒀|올렸)|벌었|벌어")
REALIZED_OK = re.compile(r"매각|처분|팔아|팔았|실현|회수|엑시트|평가")
NUM = re.compile(r"\d+(?:[.,]\d+)*")
BIG = re.compile(r"\d{3,}")
YEAR = re.compile(r"^(19|20)\d\d$")
COUNTERS = [
    (re.compile(r"(파업|농성|가동\s*중단|셧다운|휴업|봉쇄|점거)\s*(?:이|은|는|가|도)?\s*(\d+)\s*일\s*(째|간|동안|만에)?"), "days"),
    (re.compile(r"(\d+)\s*일\s*(?:째|간|동안)?\s*(?:의|에\s*걸친|이어진|넘는|넘게)?\s*(파업|농성|가동\s*중단|셧다운|휴업|봉쇄|점거)"), "days_rev"),
    (re.compile(r"올해(?:\s*들어)?\s*(?:만\s*)?(\d+)\s*(척|건|기)\s*째"), "ytd"),
]
GOOGLE = re.compile(r"^https?://news\.google\.com/", re.I)
DART_URL = re.compile(r"^https?://(dart\.fss\.or\.kr|opendart\.fss\.or\.kr)/", re.I)


def _nums(s):
    return [n.replace(",", "") for n in NUM.findall(s or "")]


def _windows(s, needle, width=30):
    out, i = [], 0
    while True:
        j = s.find(needle, i)
        if j < 0:
            return out
        out.append(s[max(0, j - width): j + len(needle) + width])
        i = j + len(needle)


def _num_windows(s, n, width=30):
    """문자열 s 안에서 숫자 n(쉼표 무시)이 나온 곳 주변"""
    out = []
    for m in NUM.finditer(s or ""):
        if m.group(0).replace(",", "") == n:
            out.append(s[max(0, m.start() - width): m.end() + width])
    return out


# ── A. 성격 보존
def modality_errors(text, evid):
    """evid: 근거 구절 + 기사 제목 목록"""
    errs = []
    pool = [e for e in evid if e]
    # A-1 숫자 단위: 근거의 그 숫자가 나온 곳마다 같은 성격의 말이 붙어 있는데, 문장의 그 숫자 주변엔 없으면
    for n in dict.fromkeys(_nums(text)):
        if YEAR.match(n):
            continue
        ew = [w for e in pool for w in _num_windows(e, n)]
        tw = _num_windows(text, n, 40)
        if not ew or not tw:
            continue
        for name, rx in MOD.items():
            if name == "계획":
                continue          # 계획은 숫자보다 사건 단위로 본다 (A-2)
            trx = FUTURE_TEXT if name == "전망" else rx
            if all(rx.search(w) for w in ew) and not any(trx.search(w) for w in tw):
                m = rx.search(ew[0])
                errs.append(f"근거에서 '{m.group(0)}'(으)로 나온 숫자 {n} 을(를) 확정된 사실처럼 씀 — '{name}'임을 문장에 밝힐 것")
    # A-2 사건 단위: 문장은 '상장했다·체결했다'처럼 끝난 일인데, 근거에서 그 사건은 언제나 '앞두고·예정·잠정' 곁에만 나온다
    if DONE.search(text):
        for noun in dict.fromkeys(EVENT_NOUN.findall(text)):
            ew = [w for e in pool for w in _windows(e, noun, 20)]
            if not ew:
                continue
            plan = [w for w in ew if MOD["계획"].search(w) or MOD["잠정"].search(w)]
            if len(plan) == len(ew) and not any(DONE.search(w) for w in ew):
                tw = " ".join(_windows(text, noun, 25))
                if not (MOD["계획"].search(tw) or MOD["잠정"].search(tw)):
                    errs.append(f"근거에서 '{noun}'은(는) 아직 '{(MOD['계획'].search(plan[0]) or MOD['잠정'].search(plan[0])).group(0)}' 단계인데 끝난 일처럼 씀")
    # A-3 잠정: 근거 어디든 '잠정·MOU·의향서'가 있으면 끝난 일로 쓸 때 그 말을 남긴다
    if DONE.search(text) and not MOD["잠정"].search(text):
        hit = next((MOD["잠정"].search(e) for e in pool if MOD["잠정"].search(e)), None)
        if hit and not any(DONE.search(e) and not MOD["잠정"].search(e) for e in pool):
            errs.append(f"근거는 '{hit.group(0)}' 단계인데 확정된 일처럼 씀")
    # A-4 평가이익을 번 돈처럼: '~배 수익을 냈다'는 매각·실현이 근거에 있어야 한다
    if REALIZED_CLAIM.search(text) and not REALIZED_OK.search(text):
        if any(MOD["평가"].search(e) for e in pool) or not any(REALIZED_OK.search(e) for e in pool):
            errs.append("평가이익(지분 가치 상승)인지 팔아서 번 돈인지 문장에 밝힐 것 ('평가이익' 또는 '매각해')")
    return list(dict.fromkeys(errs))


# ── B. 누구 말인가
def attribution_errors(text):
    if ATTRIB_NEED.search(text) and not ATTRIB_WHO.search(text):
        return ["전망·예상의 주체(증권사·회사·기관 이름)가 문장에 없음"]
    return []


# ── 날짜·사실 기록
def day_of(f):
    if f.get("date"):
        return f["date"]
    w = f.get("window_to") or f.get("at")
    if not w:
        return ""
    return (dt.datetime.fromisoformat(str(w).replace("Z", "+00:00")) + dt.timedelta(hours=9)).date().isoformat()


def _d(s):
    return dt.date.fromisoformat(s)


# ── C. 숫자 이어짐
def counters(text):
    out = []
    for rx, kind in COUNTERS:
        for m in rx.finditer(text or ""):
            if kind == "days":
                out.append(("days", re.sub(r"\s+", "", m.group(1)), int(m.group(2))))
            elif kind == "days_rev":
                out.append(("days", re.sub(r"\s+", "", m.group(2)), int(m.group(1))))
            else:
                out.append(("ytd", m.group(2), int(m.group(1))))
    return out


def counter_errors(fact, day, history):
    errs = []
    mine = counters(fact.get("text"))
    if not mine or not day:
        return errs
    cos = set(fact.get("companies") or [])
    for h in history:
        if not (cos & set(h.get("companies") or [])) or not h.get("day"):
            continue
        gap = (_d(day) - _d(h["day"])).days
        if gap < 0 or gap > 30:
            continue
        for kind, key, n in mine:
            for k2, key2, n2 in counters(h.get("text")):
                if (kind, key) != (k2, key2):
                    continue
                if kind == "days" and abs((n - n2) - gap) > 2:
                    errs.append(f"'{key} {n}일'이 {h['day']} 사실의 '{n2}일'과 날짜({gap}일 차이)만큼 이어지지 않음")
                if kind == "ytd" and h["day"][:4] == day[:4] and n < n2:
                    errs.append(f"올해 누적 '{n}{key}째'가 {h['day']} 사실의 '{n2}{key}째'보다 작음")
    return list(dict.fromkeys(errs))


# ── D. 재탕
def bigrams(t):
    t = re.sub(r"\s+", "", str(t or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}


def big_nums(t):
    """같은 일인지 가를 때 쓰는 숫자: 세 자리 이상, 연도·딱 떨어지는 수(5000선, 1조4000억의 4000)는 뺀다"""
    return {n for n in BIG.findall(str(t or "").replace(",", "")) if not YEAR.match(n) and not re.fullmatch(r"\d0{2,}", n)}


def similar(a, b):
    ba, bb = bigrams(a), bigrams(b)
    n = len(ba & bb)
    j = n / ((len(ba) + len(bb) - n) or 1)
    return j >= 0.45 or bool(big_nums(a) & big_nums(b))


def _unit(num, base):
    """기사 숫자의 반올림 단위: '1600'억 → 100억, '3642'억 → 1억, '1.5'조 → 0.1조"""
    num = num.replace(",", "")
    if "." in num:
        return base * 10 ** -len(num.split(".")[1])
    z = len(num) - len(num.rstrip("0"))
    return base * 10 ** min(z, max(len(num) - 1, 0))


def money_units(text):
    """문장의 금액(원)과 반올림 단위: [(값, 단위)]"""
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*조(?:\s*(\d[\d,]*)\s*억)?|(\d[\d,]*(?:\.\d+)?)\s*억", text or ""):
        if m.group(1):
            v = float(m.group(1)) * 1e12 + (float(m.group(2).replace(",", "")) * 1e8 if m.group(2) else 0)
            u = _unit(m.group(2), 1e8) if m.group(2) else _unit(m.group(1), 1e12)
        else:
            v = float(m.group(3).replace(",", "")) * 1e8
            u = _unit(m.group(3), 1e8)
        out.append((v, u))
    return out


def money(text):
    """문장의 금액(원) 목록: '3642억원' → 364200000000, '1조2000억원' → 1200000000000"""
    return [v for v, _ in money_units(text)]


ORDER_WORDS = re.compile(r"수주|공급|계약|따냈|따내|납품|판매")


def dart_match(fact, day, contracts, tol, days, back=30):
    """DART 공급계약 장부에서 같은 회사·같은 금액(±tol) 계약 → (공시일, 접수번호) 또는 None.
    사실 날짜 ±days 안에 맞는 공시가 있으면 그것(같은 일, 늦지 않음). 없으면 back 일 안의 앞선 공시 가운데 가장 가까운 것.
    배 값처럼 비슷한 금액의 계약이 되풀이되는 회사가 있어 금액 차이는 작게(기본 1.5%) 본다."""
    text = fact.get("text") or ""
    amts = money_units(text)
    if not amts or not day or not ORDER_WORDS.search(text):
        return None
    cos = set(fact.get("companies") or [])
    near, before = None, None
    for rcp, r in (contracts or {}).items():
        if r.get("co") not in cos or r.get("kind") != "수주" or not r.get("amt") or not r.get("date"):
            continue
        a = float(r["amt"])
        # 같은 금액: 차이가 tol 이내이거나, 기사가 반올림한 자리(1600억이면 100억) 안
        if not any(abs(a - x) <= max(tol * max(a, x), u) for x, u in amts):
            continue
        gap = (_d(day) - _d(r["date"])).days
        if abs(gap) <= days:
            near = (r["date"], rcp)
        elif days < gap <= back and (before is None or r["date"] > before[0]):
            before = (r["date"], rcp)
    return near or before


def late_cue(rx, evid):
    for e in evid:
        m = rx.search(e or "")
        if m:
            return m.group(0)
    return ""


def repeat_of(fact, day, history, keep_days):
    """이미 실린 사실 가운데 같은 일로 보이는 것"""
    cos = set(fact.get("companies") or [])
    for h in history:
        if h.get("id") == fact.get("_id") or not h.get("day") or not day:
            continue
        if not (cos & set(h.get("companies") or [])):
            continue
        if abs((_d(day) - _d(h["day"])).days) > keep_days:
            continue
        if similar(fact.get("text"), h.get("text")):
            return h
    return None


# ── 맥락: 지난 사실·DART 장부·규칙
def load_json(p, d=None):
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError):
        return d


def context(root=ROOT):
    rules = (load_json(os.path.join(root, "config/spread_rules.json"), {}) or {}).get("late") or {}
    hist, seen = [], set()
    for src in ("data/digest.json", "data/digest_month.json"):
        for ch, fs in ((load_json(os.path.join(root, src), {}) or {}).get("chains") or {}).items():
            for f in fs:
                if f.get("id") in seen:
                    continue
                seen.add(f.get("id"))
                hist.append({"id": f.get("id"), "text": f.get("text"), "companies": f.get("companies") or [], "day": day_of(f), "chain": ch})
    for path in sorted(glob.glob(os.path.join(root, "data/train/*.jsonl")))[-3:]:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("id") in seen:
                    continue
                seen.add(r.get("id"))
                f = r.get("fact") or {}
                hist.append({"id": r.get("id"), "text": f.get("text"), "companies": f.get("companies") or [],
                             "day": f.get("date") or day_of({"at": r.get("at")}), "chain": r.get("chain")})
    contracts = dict(((load_json(os.path.join(root, "data/contracts_old.json"), {}) or {}).get("rows") or {}))
    contracts.update(((load_json(os.path.join(root, "data/contracts.json"), {}) or {}).get("rows") or {}))
    return {"history": hist, "contracts": contracts, "rules": rules}


RULE_DEFAULT = {"cue": r"앞서\s*.{0,20}(밝힌|발표한|공시한)|밝힌\s*바\s*있|지난\s*달|컨퍼런스\s*콜|콘퍼런스\s*콜|컨콜",
                "grace_days": 3, "history_days": 60, "dart_days": 2, "dart_amount_tol": 0.015, "dart_back_days": 30}


# ── 한 사실 검사: (오류 목록, 덧붙일 표시 dict)
def check_fact(f, fid, evid, window, ctx):
    """f: 초안의 사실, fid: 실릴 id, evid: 근거 구절+기사 제목, window: {'from','to'}, ctx: context() 또는 None"""
    text = (f.get("text") or "").strip()
    errs, add = [], {}
    errs += modality_errors(text, evid)
    errs += attribution_errors(text)
    srcs = f.get("sources") or []
    urls = [s.get("url") or "" for s in srcs]
    original = [u for u in urls if u and not GOOGLE.match(u)]
    if any(DART_URL.match(u) for u in urls):
        add["dart"] = True
    has_dir = bool(f.get("tone") or f.get("impact"))
    if not original:
        add["basis"] = "title"
        if has_dir:
            errs.append("호재·악재 방향은 원문(언론사 기사·DART) 링크가 하나는 있어야 붙일 수 있음 — 원문을 찾아 sources 에 넣거나 tone·impact·why 를 뺄 것")
    elif EXPECT.search(text):
        add["basis"] = "expected"
    ev = (f.get("event_date") or "").strip()
    if ev and not re.match(r"^\d{4}-\d{2}-\d{2}$", ev):
        errs.append(f"event_date 형식이 이상함: {ev!r} (YYYY-MM-DD)")
        ev = ""
    if not ctx:
        return errs, add
    R = dict(RULE_DEFAULT, **(ctx.get("rules") or {}))
    day = f.get("date") or (day_of({"window_to": (window or {}).get("to")}) if (window or {}).get("to") else "")
    wfrom = day_of({"window_to": (window or {}).get("from")}) if (window or {}).get("from") else day
    hist = [h for h in ctx.get("history") or [] if h.get("id") != fid]
    errs += counter_errors({"text": text, "companies": f.get("companies")}, day, hist)
    # D-1 이미 실린 사실과 같음
    dup = repeat_of({"text": text, "companies": f.get("companies"), "_id": fid}, day, hist, R["history_days"])
    up = f.get("update_of")
    if dup and up != dup.get("id"):
        errs.append(f"이미 실린 사실과 같은 일로 보임 ({dup.get('day')} {str(dup.get('text'))[:40]}…) — 새로 바뀐 점이 있으면 update_of 에 그 id({dup.get('id')})를 적고 바뀐 점을 문장에 쓸 것. "
                    f"다른 언론이 같은 일을 보도한 것뿐이면 새 사실 대신 {{\"confirms\": \"{dup.get('id')}\", \"sources\": [...]}} 로 적어 그 사실을 '확인'으로 올린다")
    if up:
        old = next((h for h in hist if h.get("id") == up), None)
        if not old:
            errs.append(f"update_of 의 사실을 찾을 수 없음: {up}")
        elif not ((big_nums(text) - big_nums(old.get("text"))) or len(bigrams(text) - bigrams(old.get("text"))) >= 8):
            errs.append("update_of 로 이어 썼는데 지난 사실과 달라진 숫자·내용이 없음")
        else:
            add["update_of"] = up
    # D-2 DART 장부: 같은 회사·같은 금액 계약
    m = dart_match({"text": text, "companies": f.get("companies")}, day, ctx.get("contracts"), R["dart_amount_tol"], R["dart_days"],
                   R.get("dart_back_days", 30))
    if m:
        add["dart"] = True
        add["dart_rcp"] = m[1]
        if day and (_d(day) - _d(m[0])).days > R["dart_days"]:
            ev = min(ev, m[0]) if ev else m[0]
    # D-3 재보도 단서 → 처음 공개된 날
    cue = late_cue(re.compile(R["cue"]), evid)
    if cue and not ev:
        errs.append(f"근거에 '{cue}' — 이미 공개된 일을 다시 다룬 기사일 수 있음. 처음 공개된 날을 event_date 에 적을 것")
    if ev:
        add["event_date"] = ev
        if wfrom and (_d(wfrom) - _d(ev)).days > R["grace_days"]:
            add["late"] = True
    return list(dict.fromkeys(errs)), add
