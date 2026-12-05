"""분기 손익 판본 원장 (추가 전용) → data/pit/fin_versions.json   — HEF-T01 F-007 (T02-SPEC §5 재무 원장과 같은 필드 이름)

카드의 _fin.qhist 는 같은 분기를 최신 값 하나로 덮는다(화면용). 그러면 정정 뒤 과거 조회가 원래 값을 잃는다.
이 원장은 분기마다 값이 바뀔 때마다 판본을 덧붙이고, 절대 지우거나 고치지 않는다. 과거 평가는 이 원장만 읽는다.

판본 한 줄 (schema 2, HEF-T01-PLN-001 §3.2):
  p             분기 ('3Q26')
  key           회계 기준 = 원천|회계 범위|통화 ('dart|연결|KRW'). 다른 기준끼리는 섞지 않는다
  revision_id   판본 고유 식별자 'cid|p|key|r<n>' (n = 회사 안 판본 순번). 값이 같아도 다른 판본이면 다른 ID
  content_hash  값(x)의 해시. 판본 ID 와 따로 둔다 (A→B→A 에서 첫 A 와 둘째 A 는 해시만 같다)
  supersedes    같은 분기·같은 기준에서 바로 앞 판본의 revision_id
  published_at  그 값을 실은 공시의 접수일 (qhist f)
  ingested_at   이 원장(또는 git 이력)이 그 값을 처음 본 날
  src           값을 실은 공시 식별자 ['dart:<접수번호>' | 'sec:<accn>@<접수일>'] (분기 단독값은 누적 차이라 둘일 수 있다)
  pinned        src 가 있고 src 의 가장 늦은 접수일 = published_at 인가 (그 공시가 그 값을 실었음을 다시 확인할 수 있는가)
  basis         'published'  : pinned 이고, 새 분기이거나 기존 판본보다 늦은 접수일 → available_at = published_at
                'first_seen' : 그 밖 (식별자 없음 · 같은/이른 접수일로 값만 바뀜 · 처음 본 날 s 가 접수일보다 늦음)
                               → available_at = max(published_at, ingested_at 또는 s)
  evidence_at   식별자는 없지만 원천 날짜로 붙어 있던 published_at (PUBLIC_EVIDENCE 연구 모드 전용. 엄격 판정에 안 씀)
  change        'observe' (카드·git 이력에서 본 그대로) | 'restore' (원천 기록으로 과거 원본을 되살림 — pinned 필수)
  chk           원천 대조 실패 코드 [ACCOUNTING_SCOPE_MISMATCH · PERIOD_MISMATCH · SOURCE_DATE_MISMATCH]. 있으면 판정에 안 쓴다
  x             값 (rev·op·ni·margin …, 억 원 또는 백만 단위 — 카드와 같음)
  origin        'card@날짜' | 'git:<커밋>@날짜' | 'restore:<원천>@날짜'

과거 조회 as_of(cid, day, mode):
  mode='public'      available_at < day          (T02 PUBLIC_PIT — 입증된 공개 시각)
  mode='operational' max(available_at, ingested_at) < day   (T02 OPERATIONAL_PIT — 우리가 실제로 알았던 것)
  mode='evidence'    evidence_at 이 있으면 그것 < day       (PUBLIC_EVIDENCE: 역사 복원 연구 전용. 운영 백테스트로 인증하지 않는다)
  · 공시 당일 값은 쓰지 않는다 (PIT-007)
  · 같은 분기에 가용 시각이 같은 서로 다른 값이면 그 분기를 뺀다 (PIT_REVISION_CONFLICT)
  · 기준(key)이 여러 개면 그날 가장 최근에 나온 판본의 기준만 쓴다
  · chk 가 있는 판본은 쓰지 않는다 (사유 코드로 셈)

미래 정보 주입과 과거 원본 복원은 서로 다른 변경이다 (CEO 조건 5):
  · 기준일 뒤 공시(published_at ≥ day)를 덧붙여도 어느 모드에서도 그날 결과는 안 바뀐다
  · 과거 원본 복원(change='restore', ingested_at = 오늘)은 'public' 결과를 바꿀 수 있다(지식이 고쳐짐).
    'operational' 결과는 바뀌지 않는다(그때 우리는 몰랐다)

  python tools/fin_ledger.py                 # 지금 카드로 원장 갱신 (cards.yml)
  python tools/fin_ledger.py --recover-git   # git 이력의 옛 카드에서 사라진 원본 복구 (한 번)
  python tools/fin_ledger.py --migrate       # schema 1 → 2 (한 번, 옛 ID 는 old_id 로 보존)
"""
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "fin_versions.json"
CARDS = ROOT / "data" / "cards"
META = ("p", "f", "f0", "s", "src", "fs", "per", "end")
SCHEMA = 2
MODES = ("public", "operational", "evidence")


