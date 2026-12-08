"""실행 코드·입력 파일 동결 매니페스트 (HEF-D01 G5A-REAUDIT-FIX-001 의무 7).

기존 fingerprint.py 는 L2 재개 판단용으로 L1 values 와 L2 생성 코드 4개만 봤다. 여기서는 한 번의 실행에 쓰인 것 전부를 고정한다.
  코드   : CODE_DIR 의 *.py, *.sh, requirements*.txt 전부 + (선택) 외부 코드 디렉터리(예: 연구소 M1 코드)
  입력   : name=경로 로 준 파일·디렉터리 전부의 파일별 SHA-256 (L1, M1 출력, G3, G4, 재무 판 목록, KRX 입력, 고유번호 파일 …)
  git    : HEAD, 작업 트리가 깨끗한지(미커밋 변경 없음)
사용:  python freeze.py create OUT.json CODE_DIR name=path [name=path ...]
        python freeze.py verify FROZEN.json CODE_DIR name=path [name=path ...]      (달라진 항목이 있으면 종료코드 3)
        python freeze.py outputs RUN_DIR                                             (run_manifest.json 의 산출물 해시 재검증)
"""
import hashlib
import json
import os
import subprocess
import sys

CODE_PATTERNS = (".py", ".sh")
SKIP_DIRS = {"__pycache__", ".git", "out"}


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    return h.hexdigest()


def hash_tree(path):
    """경로(파일 또는 디렉터리) → {상대경로: sha256}. 심볼릭 링크는 따라가지 않고 링크 대상 문자열을 해시한다(링크 쓰기 통과 사고 방지)."""
    if os.path.isfile(path):
        return {os.path.basename(path): sha_file(path)}
    out = {}
    for d, dirs, files in os.walk(path):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f)
            rel = os.path.relpath(p, path)
            out[rel] = "symlink:" + hashlib.sha256(os.readlink(p).encode()).hexdigest() if os.path.islink(p) else sha_file(p)
    return out


def code_tree(code_dir):
    out = {}
    for d, dirs, files in os.walk(code_dir):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            if f.endswith(CODE_PATTERNS) or (f.startswith("requirements") and f.endswith(".txt")):
                p = os.path.join(d, f)
                out[os.path.relpath(p, code_dir)] = sha_file(p)
    return out


def tree_digest(files):
    h = hashlib.sha256()
    for k in sorted(files):
        h.update(f"{k}\0{files[k]}\n".encode())
    return h.hexdigest()


def git_state(code_dir):
    def g(*a):
        r = subprocess.run(["git", "-C", code_dir, *a], capture_output=True, text=True)
        return r.stdout.rstrip("\n") if r.returncode == 0 else None
    head = (g("rev-parse", "HEAD") or "").strip() or None
    dirty = g("status", "--porcelain", "--", ".")
    return {"head": head, "clean": (dirty == "") if dirty is not None else None, "dirty_files": (dirty or "").splitlines()}


def create(code_dir, inputs):
    code = code_tree(code_dir)
    ins = {}
    for name, p in sorted(inputs.items()):
        files = hash_tree(p)
        ins[name] = {"path_kind": "dir" if os.path.isdir(p) else "file", "files": len(files), "tree_sha256": tree_digest(files), "file_sha256": files}
    return {"git": git_state(code_dir), "code": {"files": len(code), "tree_sha256": tree_digest(code), "file_sha256": code}, "inputs": ins}


def diff(frozen, code_dir, inputs):
    """동결본과 현재 상태 비교 → 달라진 항목 문자열 목록(빈 목록이면 완전 일치)."""
    now = create(code_dir, inputs)
    out = []

    def cmp(label, a, b):
        for k in sorted(set(a) | set(b)):
            if a.get(k) != b.get(k):
                out.append(f"{label}: {k} {'추가' if k not in a else '삭제' if k not in b else '변경'}")
    cmp("code", frozen["code"]["file_sha256"], now["code"]["file_sha256"])
    for name in sorted(set(frozen["inputs"]) | set(now["inputs"])):
        if name not in frozen["inputs"] or name not in now["inputs"]:
            out.append(f"input {name}: 동결본/현재 한쪽에 없음")
            continue
        cmp(f"input {name}", frozen["inputs"][name]["file_sha256"], now["inputs"][name]["file_sha256"])
    return out


def verify_outputs(run_dir):
    """run_manifest.json 의 output_sha256 이 디스크의 실제 파일과 같은지."""
    m = json.load(open(os.path.join(run_dir, "run_manifest.json"), encoding="utf-8"))
    bad = []
    for rel, sha in m["output_sha256"].items():
        p = os.path.join(run_dir, rel)
        if not os.path.exists(p):
            bad.append(f"{rel}: 없음")
        elif sha_file(p) != sha:
            bad.append(f"{rel}: 해시 불일치")
    return bad


def _parse_inputs(args):
    return dict(a.split("=", 1) for a in args)


def main():
    cmd = sys.argv[1]
    if cmd == "create":
        out, code = sys.argv[2], sys.argv[3]
        json.dump(create(code, _parse_inputs(sys.argv[4:])), open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        return 0
    if cmd == "verify":
        frozen = json.load(open(sys.argv[2], encoding="utf-8"))
        d = diff(frozen, sys.argv[3], _parse_inputs(sys.argv[4:]))
        print("MATCH" if not d else "MISMATCH\n" + "\n".join(d))
        return 0 if not d else 3
    if cmd == "outputs":
        bad = verify_outputs(sys.argv[2])
        print("MATCH" if not bad else "MISMATCH\n" + "\n".join(bad))
        return 0 if not bad else 3
    raise SystemExit("usage: create|verify|outputs")


if __name__ == "__main__":
    sys.exit(main())
