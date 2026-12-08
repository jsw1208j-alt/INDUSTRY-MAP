"""커밋·산출물 일치성 증명 (HEF-D01 G5A-REAUDIT-FIX-001 의무 7).

확인 항목 (모두 통과해야 종료 코드 0)
  1. 작업 트리가 깨끗하다(미커밋 변경 없음).
  2. 재생성 실행(run_manifest.code_head, 깨끗한 트리에서 실행됨)부터 현재 커밋까지 바뀐 파일 중 regen 이 실행하는 코드(regen_g5a.sh 와 그 import 폐포)가 없다.
     → 재생성 산출물은 현재 커밋의 코드가 만든 것과 같다.
  3. 실행 디렉터리의 산출물 SHA-256 이 run_manifest 와 같다.
  4. (선택) 저장소에 공개한 산출물 사본이 실행 디렉터리 원본과 바이트까지 같다.
  5. (선택) 후처리 매니페스트(post_manifest.json)의 코드 커밋에서 현재 커밋까지 바뀐 파일이 모두 out/ 아래뿐이다.
usage: python evidence_check.py RUN_DIR [--published OUT_DIR:RUN_SUBPATH ...] [--post POST_MANIFEST]
"""
import ast
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def git(*a, cwd=HERE):
    r = subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("git " + " ".join(a) + ": " + r.stderr.strip())
    return r.stdout


def local_imports(path, code_dir):
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = set()
    for n in ast.walk(tree):
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
        for nm in names:
            f = os.path.join(code_dir, nm.split(".")[0] + ".py")
            if os.path.exists(f):
                out.add(os.path.basename(f))
    return out


def regen_executed(code_dir):
    """regen_g5a.sh 와 거기서 실행하는 .py 의 import 폐포(상대 파일명 집합)."""
    sh = open(os.path.join(code_dir, "regen_g5a.sh"), encoding="utf-8").read()
    todo = {m for m in re.findall(r'"\$CODE/([A-Za-z0-9_]+\.py)"', sh)}
    todo |= {"requirements_pinned.txt"}
    seen = set()
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        if f.endswith(".py") and os.path.exists(os.path.join(code_dir, f)):
            todo |= local_imports(os.path.join(code_dir, f), code_dir) - seen
    return seen | {"regen_g5a.sh"}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    return h.hexdigest()


def changed_files(base, code_dir=HERE):
    top = git("rev-parse", "--show-toplevel", cwd=code_dir).strip()
    prefix = os.path.relpath(code_dir, top)
    out = git("diff", "--name-only", base, "HEAD", "--", ".", cwd=code_dir).split()
    return [os.path.relpath(os.path.join(top, f), code_dir) for f in out]


def check(run, published=(), post=None, code_dir=HERE):
    res = []
    dirty = git("status", "--porcelain", "--", ".", cwd=code_dir).splitlines()
    res.append(("1 작업 트리 깨끗함", not dirty, f"미커밋 {len(dirty)}개" if dirty else "clean"))
    m = json.load(open(os.path.join(run, "run_manifest.json"), encoding="utf-8"))
    ex = regen_executed(code_dir)
    ch = changed_files(m["code_head"], code_dir)
    hit = sorted(set(ch) & ex)
    res.append(("2 재생성 실행 코드가 실행 커밋 이후 바뀌지 않음", m.get("git_clean") is True and not hit,
                f"실행 커밋 {m['code_head'][:9]} (clean={m.get('git_clean')}), regen 실행 파일 {len(ex)}개 중 변경 {hit or '없음'}"))
    bad = [rel for rel, h in m["output_sha256"].items() if not os.path.exists(os.path.join(run, rel)) or sha(os.path.join(run, rel)) != h]
    res.append(("3 실행 산출물 해시 일치", not bad, f"{len(m['output_sha256'])}개 중 불일치 {bad[:5] or '없음'}"))
    for spec in published:
        out_dir, sub = spec.rsplit(":", 1)
        diff, n = [], 0
        for d, _, fs in os.walk(out_dir):
            for f in fs:
                src = os.path.join(run, sub, os.path.relpath(os.path.join(d, f), out_dir))
                if os.path.exists(src):
                    n += 1
                    if sha(src) != sha(os.path.join(d, f)):
                        diff.append(f)
        res.append((f"4 공개 사본 = 실행 원본 ({os.path.basename(out_dir)})", not diff and n > 0, f"비교 {n}개, 불일치 {diff or '없음'}"))
    if post:
        pm = json.load(open(post, encoding="utf-8"))
        ch2 = changed_files(pm["code_head"], code_dir)
        non_out = [f for f in ch2 if not f.startswith("out/")]
        res.append(("5 후처리 실행 커밋 이후 out/ 밖 변경 없음", pm.get("git_clean") is True and not non_out,
                    f"후처리 커밋 {pm['code_head'][:9]} (clean={pm.get('git_clean')}), 이후 변경 {len(ch2)}개 중 out/ 밖 {non_out or '없음'}"))
    return res


def main():
    run = sys.argv[1]
    pub, post = [], None
    a = sys.argv[2:]
    while a:
        if a[0] == "--published":
            pub.append(a[1]); a = a[2:]
        elif a[0] == "--post":
            post = a[1]; a = a[2:]
        else:
            raise SystemExit("usage")
    res = check(run, pub, post)
    for name, ok, note in res:
        print(("OK   " if ok else "FAIL ") + name + " — " + note)
    return 0 if all(ok for _, ok, _ in res) else 3


if __name__ == "__main__":
    sys.exit(main())
