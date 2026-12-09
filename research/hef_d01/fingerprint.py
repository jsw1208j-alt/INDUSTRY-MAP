"""재생성 체크포인트 지문 (HEF-D01-G5A-FINAL-001 의무 5).

L2 재개 판단을 '파일이 있으면 건너뜀' 에서 '입력 데이터 해시 + 코드 해시가 같을 때만 재개' 로 바꾼다.
  입력 해시: L1_DIR/values/*.parquet 전 파일의 상대경로·크기·SHA-256 을 정렬해 합친 SHA-256 (내용 기준, 수정시각은 쓰지 않는다)
  코드 해시: L2 를 만드는 코드(build_l2.py·logical_hash.py·parse_bulk.py)와 requirements_pinned.txt 의 SHA-256
G5A-REAUDIT-FIX-001 의무 3: 재개 조건에 (1) 두 번 만든 L2 의 논리 해시 비교 성공(identical==true, hash_a==hash_b),
(2) 필수 산출물 존재, (3) 산출물 SHA-256 이 기록값과 일치 를 추가한다. 하나라도 어긋나면 재개하지 않고 처음부터 다시 만든다.
CLOSEOUT-002 의무 5: 검사 범위를 실제로 쓰는 전체로 넓힌다.
  입력  L1 values/·rows/·quarantine/ 의 모든 parquet (build_l2 는 values 를, logical_hash 는 셋 다 읽는다)
  코드  build_l2.py·logical_hash.py 와 그 import 폐포 + regen_g5a.sh(비교 단계가 들어 있음) + requirements_pinned.txt
  산출물 l2_a 아래 모든 파일(하위 디렉터리 포함) + hash_a/b/compare.json. 기록된 파일 집합과 현재 집합이 다르면(누락·추가) 재개하지 않는다.
사용:  python fingerprint.py compute L1_DIR OUT.json
        python fingerprint.py check   L1_DIR STORED.json     (같으면 종료코드 0, 다르면 3 과 사유 출력)
        python fingerprint.py record  RUN_DIR                (비교 성공 직후 필수 산출물 해시를 RUN_DIR/fingerprint.json 에 기록)
        python fingerprint.py resume  L1_DIR RUN_DIR         (재개 가능하면 0, 아니면 3 과 사유 출력)
"""
import ast
import hashlib
import json
import os
import sys

CODE_FILES = ("build_l2.py", "logical_hash.py", "parse_bulk.py", "requirements_pinned.txt", "regen_g5a.sh")
CODE_ENTRY = ("build_l2.py", "logical_hash.py")
INPUT_SUBDIRS = ("values", "rows", "quarantine")
HERE = os.path.dirname(os.path.abspath(__file__))


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    return h.hexdigest()


def _tree(root):
    """root 아래 모든 파일의 상대경로(정렬)."""
    out = []
    for d, _, fs in os.walk(root):
        out += [os.path.relpath(os.path.join(d, f), root) for f in fs]
    return sorted(out)


def input_hash(l1_dir):
    h, n = hashlib.sha256(), 0
    for sub in INPUT_SUBDIRS:
        base = os.path.join(l1_dir, sub)
        if not os.path.isdir(base):
            h.update(f"{sub}\0ABSENT\n".encode())
            continue
        for rel in _tree(base):
            if not rel.endswith(".parquet"):
                continue
            p = os.path.join(base, rel)
            h.update(f"{sub}/{rel}\0{os.path.getsize(p)}\0{sha_file(p)}\n".encode())
            n += 1
    return h.hexdigest(), n


def _local_imports(path, code_dir):
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return set()
    out = set()
    for n in ast.walk(tree):
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
        for nm in names:
            f = nm.split(".")[0] + ".py"
            if os.path.exists(os.path.join(code_dir, f)):
                out.add(f)
    return out


def code_files(code_dir=HERE):
    """CODE_FILES + L2 생성 진입점의 import 폐포."""
    todo, seen = {f for f in CODE_ENTRY if os.path.exists(os.path.join(code_dir, f))}, set()
    while todo:
        f = todo.pop()
        seen.add(f)
        todo |= _local_imports(os.path.join(code_dir, f), code_dir) - seen
    return sorted(set(CODE_FILES) | seen)


def code_hash(code_dir=HERE):
    h = hashlib.sha256()
    parts = {}
    for f in code_files(code_dir):
        p = os.path.join(code_dir, f)
        d = sha_file(p) if os.path.exists(p) else "MISSING"
        parts[f] = d
        h.update(f"{f}\0{d}\n".encode())
    return h.hexdigest(), parts


def compute(l1_dir, code_dir=HERE):
    ih, n = input_hash(l1_dir)
    ch, parts = code_hash(code_dir)
    return {"input_sha256": ih, "input_files": n, "code_sha256": ch, "code_files": parts}


