"""HEF-T01 v1.2 독립 재감사 시험 27개 — 재구성판 (원본 extracted.py/retest.py 패키지는 받지 못해 보고서의 시나리오로 다시 만듦)

  python tools/verify/t01_v12_retest.py <저장소 경로> <라벨> <결과 csv>

같은 스크립트를 수정 전(main)·수정 후(브랜치) 저장소에 돌려 비교한다. 각 시험은 그 저장소의 코드를 직접 부른다
(발췌가 아니라 실제 모듈). 새 API 가 없는 옛 코드에서는 옛 API 로 같은 시나리오를 돌린다.
재감사 보고서가 실패로 적은 8건: C01·C02(F-003) · C03(F-007) · C06·C07(F-011) · C13(F-009) · C15(F-002) · C17(F-004)
"""
import contextlib
import copy
import csv
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

root, label, out = sys.argv[1], sys.argv[2], sys.argv[3]
root = os.path.abspath(root)
sys.path.insert(0, os.path.join(root, "tools"))
sys.path.insert(0, root)
os.chdir(root)
CASES = []


def case(cid, defect, what, audit):
    def deco(fn):
        CASES.append((cid, defect, what, audit, fn))
        return fn
    return deco


def mod(name):
    return importlib.import_module(name)


# ── F-003
def _per_old_or_new(rows, day, price=50000, ni=100.0):
    """그날 PER (모르면 보류 사유). 새 코드: pit_shares.basis, 옛 코드: check → 허용이면 '지금' 주식 수"""
    PS = mod("pit_shares")
    if hasattr(PS, "basis"):
        b = PS.basis(rows, day, pb={"monitored_since": {"x": "2026-12-04"}, "events": {}}, cid="x")
        return round(price * b["issued"] / (ni * 1e8), 4) if b["ok"] else b["why"]
    ok, why = PS.check(rows, day)
    return round(price * rows[-1]["n"] / (ni * 1e8), 4) if ok else why


BASE = [{"t": "2024-11-14", "end": "2024-09-30", "n": 1_000_000, "issued": 1_000_000, "src": "dart"}]


@case("C01", "F-003", "미래 주식 수 1M→2M 주입 시 과거 적격성·PER 불변", "FAIL")
def c01():
    a = _per_old_or_new(BASE, "2025-01-02")
    b = _per_old_or_new(BASE + [{"t": "2027-03-15", "end": "2026-12-31", "n": 2_000_000, "issued": 2_000_000, "src": "dart"}], "2025-01-02")
    return a == b, "%s → %s" % (a, b)


@case("C02", "F-003", "미래 1% 증자 1M→1.01M 주입 시 과거 E/P 불변", "FAIL")
def c02():
    a = _per_old_or_new(BASE, "2025-01-02")
    b = _per_old_or_new(BASE + [{"t": "2027-03-15", "end": "2026-12-31", "n": 1_010_000, "issued": 1_010_000, "src": "dart"}], "2025-01-02")
    return a == b, "%s → %s" % (a, b)


# ── F-007
@case("C03", "F-007", "같은 분기 최초 200 → 같은 접수일 정정 120: 과거 조회가 [200] 유지", "FAIL")
def c03():
    E = mod("screen_eval")
    try:
        FL = mod("fin_ledger")
    except ImportError:
        FL = None
    first = {"src": "dart", "fs_word": "연결", "cur": "KRW", "qhist": [{"p": "1Q26", "f": "2026-05-14", "ni": 200.0}]}
    later = copy.deepcopy(first)
    later["qhist"][0]["ni"] = 120.0
    if FL is not None:
        book = {"schema": FL.SCHEMA, "cos": {}}
        FL.record(book, "x", first, "2026-05-20")
        FL.record(book, "x", later, "2026-07-03")
        got = [r["ni"] for r in FL.as_of(book, "x", "2026-06-01")]
    else:
        import build_cards as bc
        merged = bc.merge_qhist(copy.deepcopy(later), first, today="2026-07-03")
        got = [r["ni"] for r in merged["qhist"] if E.known_by(r, "2026-06-01")]
    return got == [200.0], str(got)


