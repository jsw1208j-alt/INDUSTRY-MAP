"""공시 계약 장부와 거래 가중치 → data/contracts.json, data/weights.json

data/deals.json 은 120일만 남긴다. 수주(단일판매ㆍ공급계약) 공시는 여기 장부(data/contracts.json)에
접수번호 하나당 한 줄로 3년 동안 남겨 둔다. 그 전 공시는 tools/contracts_backfill.py 가 한 번 채운
data/contracts_old.json 을 함께 읽는다.
정정 공시가 나오면 같은 계약의 앞선 공시는 세지 않는다. 지주회사가 자회사 계약을 다시 낸 공시는 한 번만 센다.

장부의 계약 상대방 이름을 지도 회사 id 로 맞춘 뒤,
  '공시한 회사(파는 쪽) > 상대방(사는 쪽)' 짝마다 건수, 계약 금액 합계, 연환산 비중, 날짜를 센다.

세는 계약 (2026-11 개정)
  - 오늘 아직 진행 중인 계약(공시에 기간이 있을 때), 또는 계약을 맺은 날이 최근 1년 안인 계약.
    정정 공시는 원래 계약 시작일로 본다. 그래서 끝난 옛 계약이 최근 정정 공시로 되살아나지 않는다.
  - 원공시와 효력일이 확인된 해지 계약은 해지 공시일과 효력일 중 늦은 날부터 뺀다.
연환산 비중(ratio)
  공시에 적힌 '매출액 대비 비율'은 계약 기간 전체 금액이다. 여러 해짜리 계약을 1년 매출과 그대로 견주면
  100%가 넘는 값이 나와 매출 비중처럼 읽힌다. 그래서 계약 기간이 1년보다 길면 1년치로 나눠(비율 × 365 ÷ 기간 일수) 더한다.
  공시 원래 값의 합은 raw 에 남긴다. 단가계약(금액이 예상 상한)은 est 로 표시한다.
계열사 거래(같은 그룹 이름으로 시작하는 두 회사)는 aff 로 표시한다 (번짐 계산에는 그대로 쓰되, 화면에 '계열사'로 보인다).

이름 맞추기 순서 (config/party_alias.json):
  skip(회사 아님) → names(직접 지정) → subs(자회사→모회사) → 이름·별칭이 정확히 같음
  → groups(이름 숨긴 상대방 묶음, 예: 선주) → hidden(비공개) → public(공공 발주)
  → 앞부분이 지도 회사 이름과 같음 (자회사·지사로 보고 '자회사 포함'으로 표시)
못 맞춘 이름은 weights.json 의 unmatched 에 남겨 사람이 별칭을 더한다.

  python tools/weights.py
"""
import datetime as dt
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP_DAYS = 365 * 3
WINDOW_DAYS = 365
KINDS = ("수주", "수주 해지")

# 어디에 있든 지우는 한글 꼬리표
KO_TAG = re.compile(r"주식회사|유한책임회사|유한회사|\((주|유|사|재)\)")
# 맨 끝에서 하나씩 떼는 영문 꼬리표
EN_TAIL = {"inc", "incorporated", "ltd", "limited", "llc", "lllp", "lp", "corp", "corporation", "co", "company",
           "sa", "sas", "spa", "nv", "bv", "ag", "gmbh", "plc", "pte", "berhad", "bhd", "jv", "pvt", "kk"}
KO_EN = [("엘지", "lg"), ("에스케이", "sk"), ("엘에스", "ls"), ("케이티", "kt"), ("씨제이", "cj"),
         ("에이치디", "hd"), ("지에스", "gs"), ("엘아이지", "lig")]


