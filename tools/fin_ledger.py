"""분기 손익 판본 원장 (추가 전용) → data/pit/fin_versions.json   — HEF-T01 F-007 (T02-SPEC §5 재무 원장과 같은 필드 이름)

카드의 _fin.qhist 는 같은 분기를 최신 값 하나로 덮는다(화면용). 그러면 정정 뒤 과거 조회가 원래 값을 잃는다.
이 원장은 분기마다 값이 바뀔 때마다 판본을 덧붙이고, 절대 지우거나 고치지 않는다. 과거 평가는 이 원장만 읽는다.

판본 한 줄 (v):
  p            분기 ('3Q26')
  key          회계 기준 = 원천|회계 범위|통화 ('dart|연결|KRW'). 다른 기준끼리는 섞지 않는다
  published_at 그 값을 실은 공시의 접수일 (qhist f)
  ingested_at  이 원장(또는 git 이력)이 그 값을 처음 본 날
  available_at 과거 조회 기준 시각. 처음 보는 분기·새 접수일이면 published_at,
               같은(또는 더 이른) 접수일로 값만 바뀌었으면 ingested_at (언제 공개됐는지 입증할 수 없으므로)
  basis        'published' | 'first_seen'
  revision_id  'p|key|내용해시', supersedes = 같은 분기·같은 기준의 직전 판본
  x            값 (rev·op·ni·margin …, 억 원 또는 백만 단위 — 카드와 같음)
  origin       'card@날짜' | 'git:<커밋>@날짜'

과거 조회 as_of(cid, day): 기준마다 available_at < day 인 판본 가운데 분기별 마지막 것.
  · 공시 당일 값은 쓰지 않는다 (장 마감 뒤 공시일 수 있음 — PIT-007, known_by 와 같은 규칙)
  · 같은 분기에 가용 시각이 같은 서로 다른 값이 있으면 임의로 고르지 않고 그 분기를 뺀다 (PIT_REVISION_CONFLICT)
  · 기준(key)이 여러 개면 그날 가장 최근에 나온 판본의 기준만 쓴다 (섞으면 TTM 이 틀린다)
  · mode='operational' 이면 max(available_at, ingested_at) < day (T02 OPERATIONAL_PIT)

  python tools/fin_ledger.py                 # 지금 카드로 원장 갱신 (cards.yml)
  python tools/fin_ledger.py --recover-git   # git 이력의 옛 카드에서 사라진 원본 복구 (한 번)
"""
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "pit" / "fin_versions.json"
CARDS = ROOT / "data" / "cards"
META = ("p", "f", "f0", "s")
SCHEMA = 1


def load(path=None):
    path = path or PATH                     # 호출할 때 정한다 (시험에서 PATH 를 바꿀 수 있게)
    try:
        b = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        b = None
    if not isinstance(b, dict) or b.get("schema") != SCHEMA:
        b = {"schema": SCHEMA, "cos": {}}
    b.setdefault("cos", {})
    return b


def save(book, path=None, today=None):
    path = path or PATH
    book["updated"] = str(today or dt.date.today())
    book["about"] = ("HEF-T01 F-007 분기 손익 판본 원장 (추가 전용). 과거 평가(tools/screen_eval*.py)는 이것만 읽는다. "
                     "available_at < 기준일 인 판본 중 분기별 마지막 것")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")


def vals(row):
    return {k: v for k, v in row.items() if k not in META and not k.startswith("_")}


def chash(x):
    return hashlib.sha1(json.dumps(x, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def key_of(fin):
    return "%s|%s|%s" % (fin.get("src") or "", fin.get("fs_word") or "", fin.get("cur") or "")


def record(book, cid, fin, today, origin=None):
    """카드 _fin 하나를 원장에 반영. 새로 붙인 판본 수를 돌려준다. 있는 줄은 절대 바꾸지 않는다"""
    if not isinstance(fin, dict) or not isinstance(fin.get("qhist"), list):
        return 0
    k = key_of(fin)
    today = str(today)
    vs = book["cos"].get(cid) or []
    added = 0
    for row in fin["qhist"]:
        if not isinstance(row, dict) or not row.get("p") or not row.get("f"):
            continue                                    # 접수일을 모르는 값은 가용 시각을 입증할 수 없다 (PIT-006)
        x = vals(row)
        h = chash(x)
        same = [v for v in vs if v["p"] == row["p"] and v["key"] == k]
        prev = max(same, key=lambda v: (v["available_at"], v["ingested_at"], v["n"])) if same else None
        if prev and prev["h"] == h:
            continue                                    # 지금 값과 같음 (다른 공시에 같은 숫자로 다시 실려도 정보가 늘지 않음)
        f = str(row["f"])[:10]
        if not same or all(f > v["published_at"] for v in same):
            a, basis = f, "published"
        else:
            a, basis = max(today, f), "first_seen"      # 같은(이른) 접수일로 값만 바뀜·예전 값으로 되돌아감 → 공개 시각 입증 못 함
        v = {"p": row["p"], "key": k, "published_at": f, "ingested_at": today, "available_at": a, "basis": basis,
             "h": h, "revision_id": "%s|%s|%s" % (row["p"], k, h), "supersedes": prev["revision_id"] if prev else None,
             "x": x, "origin": origin or "card@" + today, "n": len(vs)}
        vs.append(v)
        added += 1
    if added:
        book["cos"][cid] = vs                           # 판본이 하나도 없으면 빈 항목을 만들지 않는다
    return added


def qkey(p):
    try:
        return (2000 + int(p[2:4]), int(p[0]))
    except (ValueError, IndexError, TypeError):
        return (0, 0)


def as_of(book, cid, day, mode="public", why=None):
    """day 종가 때 알 수 있었던 분기 손익 → qhist 와 같은 모양의 행 목록 (분기 순). 모르면 []"""
    vs = (book.get("cos") or {}).get(cid) or []
    day = str(day)

    def avail(v):
        return max(v["available_at"], v["ingested_at"]) if mode == "operational" else v["available_at"]
    ok = [v for v in vs if avail(v) < day]
    if not ok:
        if why is not None:
            why["PIT_REVISION_MISSING"] = why.get("PIT_REVISION_MISSING", 0) + 1
        return []
    latest = max(ok, key=lambda v: (avail(v), v["n"]))
    k = latest["key"]
    by = {}
    for v in ok:
        if v["key"] == k:
            by.setdefault(v["p"], []).append(v)
    rows = []
    for p, cand in by.items():
        top = max(avail(v) for v in cand)
        last = [v for v in cand if avail(v) == top]
        if len({v["h"] for v in last}) > 1:             # 같은 시각에 다른 값 → 임의로 고르지 않는다
            if why is not None:
                why["PIT_REVISION_CONFLICT"] = why.get("PIT_REVISION_CONFLICT", 0) + 1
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
    if "--recover-git" in a:
        st = recover_git(book)
        print("git 이력 복구: 커밋 %(commits)d · 카드 판본(blob) %(blobs)d · 원장에 더한 판본 %(added)d" % st)
    n = update_from_cards(book, today)
    save(book, today=today)
    tot = sum(len(v) for v in book["cos"].values())
    multi = sum(1 for vs in book["cos"].values() for p in {v["p"] for v in vs} if sum(1 for v in vs if v["p"] == p) > 1)
    print("분기 손익 원장: 회사 %d · 판본 %d (이번 %d) · 판본이 2개 이상인 분기 %d" % (len(book["cos"]), tot, n, multi))
    return 0


if __name__ == "__main__":
    sys.exit(main())