@case("C04", "F-007", "fin_snap strict: seen 없는 값은 쓰지 않음", "PASS")
def c04():
    FS = mod("fin_snap")
    rows = [{"t": "2026-05-14", "end": "1Q26", "ttm": {"cfo": 1.0}}]
    return FS.as_of(rows, "2026-06-01", strict=True) == [], str(FS.as_of(rows, "2026-06-01", strict=True))


@case("C05", "F-007", "known_by: 접수일 당일·그 뒤 값은 그날 모름", "PASS")
def c05():
    E = mod("screen_eval")
    r = {"p": "1Q26", "f": "2026-05-14", "ni": 1}
    return (not E.known_by(r, "2026-05-14")) and E.known_by(r, "2026-05-15") and not E.known_by(r, "2026-05-01"), "당일 %s · 다음날 %s" % (
        E.known_by(r, "2026-05-14"), E.known_by(r, "2026-05-15"))


# ── F-011
def _graph(meta):
    return {"names": {"a": ["A"], "b": ["B"], "c": ["C"]}, "edges": [["a", "b", "부품", ["semi"], dict(meta)]]}


def _G(SR, g, as_of, base=None):
    """구성 판본 원장이 있는 판(PLN-001 뒤)이면 '기존 관계(base)는 예전부터 알던 것', 나중 변화는 그 날짜로 원장에 덧붙여
    같은 의도로 부른다. 원장이 없는 옛 판이면 예전처럼 부른다"""
    try:
        CFG = mod("cfg_ledger")
    except Exception:  # noqa: BLE001
        return SR.Graph(g, as_of=as_of)
    import json as _j
    pit = CFG.ledger_for(base or _graph({}), "2024-01-01")
    CFG.update(pit, CFG.snapshot(lambda rel: _j.dumps(g) if rel == "data/graph.json" else None), "2026-11-25")
    return SR.Graph(g, as_of=as_of, pit=pit)


@case("C06", "F-011", "미래(결정일 2026-11-25) 기각이 2025-06-01 그래프 관계를 지우지 않음", "FAIL")
def c06():
    SR = mod("spreadrules")
    outs = _G(SR, _graph({"rej": "2026-11-25"}), "2025-06-01").outs.get("a") or []
    return len(outs) == 1, "관계 %d" % len(outs)


@case("C07", "F-011", "가용 시각이 미래인 관계를 넣어도 그날 관계 수 불변", "FAIL")
def c07():
    SR = mod("spreadrules")
    g = _graph({})
    g["edges"].append(["a", "c", "부품", ["semi"], {"avail": "2026-03-01"}])
    n = len(_G(SR, g, "2025-06-01").outs.get("a") or [])
    return n == 1, "관계 %d" % n


@case("C08", "F-011", "D+1 반대 사실이 D+0 직접 증거를 바꾸지 않음 (past_only)", "PASS")
def c08():
    SR = mod("spreadrules")
    f1 = {"date": "2026-11-10", "companies": ["b"], "tone": "up", "impact": [{"co": "b", "dir": "up"}]}
    f2 = {"date": "2026-11-11", "companies": ["b"], "tone": "down", "impact": [{"co": "b", "dir": "down"}]}
    f0 = {"id": "z", "date": "2026-11-10"}                       # D+0 에 채점하는 다른 사실
    f1["id"], f2["id"] = "f1", "f2"
    a = SR.direct_fn([f1], past_only=True)("b", f0)
    b = SR.direct_fn([f1, f2], past_only=True)("b", f0)
    return a == b == "up", "%s / %s" % (a, b)