def norm(s):
    """비교용 이름: 회사 꼬리표·괄호 설명·띄어쓰기·문장부호를 지우고 소문자로"""
    if not s:
        return ""
    t = unicodedata.normalize("NFKC", str(s)).replace("㈜", "(주)").strip().lower()
    t = re.sub(r"\(\s*(수요기관|구\s|舊)[^)]*\)", " ", t)
    t = KO_TAG.sub(" ", t)
    t = re.sub(r"^the\s+", "", t)
    words = [w for w in re.split(r"[\s,]+", t) if w]
    while len(words) > 1 and re.sub(r"[.\-]", "", words[-1]) in EN_TAIL:
        words.pop()
    t = "".join(words)
    for ko, en in KO_EN:
        if t.startswith(ko):
            t = en + t[len(ko):]
    return re.sub(r"[\-_.·'’\"&()/\[\]]", "", t)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def clean(raw):
    """공시 원문의 상대방 칸 정리: 첫 번째 상대방, 괄호 설명과 회사 꼬리표는 뺀다 (여러 상대방은 parties())"""
    return parties(raw)[0]


def parties(raw):
    """상대방 칸 → [(이름, 괄호 안 설명들)] — '현대자동차 및 기아', '한전 및 구역전기사업자' 처럼 여럿이면 모두.
    2026-11-28 실사: 예전에는 '및' 뒤를 잘라 첫 상대방만 셌다 (공동 발주·컨소시엄 누락)."""
    t = unicodedata.normalize("NFKC", str(raw or "")).replace("㈜", "(주)")
    out = []
    for part in re.split(r"\s및\s", t):
        inner = [m.strip() for m in re.findall(r"\(([^()]*)\)", part) if len(m.strip()) > 3]
        x = re.sub(r"\([^()]*\)", " ", part)
        x = KO_TAG.sub(" ", x)
        out.append((re.sub(r"\s+", " ", x).strip(" ,"), inner))
    return out or [("", [])]


def words(s):
    return [norm(w) for w in re.split(r"\s+", s) if norm(w)]