def check(l1_dir, stored_path, code_dir=HERE):
    """(일치 여부, 사유 목록)"""
    if not os.path.exists(stored_path):
        return False, ["지문 없음"]
    old, new = json.load(open(stored_path, encoding="utf-8")), compute(l1_dir, code_dir)
    why = []
    if old.get("input_sha256") != new["input_sha256"]:
        why.append("입력 데이터 해시 불일치")
    if old.get("code_sha256") != new["code_sha256"]:
        oc = old.get("code_files", {})
        why.append("코드 해시 불일치: " + ",".join(sorted(f for f in set(new["code_files"]) | set(oc) if oc.get(f) != new["code_files"].get(f))))
    return not why, why


# 하류(build_store·quarantine_guards·gate5a_metrics·holding_reconcile)가 읽는 L2 산출물. 파일은 존재, 디렉터리는 parquet 1개 이상.
REQUIRED_L2 = ("core_long.parquet", "core_selected.parquet", "l2_core_wide.parquet", "scope_switches.parquet", "core_conflicts.parquet")
REQUIRED_L2_DIRS = ("values", "revenue_composite", "identity_unresolved")
REQUIRED_RUN = ("hash_a.json", "hash_b.json", "hash_compare.json")


def required_paths(run):
    return [os.path.join("l2_a", f) for f in REQUIRED_L2] + list(REQUIRED_RUN)


def output_paths(run):
    """기록·대조 대상: l2_a 아래 모든 파일 + 해시 파일."""
    l2 = os.path.join(run, "l2_a")
    return ([os.path.join("l2_a", r) for r in _tree(l2)] if os.path.isdir(l2) else []) + [r for r in REQUIRED_RUN if os.path.exists(os.path.join(run, r))]


def record(run):
    """비교 성공(identical) 확인 뒤 l2_a 전체·해시 파일의 SHA-256 을 지문에 더한다. 비교 실패·산출물 부재면 기록하지 않고 예외."""
    why = _compare_ok(run)
    if why:
        raise SystemExit("산출물 해시 기록 불가: " + "; ".join(why))
    fp_path = os.path.join(run, "fingerprint.json")
    fp = json.load(open(fp_path, encoding="utf-8"))
    fp["outputs"] = {rel: sha_file(os.path.join(run, rel)) for rel in output_paths(run)}
    json.dump(fp, open(fp_path, "w", encoding="utf-8"), indent=1)


def _compare_ok(run):
    why = []
    for rel in required_paths(run):
        if not os.path.exists(os.path.join(run, rel)):
            why.append(f"필수 산출물 없음: {rel}")
    for d in REQUIRED_L2_DIRS:
        p = os.path.join(run, "l2_a", d)
        if not os.path.isdir(p) or not any(f.endswith(".parquet") for f in _tree(p)):
            why.append(f"필수 산출물 없음: l2_a/{d}/*.parquet")
    if why:
        return why
    try:
        cmp_ = json.load(open(os.path.join(run, "hash_compare.json"), encoding="utf-8"))
        a = json.load(open(os.path.join(run, "hash_a.json"), encoding="utf-8"))
        b = json.load(open(os.path.join(run, "hash_b.json"), encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"비교 파일 읽기 실패: {e}"]
    if cmp_.get("identical") is not True:
        why.append("논리 해시 비교 실패(identical 이 true 아님)")
    if a != b:
        why.append("hash_a 와 hash_b 가 다름")
    return why


def resume_check(l1_dir, run, code_dir=HERE):
    """(재개 가능 여부, 사유 목록). 지문(입력·코드) + 비교 성공 + 필수 산출물 존재 + 산출물 해시 일치."""
    ok, why = check(l1_dir, os.path.join(run, "fingerprint.json"), code_dir)
    why = list(why)
    why += _compare_ok(run)
    if not why:
        rec = json.load(open(os.path.join(run, "fingerprint.json"), encoding="utf-8")).get("outputs")
        if not rec:
            why.append("산출물 해시 기록 없음")
        else:
            now = output_paths(run)
            missing = sorted(set(rec) - set(now))
            extra = sorted(set(now) - set(rec))
            if missing:
                why.append(f"기록된 산출물 누락 {len(missing)}개: {missing[:3]}")
            if extra:
                why.append(f"기록에 없는 산출물 {len(extra)}개: {extra[:3]}")
            bad = [rel for rel in now if rel in rec and rec[rel] != sha_file(os.path.join(run, rel))]
            if bad:
                why.append(f"산출물 해시 불일치 {len(bad)}개: {bad[:3]}")
            if not any(r.startswith("l2_a" + os.sep + "values") for r in rec):
                why.append("기록 범위 부족: l2_a/values 가 기록에 없음(이전 형식 지문)")
    return not why, why


def main():
    cmd = sys.argv[1]
    if cmd == "record":
        record(sys.argv[2])
        return 0
    if cmd == "resume":
        ok, why = resume_check(sys.argv[2], sys.argv[3])
        print("MATCH" if ok else "MISMATCH " + "; ".join(why))
        return 0 if ok else 3
    l1, path = sys.argv[2:4]
    if cmd == "compute":
        json.dump(compute(l1), open(path, "w", encoding="utf-8"), indent=1)
        return 0
    ok, why = check(l1, path)
    print("MATCH" if ok else "MISMATCH " + "; ".join(why))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
