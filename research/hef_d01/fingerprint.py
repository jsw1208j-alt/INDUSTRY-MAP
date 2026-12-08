"""재생성 체크포인트 지문 (HEF-D01-G5A-FINAL-001 의무 5).

L2 재개 판단을 '파일이 있으면 건너뜀' 에서 '입력 데이터 해시 + 코드 해시가 같을 때만 재개' 로 바꾼다.
  입력 해시: L1_DIR/values/*.parquet 전 파일의 상대경로·크기·SHA-256 을 정렬해 합친 SHA-256 (내용 기준, 수정시각은 쓰지 않는다)
  코드 해시: L2 를 만드는 코드(build_l2.py·logical_hash.py·parse_bulk.py)와 requirements_pinned.txt 의 SHA-256
사용:  python fingerprint.py compute L1_DIR OUT.json
        python fingerprint.py check   L1_DIR STORED.json     (같으면 종료코드 0, 다르면 3 과 사유 출력)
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


def main():
    cmd, l1, path = sys.argv[1:4]
    if cmd == "compute":
        json.dump(compute(l1), open(path, "w", encoding="utf-8"), indent=1)
        return 0
    ok, why = check(l1, path)
    print("MATCH" if ok else "MISMATCH " + "; ".join(why))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