class Resolver:
    """계약 상대방 이름 → (id, 어떻게 맞췄는지)"""

    def __init__(self, companies, graph_names, alias, en_names=None):
        alias = alias or {}
        rx = lambda k: re.compile(alias[k]) if alias.get(k) else None  # noqa: E731
        self.skip, self.hidden, self.public = rx("skip"), rx("hidden"), rx("public")
        self.groups = [(re.compile(g["re"]), g["id"]) for g in alias.get("groups", [])]
        self.names = {norm(k): v for k, v in (alias.get("names") or {}).items()}
        self.subs = sorted(((norm(k), v) for k, v in (alias.get("subs") or {}).items()), key=lambda kv: -len(kv[0]))
        exact = defaultdict(set)
        for cid, c in companies.items():
            for n in [c.get("name")] + list(c.get("aliases") or []):
                if norm(n):
                    exact[norm(n)].add(cid)
        for cid, v in graph_names.items():
            if cid not in companies and v and norm(v[0]):
                exact[norm(v[0])].add(cid)
        # 이름이 두 회사에 걸리면 자동 맞춤에서 뺀다
        self.exact = {k: next(iter(v)) for k, v in exact.items() if len(v) == 1}
        # 영문 정식 이름 (지도 PROF, data/graph.json 의 en). 'The Boeing Company' 같은 해외 상대방을 맞춘다.
        # 정확히 같을 때만 쓰고 앞부분 맞추기(_prefix)에는 넣지 않는다 (영문 낱말은 겹치기 쉽다)
        en = defaultdict(set)
        for cid, n in (en_names or {}).items():
            if norm(n) and len(norm(n)) >= 3:
                en[norm(n)].add(cid)
        self.exact_en = {k: next(iter(v)) for k, v in en.items() if len(v) == 1 and k not in self.exact}
        self.prefix = sorted([k for k in self.exact if len(k) >= 2], key=len, reverse=True)

    def _direct(self, form):
        k = norm(form)
        if not k:
            return None, None
        if k in self.names:
            return self.names[k], "alias"
        for sk, sid in self.subs:
            if sk and k.startswith(sk):
                return sid, "sub"
        if k in self.exact:
            return self.exact[k], "exact"
        if k in self.exact_en:
            return self.exact_en[k], "exact"
        return None, None

    def _prefix(self, form):
        """앞부분이 지도 회사 이름과 같으면 그 회사(자회사·지사로 본다).
        낱말 경계에서 끝나거나, 한글 네 글자 이상일 때만. 같은 길이로 두 회사에 걸리면 맞추지 않는다."""
        k = norm(form)
        cum, acc = set(), ""
        for w in words(form):
            acc += w
            cum.add(acc)
        hits = [p for p in self.prefix if len(k) > len(p) and k.startswith(p)
                and (p in cum or re.fullmatch(r"[가-힣]{4,}", p))]
        if not hits:
            return None
        best = [p for p in hits if len(p) == len(hits[0])]
        ids = {self.exact[p] for p in best}
        return ids.pop() if len(ids) == 1 else None

    def __call__(self, raw):
        """상대방 칸 → (id, 맞춘 방법). 여러 상대방이면 처음 맞는 회사 (전부는 all())"""
        got = self.all(raw)
        for pid, how in got:
            if pid:
                return pid, how
        return got[0]

    def all(self, raw):
        """상대방 칸 → [(id, 맞춘 방법)] 상대방마다. 회사로 맞춘 것은 같은 id 를 한 번만"""
        if not raw or not str(raw).strip():
            return [(None, "unnamed")]
        raw = str(raw).strip()
        if self.skip and self.skip.search(raw):
            return [(None, "skip")]
        out, seen = [], set()
        for base, inner in parties(raw):
            pid, how = self._one(raw, base, inner)
            if pid and pid in seen:
                continue
            if pid:
                seen.add(pid)
            out.append((pid, how))
        return out or [(None, "none")]

    def _one(self, raw, base, inner):
        for form in [base] + inner:
            pid, how = self._direct(form)
            if pid:
                return pid, how
        for rx_, gid in self.groups:
            if rx_.search(raw):
                return gid, "group"
        if not base or (self.hidden and self.hidden.search(base)):
            return None, "hidden"
        if self.public and self.public.search(base):
            return None, "public"
        for form in [base] + inner:
            pid = self._prefix(form)
            if pid:
                return pid, "sub"
        return None, "none"


def slim(r):
    x = r.get("x") or {}
    o = {"co": r.get("co"), "date": r.get("date"), "kind": r.get("kind")}
    if r.get("fix"):
        o["fix"] = 1  # [기재정정]: 앞서 낸 계약을 고친 공시 (금액·기간 확정, 상대방 공개 등)
    if "자회사" in (r.get("title") or ""):
        o["via"] = "자회사"  # 지주회사가 자회사 계약을 대신 공시: 비율은 자회사 매출 기준
    for k in ("party", "amt", "ratio", "what", "start", "end", "original_date", "cut_on"):
        if x.get(k) not in (None, ""):
            o[k] = x[k]
    if o["kind"] == "수주":
        o["rev"] = REV_UNKNOWN  # 매출 인식(실제 매출로 잡혔는지): 분기 보고서와 맞춰 보기 전까지는 모른다
    return o


REV_UNKNOWN = "미확인"