@case("C09", "F-011", "D+5 승격이 D+0 사실 상태를 바꾸지 않음", "PASS")
def c09():
    SR = mod("spreadrules")
    f = [{"id": "x", "date": "2026-11-10"}]
    conf = {"rows": {"x": {"by": "dart", "at": "2026-11-15T01:00:00Z"}}}
    got = SR.apply_confirms(f, conf, as_of="2026-11-10")[0]
    return not got.get("promoted") and not got.get("dart"), str({k: got.get(k) for k in ("promoted", "dart")})


# ── F-009
@case("C10", "F-009", "실제 검수 기록: 승인 41줄(고유 41) 보존", "PASS")
def c10():
    ER = mod("edge_review")
    r = ER.load()
    keys = {ER.key(x) for x in r["ok"]}
    return len(r["ok"]) == 41 and len(keys) == 41, "승인 %d · 고유 %d" % (len(r["ok"]), len(keys))


def _tmp(text):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "edge_review.json")
    open(p, "w", encoding="utf-8").write(text)
    return p


@case("C11", "F-009", "JSON 두 덩어리를 이어 붙인 파일은 멈춤", "PASS")
def c11():
    ER = mod("edge_review")
    one = json.dumps({"ok": [{"sup": "a", "cust": "b"}], "rej": []})
    try:
        ER.load(_tmp(one + "\n" + one))
        return False, "통과됨"
    except ER.BrokenReview:
        return True, "BrokenReview"


@case("C12", "F-009", "정상 입력은 그대로 보존", "PASS")
def c12():
    ER = mod("edge_review")
    d = {"ok": [{"sup": "a", "cust": "b", "at": "2026-11-25"}], "rej": []}
    r = ER.load(_tmp(json.dumps(d)))
    return r == {"ok": d["ok"], "rej": []}, str(len(r["ok"]))


@case("C13", "F-009", "빈 객체 {} 는 빈 기록으로 통과시키지 않음", "FAIL")
def c13():
    ER = mod("edge_review")
    try:
        r = ER.load(_tmp("{}"))
        return False, "빈 기록으로 통과: %s" % r
    except ER.BrokenReview:
        return True, "BrokenReview"


# ── F-002 (node)
def _node(js):
    p = subprocess.run(["node", "--input-type=module", "-e", js], cwd=root, capture_output=True, text=True)
    return p.returncode, (p.stdout.strip().splitlines() or [""])[-1], p.stderr[-300:]


@case("C14", "F-002", "중첩 출처의 구글 뉴스 주소만 빠지고 사실 문장은 남음", "PASS")
def c14():
    data = {"chains": {"x": {"facts": [{"id": "f", "text": "사실", "sources": [{"name": "구글", "url": "https://news.google.com/rss/a"},
                                                                         {"name": "DART", "url": "https://dart.fss.or.kr/x"}]}]}}}
    rc, o, e = _node("import('./build_public.mjs').then(m=>console.log(JSON.stringify(m.stripGoogle(%s).data)))" % json.dumps(data))
    d = json.loads(o) if rc == 0 and o else {}
    f = (((d.get("chains") or {}).get("x") or {}).get("facts") or [{}])[0]
    return f.get("text") == "사실" and [s["name"] for s in f.get("sources") or []] == ["DART"], o[:120] or e


@case("C15", "F-002", "평면 주소 칸이 있는 본문 행이 조용히 통째로 사라지지 않음", "FAIL")
def c15():
    data = {"facts": [{"id": "f1", "text": "삼성 수주", "co": "sec", "url": "https://news.google.com/rss/x"}]}
    rc, o, e = _node("import('./build_public.mjs').then(m=>{const r=m.stripGoogle(%s);console.log(JSON.stringify({d:r.data,u:r.unknown||null}))})" % json.dumps(data))
    d = json.loads(o) if rc == 0 and o else {}
    kept = bool((d.get("d") or {}).get("facts"))
    flagged = bool(d.get("u"))
    return kept or flagged, "남음=%s · 빌드 차단 대상으로 잡힘=%s" % (kept, flagged)


