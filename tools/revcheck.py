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
    ("data/weights.json", ["data/deals.json", "data/contracts.json", "data/contracts_old.json"], ["tools/weights.py"]),
    ("data/edge_evidence.json", ["data/weights.json", "data/customers.json", "data/customers_sec.json",
                                 "config/edge_review.json", "config/core_edges.json"], ["tools/edge_evidence.py"]),
]


def digest(rel, root=ROOT):
    p = Path(root) / rel
    if not p.exists():
        return None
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