def status(rows, as_of=None):
    """공시일 기준으로 정정 계보와 확인된 해지의 효력일을 연결한다."""
    info = {}
    groups = defaultdict(list)
    ambiguous_corrections = set()
    order = sorted(
        ((i, r) for i, r in rows.items() if as_of is None or (r.get("date") or "") <= as_of),
        key=lambda item: (item[1].get("date") or "", item[0]),
    )
    for rcp, r in order:
        if r.get("kind") == "수주":
            groups[contract_key(r)].append((rcp, r))
    for group in groups.values():
        original, current = None, []
        for rcp, r in group:
            if not r.get("fix"):
                original = original or rcp
                current.append(rcp)
                continue
            info[rcp] = {"st": "정정본", "orig": original}
            if len(current) > 1:
                ambiguous_corrections.add(rcp)
            for previous in current:
                info[previous] = dict(info.get(previous) or {}, st="정정됨", by=rcp)
            current = [rcp]

    matches = defaultdict(list)
    for rcp, r in order:
        if r.get("kind") == "수주" and not r.get("fix") and r.get("date") and norm(r.get("party")):
            key = (r.get("co"), r.get("via"), r["date"], norm(r["party"]))
            matches[key].append(rcp)

    # 2026-12-01: 같은 회사가 그날 낸 새 계약이 딱 하나면, 상대방이 서로 어긋나지만 않으면(한쪽이 비었거나 한쪽이 다른 쪽을 포함) 잇는다.
    #   실제 90건 중 원계약 상대방을 못 읽었거나('Orsted…' ↔ 빈칸) 묶음으로 적은 경우('서울교통공사' ↔ '각 수요기관(서울교통공사,…)') 9건.
    #   '(주)금양' ↔ '한국토지주택공사' 처럼 둘 다 있고 다르면 잇지 않는다.
    by_day = defaultdict(list)
    for rcp, r in order:
        if r.get("kind") == "수주" and not r.get("fix") and r.get("date"):
            by_day[(r.get("co"), r.get("via"), r["date"])].append(rcp)

    def fits(a, b):
        return not a or not b or a in b or b in a

    linked = {}
    for rcp, r in order:
        if r.get("kind") != "수주 해지":
            continue
        original_date = r.get("original_date") or ""
        party = norm(r.get("party"))
        effective = r.get("cut_on") or ""
        disclosed = r.get("date") or ""
        key = (r.get("co"), r.get("via"), original_date, party)
        candidates = [i for i in matches.get(key, []) if (original_date, i) < (disclosed, rcp)]
        how = None
        if not candidates and original_date:
            day = [i for i in by_day.get((r.get("co"), r.get("via"), original_date), []) if (original_date, i) < (disclosed, rcp)]
            if len(day) == 1 and fits(party, norm(rows[day[0]].get("party"))):
                candidates, how = day, "공시일 유일"
        info[rcp] = {"st": "해지 공시", "cand": len(candidates)}
        if len(candidates) != 1:
            continue
        original = candidates[0]
        info[rcp] = {"st": "해지 공시", "orig": original, "m": how}
        if effective and effective >= original_date:
            info[rcp]["effective_on"] = effective
            linked[original] = (rcp, effective, max(effective, disclosed))
        elif disclosed:
            # 효력일을 못 읽어도 원계약과 이어진 해지는 해지다. 그 공시가 나온 날부터 뺀다 (그날 처음 알 수 있었다).
            info[rcp]["cut_basis"] = "공시일"
            linked[original] = (rcp, None, disclosed)

    for original, (notice, effective, cutoff) in linked.items():
        current = original
        while info.get(current, {}).get("st") == "정정됨":
            current = info[current]["by"]
            if current in ambiguous_corrections:
                break
        info.setdefault(original, {})["excluded_on"] = cutoff
        if current not in ambiguous_corrections:
            info[current] = dict(info.get(current) or {}, by=notice, effective_on=effective,
                                 cut_basis=None if effective else "공시일",
                                 excluded_on=cutoff, st="해지 예정" if as_of and cutoff > as_of else "해지됨")
    return {k: {a: b for a, b in v.items() if b is not None} for k, v in info.items()}


def merge_rows(old, new):
    """지난 공시(contracts_old)와 매시간 장부(contracts)를 접수번호로 합친다. 같은 접수번호는 장부 값이 이기되,
    장부에 비어 있는 칸은 지난 공시 쪽 값으로 채운다 (나중에 원문을 다시 읽은 해지 공시의 상대방·최초 공시일 등)."""
    out = {k: dict(v) for k, v in (old or {}).items()}
    for k, v in (new or {}).items():
        base = out.get(k) or {}
        base.update({a: b for a, b in v.items() if b not in (None, "")})
        out[k] = base
    return out


