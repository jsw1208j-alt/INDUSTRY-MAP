"""작업 결과를 main 에 안전하게 올리기 — HEF-T01 F-006 (HEF-T01-PLN-001 §3.4)

예전 워크플로는 `git pull --rebase -X theirs` 로 합쳤다. rebase 에서 -X theirs 는 '이번 실행 커밋이 이긴다'는 뜻이라,
다른 실행이 같은 파일에 먼저 올린 내용이 통째로 덮였다 (JSON 한 줄 파일은 파일 전체가 한 덩어리).
서로 다른 동시성 그룹의 워크플로가 실제로 같이 쓰는 파일 (git 이력 실측, 2026-12-05):
  contracts·weights·edge_evidence (뉴스·주가·백필) · deals·holdings·events/* · screen_eval (뉴스·주가)

이 스크립트의 규칙 (파일마다 정책):
  REGEN   다시 계산할 수 있는 파생 파일 → 충돌하면 원격 판을 받고, 합친 뒤 revcheck --fix 로 다시 계산
  LATER   다음 회차에 다시 계산되는 요약 파일 → 충돌하면 원격 판을 받는다 (이번 값은 버림)
  그 밖   충돌하면 이번 저장을 건너뛴다 (어느 쪽도 덮지 않음. 다음 회차가 다시 모은다)
그다음 revcheck --fix → 커밋 → revcheck(검사만) → push. push 가 거절되면(그 사이 다른 실행) 처음부터 최대 3번.

  python tools/sync_push.py [브랜치=main]      # 종료 코드: 0 올림/바뀐 것 없음/건너뜀, 1 게시 직전 불일치
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGEN = {"data/weights.json", "data/edge_evidence.json", "data/contracts.json"}
LATER = {"data/screen_eval.json", "data/screen_eval_v2.json", "data/edge_queue.json"}
SHARED = REGEN | LATER | {"data/deals.json", "data/holdings.json", "data/events/"}   # 그룹 사이 공유 (시험이 이력과 대조)
TRIES = 3


def git(*a, check=True, root=ROOT):
    r = subprocess.run(["git", "-C", str(root)] + list(a), capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(a), r.stderr.strip()))
    return r


def policy(path):
    if path in REGEN:
        return "regen"
    if path in LATER:
        return "later"
    return "skip"


def rebase(branch, root=ROOT, log=print):
    """원격 위로 rebase. 충돌은 정책대로 풀거나, 풀 수 없으면 rebase 를 취소 → (ok, 원격 판을 받은 파생 파일)"""
    git("fetch", "-q", "origin", branch, root=root)
    r = git("rebase", "origin/" + branch, check=False, root=root)
    taken = set()
    while r.returncode:
        files = [f for f in git("diff", "--name-only", "--diff-filter=U", root=root).stdout.split() if f]
        if not files:                                   # 충돌 아닌 실패
            git("rebase", "--abort", check=False, root=root)
            log("rebase 실패: %s" % r.stderr.strip()[:200])
            return False, taken
        bad = [f for f in files if policy(f) == "skip"]
        if bad:
            git("rebase", "--abort", check=False, root=root)
            log("다른 실행과 같은 파일을 고침 (%s) — 어느 쪽도 덮지 않고 이번 저장은 건너뜀" % ", ".join(bad[:5]))
            return False, taken
        for f in files:                                 # rebase 중 'ours' = 원격(이미 올라간) 쪽
            git("checkout", "--ours", "--", f, root=root)
            git("add", f, root=root)
            taken.add(f)
        r = git("-c", "core.editor=true", "rebase", "--continue", check=False, root=root)
    return True, taken


def run(branch="main", root=ROOT, log=print, revcheck=None):
    revcheck = revcheck or (lambda *a: subprocess.run([sys.executable, str(Path(root) / "tools" / "revcheck.py")] + list(a),
                                                      cwd=str(root)).returncode)
    for n in range(1, TRIES + 1):
        ok, taken = rebase(branch, root, log)
        if not ok:
            return 0
        if taken:
            log("원격 판을 받은 파생 파일: %s" % ", ".join(sorted(taken)))
        if revcheck("--fix"):
            log("입력 판을 맞추지 못해 이번 저장은 건너뜀 (섞인 판을 올리지 않음)")
            git("reset", "-q", "--hard", "origin/" + branch, root=root)
            return 0
        git("add", *sorted(REGEN), check=False, root=root)
        if git("diff", "--cached", "--quiet", check=False, root=root).returncode:
            git("commit", "-q", "-m", "입력 판 맞춤 (합친 뒤 파생 파일 다시 계산)", root=root)
        if revcheck():
            log("✗ 게시 직전 입력 판 불일치 — 올리지 않음")
            return 1
        p = git("push", "origin", "HEAD:" + branch, check=False, root=root)
        if not p.returncode:
            log("올림 (%d번째)" % n)
            return 0
        log("push 거절 (그 사이 다른 실행) — 다시 합침 %d/%d" % (n, TRIES))
    log("push 를 %d번 못 함 — 이번 저장은 건너뜀" % TRIES)
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "main"))
