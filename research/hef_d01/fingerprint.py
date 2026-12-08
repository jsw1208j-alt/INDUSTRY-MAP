"""재생성 체크포인트 지문 (HEF-D01-G5A-FINAL-001 의무 5).

L2 재개 판단을 '파일이 있으면 건너뜀' 에서 '입력 데이터 해시 + 코드 해시가 같을 때만 재개' 로 바꾼다.
  입력 해시: L1_DIR/values/*.parquet 전 파일의 상대경로·크기·SHA-256 을 정렬해 합친 SHA-256 (내용 기준, 수정시각은 쓰지 않는다)
  코드 해시: L2 를 만드는 코드(build_l2.py·logical_hash.py·parse_bulk.py)와 requirements_pinned.txt 의 SHA-256
G5A-REAUDIT-FIX-001 의무 3: 재개 조건에 (1) 두 번 만든 L2 의 논리 해시 비교 성공(identical==true, hash_a==hash_b),
(2) 필수 산출물 존재, (3) 산출물 SHA-256 이 기록값과 일치 를 추가한다. 하나라도 어긋나면 재개하지 않고 처음부터 다시 만든다.
사용:  python fingerprint.py compute L1_DIR OUT.json
        python fingerprint.py check   L1_DIR STORED.json     (같으면 종료코드 0, 다르면 3 과 사유 출력)
        python fingerprint.py record  RUN_DIR                (비교 성공 직후 필수 산출물 해시를 RUN_DIR/fingerprint.json 에 기록)
        python fingerprint.py resume  L1_DIR RUN_DIR         (재개 가능하면 0, 아니면 3 과 사유 출력)
"""
import hashlib
import json
import os
import sys

CODE_FILES = ("build_l2.py", "logical_hash.py", "parse_bulk.py", "requirements_pinned.txt")
HERE = os.path.dirname(os.path.abspath(__file__))


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    return h.hexdigest()


def input_hash(l1_dir):
    base = os.path.join(l1_dir, "values")
    files = sorted(f for f in os.listdir(base) if f.endswith(".parquet"))
    h = hashlib.sha256()
    for f in files:
        p = os.path.join(base, f)
        h.update(f"{f}\0{os.path.getsize(p)}\0{sha_file(p)}\n".encode())
    return h.hexdigest(), len(files)


def code_hash(code_dir=HERE):
    h = hashlib.sha256()
    parts = {}
    for f in CODE_FILES:
        d = sha_file(os.path.join(code_dir, f))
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
        why.append("코드 해시 불일치: " + ",".join(f for f in new["code_files"] if old.get("code_files", {}).get(f) != new["code_files"][f]))
    return not why, why


REQUIRED_L2 = ("core_long.parquet", "core_selected.parquet", "l2_core_wide.parquet", "scope_switches.parquet")
REQUIRED_RUN = ("hash_a.json", "hash_b.json", "hash_compare.json")


def required_paths(run):
    return [os.path.join("l2_a", f) for f in REQUIRED_L2] + list(REQUIRED_RUN)


def record(run):
    """비교 성공(identical) 확인 뒤 필수 산출물의 SHA-256 을 지문에 더한다. 비교 실패·산출물 부재면 기록하지 않고 예외."""
    why = _compare_ok(run)
    if why:
        raise SystemExit("산출물 해시 기록 불가: " + "; ".join(why))
    fp_path = os.path.join(run, "fingerprint.json")
    fp = json.load(open(fp_path, encoding="utf-8"))
    fp["outputs"] = {rel: sha_file(os.path.join(run, rel)) for rel in required_paths(run)}
    json.dump(fp, open(fp_path, "w", encoding="utf-8"), indent=1)


def _compare_ok(run):
    why = []
    for rel in required_paths(run):
        if not os.path.exists(os.path.join(run, rel)):
            why.append(f"필수 산출물 없음: {rel}")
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
            for rel in required_paths(run):
                if rec.get(rel) != sha_file(os.path.join(run, rel)):
                    why.append(f"산출물 해시 불일치: {rel}")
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