def merge_ledger(ledger, deals, today):
    """장부에 새 공시를 더한다. 이미 있는 줄은 빈칸만 채운다. 3년 지난 줄은 지운다."""
    rows = dict((ledger or {}).get("rows") or {})
    added = 0
    for r in deals:
        if r.get("kind") not in KINDS or not r.get("id") or not r.get("co"):
            continue
        new = slim(r)
        old = rows.get(r["id"])
        if old is None:
            rows[r["id"]] = new
            added += 1
        else:
            for k, v in new.items():
                if old.get(k) in (None, ""):
                    old[k] = v
    cut = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP_DAYS)).isoformat()
    rows = {k: v for k, v in rows.items() if (v.get("date") or "9999") >= cut}
    return rows, added


def contract_key(r):
    w = norm(r.get("what"))[:24]
    return (r.get("co"), norm(r.get("party")), w or r.get("start") or "")


def signed(r):
    """계약 날짜: 정정 공시면 계약 시작일(있고 더 이르면), 아니면 공시일"""
    d = r.get("date") or ""
    st = r.get("start") or ""
    if r.get("fix") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", st) and st < d:
        return st
    return d


DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def term(r):
    """(계약 시작일, 종료일, 기간 일수) — 공시에 기간이 없거나 이상하면 (None, None, 0)"""
    st, en = r.get("start") or "", r.get("end") or ""
    if not (DAY.match(st) and DAY.match(en)) or en <= st:
        return None, None, 0
    return st, en, (dt.date.fromisoformat(en) - dt.date.fromisoformat(st)).days


def counts(r, since, today):
    """이 계약을 짝 비중에 세는가: 오늘 진행 중이거나, 계약을 맺은 날(정정이면 원래 시작일)이 최근 1년 안일 때.
    짧은 계약을 자주 맺는 장비사(몇 달짜리 수주를 1년에 여러 번)도 빠지지 않고, 끝난 옛 계약을 정정 공시로 되살리지도 않는다."""
    st, en, days = term(r)
    if days and en >= today and min(st, r.get("date") or st) <= today:
        return True
    return signed(r) >= since


def ratio_of(r):
    """공시 계약의 매출 대비 비율(%). 칸이 없거나 비었거나 숫자가 아니면 None (0 으로 바꾸지 않는다, HEF-T01 F-012)."""
    v = r.get("ratio")
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def yearly(r):
    """연환산 계수: 계약 기간이 1년보다 길면 365 ÷ 기간"""
    _, _, days = term(r)
    return min(1.0, 365.0 / days) if days else 1.0


