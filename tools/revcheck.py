"""같이 만들어지는 자료 묶음의 입력 판(revision) 맞추기 (HEF-T01 F-006)

collect.yml(2시간마다)과 prices.yml(하루 2번), backfill.yml 이 모두 contracts.json·weights.json·edge_evidence.json 을
다시 만들고, 저장할 때 `git pull --rebase -X theirs` 로 다른 실행의 커밋과 합친다. 파일마다 따로 합쳐지므로
'다른 실행의 contracts.json + 이번 실행의 weights.json' 처럼 서로 다른 입력으로 만든 파일이 함께 남을 수 있었다.

  · tools/weights.py      → weights.json 의 inputs = {deals, contracts(쓴 뒤), contracts_old} 해시
  · tools/edge_evidence.py → edge_evidence.json 의 inputs = {weights, customers, customers_sec, edge_review, core_edges} 해시
  · 이 스크립트: 지금 저장소 파일 해시와 inputs 를 대조한다. 다르면(또는 inputs 가 없으면) 어긋남
      python tools/revcheck.py          # 어긋나면 종료 코드 1 (게시 차단용)
      python tools/revcheck.py --fix    # 어긋난 것부터 다시 계산(weights → edge_evidence) 후 다시 확인
  워크플로는 rebase 로 합친 직후 --fix 를 돌리고, 다시 계산한 파일을 커밋한 뒤 push 한다.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GROUPS = [
    # (출력 파일, 입력 파일들, 다시 만드는 명령)
    # HEF-T01 F-006 보완(재감사 v1.2): weights 는 그래프(이름·관계)·회사 목록·상대방 별칭도 읽는다 → 입력에 넣는다.
    # 그래프는 edge_evidence 가 기각 표시(rej)를 써 넣는 파일이라 그대로 해시하면 weights→edge_evidence→graph→weights
    # 순환이 된다. 그래서 기각 표시를 뺀 '기본 그래프'(data/graph.json#base)만 입력으로 본다.
    ("data/weights.json", ["data/deals.json", "data/contracts.json", "data/contracts_old.json", "data/graph.json#base",
                           "config/companies.json", "config/party_alias.json"], ["tools/weights.py"]),
    ("data/edge_evidence.json", ["data/weights.json", "data/customers.json", "data/customers_sec.json",
                                 "config/edge_review.json", "config/core_edges.json", "data/graph.json#base"],
     ["tools/edge_evidence.py"]),
]
WRITES = {"data/weights.json": ["data/weights.json", "data/contracts.json"],
          "data/edge_evidence.json": ["data/edge_evidence.json", "data/graph.json#rej"]}   # 각 단계가 쓰는 것 (순환 검사용)


def graph_base(g):
    """기각 표시(rej)를 뺀 그래프 — edge_evidence 가 쓰는 칸을 빼야 입력 해시가 순환하지 않는다"""
    out = dict(g)
    es = []
    for e in g.get("edges") or []:
        if len(e) > 4 and isinstance(e[4], dict) and "rej" in e[4]:
            e = list(e[:4]) + [{k: v for k, v in e[4].items() if k != "rej"}] + list(e[5:])
        es.append(e)
    out["edges"] = es
    return out


def _overlap(a, b):
    """같은 파일의 같은 부분인가 ('x.json' 전체는 'x.json#어느 부분' 과 겹친다)"""
    pa, _, xa = a.partition("#")
    pb, _, xb = b.partition("#")
    return pa == pb and (not xa or not xb or xa == xb)


def acyclic(groups=None, writes=None):
    """단계 사이 의존(A 가 쓴 것을 B 가 읽음, A≠B)에 되돌아오는 길이 없는지.
    한 단계가 자기가 쓴 파일을 읽는 것(weights 가 contracts 를 쓰고 그 뒤 해시)은 같은 단계 안이라 허용"""
    groups = groups or GROUPS
    writes = writes or WRITES
    names = [g[0] for g in groups]
    edge = {a: set() for a in names}
    for a in names:
        for b, ins, _ in groups:
            if a != b and any(_overlap(w, i) for w in writes.get(a, [a]) for i in ins):
                edge[a].add(b)
    state = {}

    def visit(n):
        if state.get(n) == 1:
            return False
        if state.get(n) == 2:
            return True
        state[n] = 1
        ok = all(visit(m) for m in edge[n])
        state[n] = 2
        return ok
    return all(visit(n) for n in names)


def digest(rel, root=ROOT):
    path, _, part = rel.partition("#")
    p = Path(root) / path
    if not p.exists():
        return None
    if part == "base":
        try:
            g = graph_base(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            return "unreadable"
        b = json.dumps(g, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(b).hexdigest()[:16]
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def inputs_of(rels, root=ROOT):
    return {r: digest(r, root) for r in rels}


def check(root=ROOT):
    """[(출력 파일, 어긋난 입력 목록)] — 비었으면 모두 맞음"""
    bad = []
    for out, ins, _ in GROUPS:
        try:
            rec = json.loads((Path(root) / out).read_text(encoding="utf-8")).get("inputs")
        except (OSError, ValueError):
            rec = None
        if not isinstance(rec, dict):
            bad.append((out, ["(inputs 없음)"]))
            continue
        cur = inputs_of(ins, root)
        diff = [r for r in ins if rec.get(r) != cur[r]]
        if diff:
            bad.append((out, diff))
    return bad


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    bad = check()
    for out, diff in bad:
        print("✗ %s 입력이 지금 파일과 다름: %s" % (out, ", ".join(diff)))
    if not bad:
        print("✓ 입력 판 일치 (%s)" % ", ".join(g[0] for g in GROUPS))
        return 0
    if "--fix" not in argv:
        return 1
    first = min(i for i, g in enumerate(GROUPS) if g[0] in {b[0] for b in bad})
    for out, _, cmd in GROUPS[first:]:          # 앞 단계가 바뀌면 뒤 단계도 다시
        print("→ 다시 계산:", " ".join(cmd))
        subprocess.run([sys.executable, *cmd], cwd=ROOT, check=True)
    bad = check()
    for out, diff in bad:
        print("✗ 다시 계산 뒤에도 어긋남: %s %s" % (out, diff))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