# ── F-004 (v2.html 의 함수를 그대로 떼어 node 로)
def _sig_js():
    h = open(os.path.join(root, "v2.html"), encoding="utf-8").read()
    fns = []
    for name in ("fnv1a", "contentSig", "dataSig"):
        m = re.search(r"function %s\(.*?\n" % name, h)
        fns.append(m.group(0))
    return "\n".join(fns)


@case("C16", "F-004", "설정: 개수는 같고 이름만 바뀌면 서명이 바뀜", "PASS")
def c16():
    js = _sig_js() + "console.log(contentSig({chains:[{id:'a',title:'X'}]}) !== contentSig({chains:[{id:'a',title:'Y'}]}))"
    p = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    return p.stdout.strip() == "true", p.stdout.strip() or p.stderr[-200:]


@case("C17", "F-004", "updated 가 같은 자료의 내용이 바뀌면 서명이 바뀜", "FAIL")
def c17():
    js = _sig_js() + "console.log(dataSig({updated:'t',a:1}) !== dataSig({updated:'t',a:2}))"
    p = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    return p.stdout.strip() == "true", p.stdout.strip() or p.stderr[-200:]


# ── F-005
def _health(total, failed=0):
    import datetime as dt
    ad = mod("auto_digest")
    at = ad.now_utc()
    per = [total // 12 + (1 if i < total % 12 else 0) for i in range(12)]
    runs = [{"at": (at - dt.timedelta(hours=26 + 2 * k)).isoformat(timespec="seconds"), "published": 0, "dropped": 0, "failed": 0} for k in (2, 1, 0)]
    runs += [{"at": (at - dt.timedelta(hours=2 * (11 - i))).isoformat(timespec="seconds"), "published": n, "dropped": 0, "failed": failed}
             for i, n in enumerate(per)]
    d = tempfile.mkdtemp()
    p = os.path.join(d, "h.json")
    json.dump({"runs": runs}, open(p, "w"))
    old = ad.HEALTH
    ad.HEALTH = p
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return ad.main(["--health"])
    finally:
        ad.HEALTH = old


for _i, _n in enumerate((0, 29, 30, 31)):
    case("C%02d" % (18 + _i), "F-005", "하루 %d건: 건수만으로는 실패 아님" % _n, "PASS")(
        (lambda n: (lambda: (_health(n) == 0, "종료 %s" % _health(n))))(_n))


@case("C22", "F-005", "3회 연속 실패·게시 0건은 고장으로 잡음", "PASS")
def c22():
    rc = _health(0, failed=2)
    return rc == 1, "종료 %s" % rc


# ── F-006
@case("C23", "F-006", "실제 weights·edge_evidence 입력 판 일치 (예정된 첫 --fix 를 사본에서 돌린 뒤)", "PASS")
def c23():
    RC = mod("revcheck")
    if not RC.check():
        return True, "이미 일치"
    tmp = tempfile.mkdtemp()
    for rel in ("data", "config", "tools"):
        shutil.copytree(os.path.join(root, rel), os.path.join(tmp, rel))
    p = subprocess.run([sys.executable, "tools/revcheck.py", "--fix"], cwd=tmp, capture_output=True, text=True)
    q = subprocess.run([sys.executable, "tools/revcheck.py"], cwd=tmp, capture_output=True, text=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return q.returncode == 0, "저장소 그대로는 불일치(새 입력 목록) → 사본 --fix 후 %s" % q.stdout.strip()[:80]


@case("C24", "F-006", "그래프 관계가 바뀌면 입력 판 불일치로 잡음", "FAIL")
def c24():
    RC = mod("revcheck")
    tmp = tempfile.mkdtemp()
    for _, ins, _c in RC.GROUPS:
        for r in ins:
            pth = os.path.join(tmp, r.partition("#")[0])
            os.makedirs(os.path.dirname(pth), exist_ok=True)
            if not os.path.exists(pth):
                open(pth, "w").write(json.dumps({"rows": {}, "f": r}))
    g = os.path.join(tmp, "data/graph.json")
    open(g, "w").write(json.dumps({"names": {}, "edges": [["a", "b", "x", [], {}]]}))
    for o, ins, _c in RC.GROUPS:
        os.makedirs(os.path.dirname(os.path.join(tmp, o)), exist_ok=True)
        open(os.path.join(tmp, o), "w").write(json.dumps({"inputs": RC.inputs_of(ins, tmp)}))
    open(g, "w").write(json.dumps({"names": {}, "edges": [["a", "b", "x", [], {}], ["a", "c", "y", [], {}]]}))
    bad = RC.check(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    return bool(bad), str(bad)[:120]


# ── F-012·F-013·F-010
@case("C25", "F-012", "실제 가중치: 비율 원천 없으면 lv·ratio 빈값, 나머지 lv 1~3", "PASS")
def c25():
    w = json.load(open("data/weights.json", encoding="utf-8"))
    bad = [k for k, p in w["pairs"].items() if (p.get("rs") == "missing" and (p.get("lv") is not None or p.get("ratio") is not None))
           or (p.get("rs") != "missing" and p.get("lv") not in (1, 2, 3))]
    miss = sum(1 for p in w["pairs"].values() if p.get("rs") == "missing")
    return not bad, "쌍 %d · 비율 결측 %d · 위반 %d" % (len(w["pairs"]), miss, len(bad))


@case("C26", "F-013", "근거 등급 집계: 관계선 수·방향 쌍 수와 저장 집계 일치", "PASS")
def c26():
    ev = json.load(open("data/edge_evidence.json", encoding="utf-8"))
    g = json.load(open("data/graph.json", encoding="utf-8"))
    n_edges = len(g["edges"])
    cnt = sum((ev.get("count") or {}).values())
    pp = ev.get("pairs") or {}
    pairs = sum(v for k, v in pp.items() if k != "total")
    uniq = len({(e[0], e[1]) for e in g["edges"]})
    return cnt == n_edges and pairs == pp.get("total") == uniq, "관계선 %d=count %d · 방향 쌍 %d=pairs %d(total %s)" % (
        n_edges, cnt, uniq, pairs, pp.get("total"))


@case("C27", "F-010", "map2 생성기 출력 = 저장소 map2.html (SHA-256)", "PASS")
def c27():
    import hashlib
    tmp = tempfile.mkdtemp()
    p = subprocess.run([sys.executable, "tools/make_map2.py", "--out", os.path.join(tmp, "m.html")], capture_output=True, text=True)
    gen = os.path.join(tmp, "m.html")
    if p.returncode or not os.path.exists(gen):
        import test_make_map2  # noqa: F401  (생성기 인자가 다르면 그 시험의 방식으로)
        r = subprocess.run([sys.executable, "-m", "unittest", "-q", "test_make_map2.py"], capture_output=True, text=True)
        return r.returncode == 0, "test_make_map2 " + (r.stderr.strip().splitlines() or [""])[-1]
    a = hashlib.sha256(open(gen, "rb").read()).hexdigest()
    b = hashlib.sha256(open("map2.html", "rb").read()).hexdigest()
    return a == b, a[:12] + " / " + b[:12]


rows = []
for cid, defect, what, audit, fn in CASES:
    try:
        ok, obs = fn()
    except Exception as e:  # noqa: BLE001
        ok, obs = False, "오류 %s: %s" % (type(e).__name__, str(e)[:120])
    rows.append({"case": cid, "defect": defect, "scenario": what, "audit_v1.2": audit, "label": label,
                 "result": "PASS" if ok else "FAIL", "observed": obs})
with open(out, "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print(label, "PASS %d / %d" % (sum(r["result"] == "PASS" for r in rows), len(rows)),
      "FAIL:", [r["case"] for r in rows if r["result"] != "PASS"])