def build(rows, resolve, edges, today, window=WINDOW_DAYS, aff=None, statuses=None):
    E = set()
    for e in edges:
        E.add((e[0], e[1]))
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=window)).isoformat()
    pairs = {}
    by_co = defaultdict(lambda: {"n": 0, "amt": 0, "ratio": 0.0, "named": 0, "public": 0, "hidden": 0})
    unmatched = Counter()
    how_n = Counter()
    # 자회사가 직접 낸 공시와 같은 계약(같은 날, 같은 금액)을 지주회사가 다시 낸 것은 한 번만 센다.
    # 2026-11-28 실사: (날짜, 금액)만 보면 우연히 같은 날·같은 금액인 다른 회사 계약도 지웠다.
    #   같은 제출 회사 · 상대방이 같거나 한쪽이 비었음 · 같은 그룹(aff)일 때만 같은 계약으로 본다.
    #   (그룹만 보면 하림지주→팬오션처럼 이름으로 그룹이 안 잡히는 지주회사 재공시를 두 번 세서 상대방도 함께 본다)
    direct = defaultdict(list)
    for r in rows.values():
        if not r.get("via") and r.get("amt") and r.get("kind") == "수주" and (r.get("date") or "") <= today:
            direct[(r.get("date"), r.get("amt"))].append((r.get("co"), norm(r.get("party"))))

    def dup_of(r):
        mine = norm(r.get("party"))
        for c, pt in direct.get((r.get("date"), r.get("amt"))) or []:
            if c == r.get("co") or not mine or not pt or pt == mine or (aff and aff(c, r.get("co"))):
                return True
        return False
    if statuses is None:
        statuses = status(rows, today)
    how_n["superseded"] = sum(v["st"] == "정정됨" for v in statuses.values())
    for rcp, r in sorted(rows.items(), key=lambda kv: (kv[1].get("date") or "", kv[0])):
        if r.get("kind") != "수주" or not r.get("date") or r["date"] > today:
            continue
        st = statuses.get(rcp, {}).get("st")
        if st in ("정정됨", "해지됨") or not counts(r, since, today):
            continue
        recent = (r.get("date") or "") >= since          # 회사별 새 공시 통계(by_co)는 공시일 기준 그대로
        if r.get("via") and r.get("amt") and dup_of(r):
            how_n["dup"] += 1
            continue
        if r.get("via") and r.get("amt"):
            # 여러 지주회사가 같은 자회사 계약을 낸 경우: 먼저 낸 곳(바로 위 지주회사인 경우가 많다)만 센다
            direct[(r.get("date"), r.get("amt"))].append((r.get("co"), norm(r.get("party"))))
        co = r.get("co")
        # 2026-11-28 실사: '현대자동차 및 기아' 처럼 여러 상대방이면 모두 잇는다 (예전엔 '및' 뒤를 버렸다)
        got = resolve.all(r.get("party")) if hasattr(resolve, "all") else [resolve(r.get("party"))]
        named = [(p_, h_) for p_, h_ in got if p_ and p_ != co]
        pid, how = named[0] if named else got[0]
        how_n[how] += 1
        if r.get("kind") == "수주" and recent:
            b = by_co[co]
            b["n"] += 1
            b["amt"] += int(r.get("amt") or 0)
            rv = None if r.get("via") else ratio_of(r)
            b["ratio"] += rv or 0.0
            if not r.get("via") and rv is None:
                b["rn"] = b.get("rn", 0) + 1                      # 비율 미상 계약 수 (F-012)
            if pid and how != "group":
                b["named"] += 1
            elif how == "public":
                b["public"] += 1
            elif how in ("hidden", "unnamed", "group"):
                b["hidden"] += 1
            else:
                b["other"] = b.get("other", 0) + 1
        if how == "none" and recent:
            unmatched[r.get("party")] += 1
        # 공동 상대방: 공시에 몫이 없어서 금액·비율을 상대방 수로 똑같이 나눈다 (추정 표시 joint)
        share = 1.0 / len(named) if len(named) > 1 else 1.0
        for pid, how in named:
            key = co + ">" + pid
            p = pairs.get(key)
            d = signed(r)
            if p is None:
                p = pairs[key] = {"sup": co, "cust": pid, "n": 0, "amt": 0, "ratio": 0.0, "raw": 0.0, "max": 0.0,
                                  "first": d, "last": d, "ids": [], "what": [],
                                  "how": how, "edge": 1 if (co, pid) in E else (-1 if (pid, co) in E else 0)}
            p["n"] += 1
            p["amt"] += int((r.get("amt") or 0) * share)
            if share < 1:
                p["joint"] = 1                                # 공동 상대방 계약: 나눈 추정
            if r.get("via"):
                p["via"] = r["via"]  # 비율은 자회사 매출 기준이라 이 회사 비율 합계에 넣지 않는다
                raw = 0.0
            else:
                rv = ratio_of(r)
                if rv is None:                                    # HEF-T01 F-012: 비율 칸이 없거나 숫자가 아님 → 0% 로 세지 않고 '미상' 으로 센다
                    p["_rn"] = p.get("_rn", 0) + 1
                    raw = 0.0
                else:
                    p["_rk"] = p.get("_rk", 0) + 1                # 공시에 적힌 비율 (0 도 '적힌 값')
                    raw = rv * share
            rt = round(raw * yearly(r), 2)                       # 여러 해짜리 계약은 1년치로
            p["ratio"] = round(p["ratio"] + rt, 2)
            p["raw"] = round(p["raw"] + raw, 2)
            p["max"] = max(p["max"], rt)
            if yearly(r) < 1:
                p["yr"] = 1                                       # 연환산한 계약이 있다
            if "단가" in (r.get("what") or ""):
                p["est"] = 1                                      # 단가계약: 금액은 예상 상한
            _, en, _ = term(r)
            if en and en >= today:
                p["live"] = p.get("live", 0) + 1                  # 지금 진행 중인 계약 수
            p["last"] = max(p["last"] or "", d)
            p["seen"] = max(p.get("seen") or "", r.get("date") or "")  # 가장 최근 공시일 (정정 포함)
            p["first"] = min(p["first"] or "9999", d)
            if not r.get("fix"):
                p["new"] = max(p.get("new") or "", r.get("date") or "")  # 새 계약 공시가 마지막으로 나온 날
            p["ids"] = ([rcp] + p["ids"])[:5]
            w = (r.get("what") or "").strip()
            if w and w not in p["what"] and len(p["what"]) < 3:
                p["what"].append(w[:60])
            if how == "exact":
                p["how"] = "exact"
    for p in pairs.values():
        rk, rn = p.pop("_rk", 0), p.pop("_rn", 0)
        # rs: 비율 상태 (HEF-T01 F-012). ratio 는 '공시에 비율이 적힌 계약' 만 더한 값이라
        #   missing(모두 미상)·partial(일부 미상) 이면 ratio 를 실제 매출 의존도·현금흐름 계산에 쓰면 안 된다 (보류).
        #   via: 자회사 공시뿐이라 이 회사 비율이 없음. joint 가 있으면 공동 상대방 몫을 똑같이 나눈 추정.
        p["rs"] = "known" if rk and not rn else "partial" if rk and rn else "missing" if rn else "via"
        if rn:
            p["rn"] = rn
        if aff and aff(p["sup"], p["cust"]):
            p["aff"] = 1
        if p["raw"] == p["ratio"]:
            del p["raw"]
        p["lv"] = 3 if p["ratio"] >= 30 else 2 if p["ratio"] >= 10 else 1
        if not p["what"]:
            del p["what"]
    by_cust = defaultdict(list)
    for k, p in pairs.items():
        if p["n"]:
            by_cust[p["cust"]].append(p["sup"])
    for c, sups in by_cust.items():
        sups.sort(key=lambda s: -pairs[s + ">" + c]["ratio"])
    top = defaultdict(list)
    for k, p in sorted(pairs.items(), key=lambda kv: -kv[1]["ratio"]):
        if p["n"]:
            top[p["sup"]].append(p["cust"])
    out_co = {}
    for co, b in by_co.items():
        b["ratio"] = round(b["ratio"], 2)
        if top.get(co):
            b["top"] = top[co][:5]
        out_co[co] = b
    # 지도에 없던 짝: 매출 비중이 큰 묶음(lv) 먼저, 같은 묶음은 최근 공시 먼저.
    # 지주회사가 낸 자회사 계약은 지도에서 자회사 칸과 이어야 하므로 뺀다.
    new_pairs = sorted([k for k, p in pairs.items() if p["edge"] == 0 and p["n"] and p["how"] != "group" and not p.get("via")],
                       key=lambda k: (pairs[k]["lv"], pairs[k]["seen"], pairs[k]["ratio"]), reverse=True)
    for p in pairs.values():
        # HEF-T01 F-012 보완 (T01 재실행 SUP-UNKNOWN-DENOM): 비율이 하나도 안 적힌 짝은 ratio 를 0 이 아니라 null 로.
        # 정렬·지도에 없던 짝 순서는 위에서 0 으로 이미 끝냈다. lv(비중 묶음)도 모르므로 null
        if p.get("rs") == "missing":
            p["ratio"] = None
            p["lv"] = None
            p.pop("raw", None)
    return {
        "since": since,
        "window_days": window,
        "pairs": pairs,
        "by_co": out_co,
        "by_cust": dict(by_cust),
        "new_pairs": new_pairs,
        "unmatched": [[n, c] for n, c in unmatched.most_common(60)],
        "how": dict(how_n),
    }