def load(path=None):
    path = path or PATH                     # 호출할 때 정한다 (시험에서 PATH 를 바꿀 수 있게)
    try:
        b = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        b = None
    if isinstance(b, dict) and b.get("schema") == 1:
        b = migrate(b)
    if not isinstance(b, dict) or b.get("schema") != SCHEMA:
        b = {"schema": SCHEMA, "cos": {}}
    b.setdefault("cos", {})
    return b


def save(book, path=None, today=None):
    path = path or PATH
    book["updated"] = str(today or dt.date.today())
    book["about"] = ("HEF-T01 F-007 분기 손익 판본 원장 (추가 전용, schema 2). 과거 평가(tools/screen_eval*.py)는 이것만 읽는다. "
                     "public: available_at < 기준일 · operational: max(available_at, ingested_at) < 기준일 · "
                     "evidence(연구 전용): evidence_at < 기준일. 원천 식별자가 없는 판본은 처음 본 날부터만 엄격 판정에 쓴다")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def vals(row):
    return {k: v for k, v in row.items() if k not in META and not k.startswith("_")}


def chash(x):
    return hashlib.sha1(json.dumps(x, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def key_of(fin, row=None):
    scope = (row or {}).get("fs") if (row or {}).get("fs") not in (None, "혼합") else None
    return "%s|%s|%s" % (fin.get("src") or "", scope or fin.get("fs_word") or "", fin.get("cur") or "")


def src_date(s):
    """'dart:20260514000123' → '2026-05-14' · 'sec:0000320193-26-000026@2026-11-03' → '2026-11-03'"""
    s = str(s or "")
    m = re.fullmatch(r"dart:(\d{4})(\d{2})(\d{2})\d{6}", s)
    if m:
        return "%s-%s-%s" % m.groups()
    m = re.fullmatch(r"sec:[0-9-]+@(\d{4}-\d{2}-\d{2})", s)
    return m.group(1) if m else None


def plabel_dart(per):
    """'2025/11014' → '3Q25' (DART 보고서 코드: 11013 1분기 · 11012 반기 · 11014 3분기 · 11011 사업)"""
    m = re.fullmatch(r"(\d{4})/(1101[1-4])", str(per or ""))
    if not m:
        return None
    return "%dQ%02d" % ({"11013": 1, "11012": 2, "11014": 3, "11011": 4}[m.group(2)], int(m.group(1)) % 100)


def plabel_sec(end):
    """기간 끝 → 달력 분기 (build_cards.cal_label 과 같은 규칙: 끝에서 45일 앞)"""
    try:
        d = dt.date.fromisoformat(str(end)[:10]) - dt.timedelta(days=45)
    except ValueError:
        return None
    return "%dQ%02d" % ((d.month - 1) // 3 + 1, d.year % 100)


def check(row, src_kind):
    """원천 대조 (회계 범위 · 기간 · 접수일). → (pinned, [실패 코드], 원천 중 가장 늦은 접수일)"""
    chk = []
    if row.get("fs") == "혼합":
        chk.append("ACCOUNTING_SCOPE_MISMATCH")         # 누적 차이의 두 보고서가 연결·별도로 다름
    want = plabel_dart(row.get("per")) if src_kind == "dart" and row.get("per") else (
        plabel_sec(row.get("end")) if src_kind == "sec" and row.get("end") else None)
    if want and want != row.get("p"):
        chk.append("PERIOD_MISMATCH")
    srcs = [x for x in (row.get("src") or []) if src_date(x)]
    pinned, last = False, None
    if srcs:
        last = max(src_date(x) for x in srcs)
        f = str(row.get("f"))[:10]
        if last >= f:
            pinned = True       # 값이 기댄 공시 중 가장 늦은 것이 공개 시각 (누적 차이의 앞 보고서가 나중에 정정된 경우 포함)
        else:
            chk.append("SOURCE_DATE_MISMATCH")         # 붙은 접수일보다 늦은 공시가 하나도 없음 — 날짜와 원천이 안 맞음
    return pinned, chk, last


def record(book, cid, fin, today, origin=None, change="observe"):
    """카드 _fin 하나를 원장에 반영. 새로 붙인 판본 수를 돌려준다. 있는 줄은 절대 바꾸지 않는다.
    change='restore' 는 원천 기록으로 과거 원본을 되살릴 때만 (pinned 아닌 행은 받지 않는다)."""
    if not isinstance(fin, dict) or not isinstance(fin.get("qhist"), list):
        return 0
    today = str(today)
    vs = book["cos"].get(cid) or []
    added = 0
    for row in fin["qhist"]:
        if not isinstance(row, dict) or not row.get("p") or not row.get("f"):
            continue                                    # 접수일을 모르는 값은 가용 시각을 입증할 수 없다 (PIT-006)
        k = key_of(fin, row)
        x = vals(row)
        h = chash(x)
        pinned, chk, last = check(row, fin.get("src"))
        f = max(str(row["f"])[:10], last or "")
        same = [v for v in vs if v["p"] == row["p"] and v["key"] == k]
        prev = max(same, key=lambda v: (v["available_at"], v["ingested_at"], v["n"])) if same else None
        fresh = seen = None
        if change == "restore":
            if not pinned or chk:
                continue                                # 복원은 원천으로 입증된 원본만
            if any(v["content_hash"] == h and v["published_at"] == f for v in same):
                continue                                # 이미 있는 원본
            a, basis = f, "published"
        else:
            if prev and prev["content_hash"] == h:
                continue                                # 지금 값과 같음
            seen = str(row.get("s") or "")[:10]         # build_cards merge_qhist: 접수일 그대로 값만 바뀐 걸 처음 본 날
            fresh = not same or all(f > v["published_at"] for v in same)
            if pinned and fresh and not chk and not (seen and seen > f):
                a, basis = f, "published"
            else:
                a, basis = max(today, f, seen), "first_seen"
        n = len(vs)
        v = {"p": row["p"], "key": k, "published_at": f, "ingested_at": today, "available_at": a, "basis": basis,
             "pinned": pinned, "src": list(row.get("src") or []), "chk": chk, "change": change,
             "content_hash": h, "revision_id": "%s|%s|%s|r%d" % (cid, row["p"], k, n),
             "supersedes": prev["revision_id"] if (prev and change == "observe") else None,
             "x": x, "origin": origin or ("card@" if change == "observe" else "restore@") + today, "n": n}
        if basis == "first_seen" and not pinned and f < a and fresh and not chk and not (seen and seen > f):
            # 새 분기·새 접수일인데 식별자만 없음 → 원천 날짜를 연구 모드 근거로 남김. 같은 접수일로 값만 바뀐 판본에는 안 준다
            # (그러면 나중에 본 값이 원래 접수일로 과거에 들어간다 — 무작위 미래 주입 시험)
            v["evidence_at"] = f
        vs.append(v)
        added += 1
    if added:
        book["cos"][cid] = vs                           # 판본이 하나도 없으면 빈 항목을 만들지 않는다
    return added


def migrate(old):
    """schema 1 → 2. 줄을 지우지 않는다. 옛 판본은 원천 식별자가 없으므로 pinned=False:
    available_at = max(published_at, ingested_at) (엄격), 옛 published 근거는 evidence_at 으로 남긴다 (연구 모드)."""
    new = {"schema": SCHEMA, "cos": {}, "migrated_from": 1}
    for cid, vs in (old.get("cos") or {}).items():
        out = []
        for v in vs:
            n = v.get("n", len(out))
            w = {"p": v["p"], "key": v["key"], "published_at": v["published_at"], "ingested_at": v["ingested_at"],
                 "available_at": max(v["available_at"], v["ingested_at"]), "basis": "first_seen",
                 "pinned": False, "src": [], "chk": [], "change": "observe", "content_hash": v.get("h"),
                 "revision_id": "%s|%s|%s|r%d" % (cid, v["p"], v["key"], n), "supersedes": None,
                 "x": v.get("x") or {}, "origin": v.get("origin"), "n": n,
                 "old_id": v.get("revision_id"), "v1_available_at": v["available_at"], "v1_basis": v.get("basis")}
            if v.get("basis") == "published" and v["published_at"] < w["available_at"]:
                w["evidence_at"] = v["published_at"]
            out.append(w)
        for i, (v, w) in enumerate(zip(vs, out)):     # 옛 ID 는 A→B→A 에서 겹칠 수 있다 → 앞쪽에서 가장 가까운 것
            prior = [o for o in out[:i] if o["old_id"] == v.get("supersedes")] if v.get("supersedes") else []
            w["supersedes"] = prior[-1]["revision_id"] if prior else None
        new["cos"][cid] = out
    return new


def qkey(p):
    try:
        return (2000 + int(p[2:4]), int(p[0]))
    except (ValueError, IndexError, TypeError):
        return (0, 0)


def avail(v, mode):
    if mode == "operational":
        return max(v["available_at"], v["ingested_at"])
    if mode == "evidence":
        return v.get("evidence_at") or v["available_at"]
    return v["available_at"]


def _bump(why, code):
    if why is not None:
        why[code] = why.get(code, 0) + 1


def as_of(book, cid, day, mode="public", why=None):
    """day 종가 때 알 수 있었던 분기 손익 → qhist 와 같은 모양의 행 목록 (분기 순). 모르면 []"""
    if mode not in MODES:
        raise ValueError(mode)
    vs = (book.get("cos") or {}).get(cid) or []
    day = str(day)
    ok = [v for v in vs if avail(v, mode) < day]
    bad = [v for v in ok if v.get("chk")]
    ok = [v for v in ok if not v.get("chk")]
    if not ok:
        _bump(why, bad[0]["chk"][0] if bad else "PIT_REVISION_MISSING")
        return []
    latest = max(ok, key=lambda v: (avail(v, mode), v["n"]))
    k = latest["key"]
    by = {}
    for v in ok:
        if v["key"] == k:
            by.setdefault(v["p"], []).append(v)
    rows = []
    for p, cand in by.items():
        top = max(avail(v, mode) for v in cand)
        last = [v for v in cand if avail(v, mode) == top]
        if len({v["content_hash"] for v in last}) > 1:   # 같은 시각에 다른 값 → 임의로 고르지 않는다
            _bump(why, "PIT_REVISION_CONFLICT")
            continue
        v = last[0]
        rows.append(dict(v["x"], p=p, f=v["published_at"]))
    return sorted(rows, key=lambda r: qkey(r["p"]))


_BOOK = {}


def book_cached(path=None):
    p = str(path or PATH)
    if p not in _BOOK:
        _BOOK[p] = load(path)
    return _BOOK[p]


def update_from_cards(book, today, cards_dir=CARDS):
    n = 0
    for p in sorted(Path(cards_dir).glob("*.json")):
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        n += record(book, p.stem, c.get("_fin"), today)
    return n


def recover_git(book, root=ROOT, rel="data/cards"):
    """git 이력의 옛 카드(qhist)를 오래된 커밋부터 원장에 넣는다. ingested_at = 그 커밋 날짜.
    같은 파일 내용(blob)은 한 번만 읽는다."""
    run = lambda *a: subprocess.run(["git", "-C", str(root)] + list(a), capture_output=True, text=True, check=True).stdout  # noqa: E731
    commits = [ln.split() for ln in run("log", "--reverse", "--format=%H %cs", "--", rel).splitlines() if ln.strip()]
    seen_blob, stats = set(), {"commits": len(commits), "blobs": 0, "added": 0}
    for sha, day in commits:
        for ln in run("ls-tree", sha, rel + "/").splitlines():
            meta, path = ln.split("\t", 1)
            blob = meta.split()[2]
            if blob in seen_blob or not path.endswith(".json"):
                continue
            seen_blob.add(blob)
            try:
                c = json.loads(run("cat-file", "-p", blob))
            except (subprocess.CalledProcessError, ValueError):
                continue
            stats["blobs"] += 1
            stats["added"] += record(book, Path(path).stem, c.get("_fin"), day, origin="git:%s@%s" % (sha[:9], day))
    return stats


def main(argv=None):
    a = argv if argv is not None else sys.argv[1:]
    today = dt.date.today().isoformat()
    book = load()
    if "--migrate" in a:
        print("schema 2 로 읽음 (옛 판본 ID 는 old_id)")
    if "--recover-git" in a:
        st = recover_git(book)
        print("git 이력 복구: 커밋 %(commits)d · 카드 판본(blob) %(blobs)d · 원장에 더한 판본 %(added)d" % st)
    n = update_from_cards(book, today)
    save(book, today=today)
    tot = sum(len(v) for v in book["cos"].values())
    multi = sum(1 for vs in book["cos"].values() for p in {v["p"] for v in vs} if sum(1 for v in vs if v["p"] == p) > 1)
    pin = sum(1 for vs in book["cos"].values() for v in vs if v.get("pinned"))
    print("분기 손익 원장: 회사 %d · 판본 %d (이번 %d) · 원천 식별 %d · 판본이 2개 이상인 분기 %d"
          % (len(book["cos"]), tot, n, pin, multi))
    return 0


if __name__ == "__main__":
    sys.exit(main())