def main(argv):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    companies = load(ROOT / "config/companies.json", {}) or {}
    graph = load(ROOT / "data/graph.json", {}) or {}
    alias = load(ROOT / "config/party_alias.json", {}) or {}
    deals = (load(ROOT / "data/deals.json", {}) or {}).get("rows") or []
    ledger = load(ROOT / "data/contracts.json", {}) or {}
    rows, added = merge_ledger(ledger, deals, today)
    # 손으로 채운 지난 공시 (tools/contracts_backfill.py). 같은 접수번호는 매시간 장부 쪽을 쓴다.
    old = (load(ROOT / "data/contracts_old.json", {}) or {}).get("rows") or {}
    resolve = Resolver(companies, graph.get("names") or {}, alias, graph.get("en"))
    import customers as CU  # noqa: E402  (같은 그룹 이름: SK·LG·한화·HD현대 …)
    gnames = graph.get("names") or {}

    def nm(i):
        return (companies.get(i) or {}).get("name") or (gnames.get(i) or [i])[0]

    def aff(s, c):
        gs, gc = CU.group_of(nm(s)), CU.group_of(nm(c))
        return bool(gs) and gs == gc
    all_rows = merge_rows(old, rows)            # 같은 접수번호는 장부 값, 장부 빈칸은 지난 공시 값 (다시 읽은 해지 원문 등)
    st = status(all_rows, today)
    w = build(all_rows, resolve, graph.get("edges") or [], today, aff=aff, statuses=st)
    for k, r in rows.items():                       # 장부 줄에도 칸을 붙인다 (원공시·정정·해지, 매출 인식)
        for f in ("st", "orig", "by", "m", "cand", "effective_on", "excluded_on", "cut_basis"):
            r.pop(f, None)
        r.update(st.get(k) or {})
        if r.get("kind") == "수주":
            r.setdefault("rev", REV_UNKNOWN)
    # 화면(수주·투자 목록, 짝 카드)에 나오는 공시만 싣는다 — 전체는 data/contracts.json 장부에
    shown = {r.get("id") for r in deals} | {i for p in w["pairs"].values() for i in p.get("ids") or []}
    w["status"] = {k: v for k, v in st.items() if k in shown}
    w["rev"] = REV_UNKNOWN
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save(ROOT / "data/contracts.json", {"updated": now, "keep_days": KEEP_DAYS, "rows": rows})
    import revcheck  # noqa: E402  (HEF-T01 F-006: 이 결과를 만든 입력 판)
    save(ROOT / "data/weights.json", dict(updated=now, inputs=revcheck.inputs_of(revcheck.GROUPS[0][1], ROOT), **w))
    named = sum(1 for p in w["pairs"].values() if p["n"])
    print("계약 장부 %d건 (새로 %d, 지난 공시 %d) · 회사 짝 %d개 · 지도에 없던 짝 %d개 · 못 맞춘 이름 %d개"
          % (len(rows), added, len(old), named, len(w["new_pairs"]), len(w["unmatched"])))
    print("  맞춘 방법:", json.dumps(w["how"], ensure_ascii=False))
    print("  정정·해지 칸:", json.dumps(Counter(v["st"] for v in st.values()), ensure_ascii=False),
          "· 원공시 못 찾은 정정 %d" % sum(1 for v in st.values() if v["st"] == "정정본" and not v.get("orig")))
    for k in w["new_pairs"][:5]:
        p = w["pairs"][k]
        print("  새 짝:", k, p["n"], "건", p["ratio"], "%", p["last"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
