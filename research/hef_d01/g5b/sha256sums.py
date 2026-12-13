"""G5B 산출물 해시 목록(SHA256SUMS.txt)을 만든다.

사용: python -I sha256sums.py REPO_ROOT
대상: research/hef_d01/out/gate5b_collection/ 의 모든 파일과 research/hef_d01/g5b/ 의 코드·문서.
원천 파일 자체의 해시는 G5B_SOURCE_MANIFEST.csv 에, 묶음 해시는 G5B_ASSET_MANIFEST.csv 에 있다.
"""
import hashlib, os, sys

root = sys.argv[1]
dirs = ["research/hef_d01/out/gate5b_collection", "research/hef_d01/g5b"]
out = os.path.join(root, dirs[0], "SHA256SUMS.txt")
lines = []
for d in dirs:
    for dp, dn, fn in os.walk(os.path.join(root, d)):
        dn[:] = sorted(x for x in dn if x != "__pycache__")
        for f in sorted(fn):
            p = os.path.join(dp, f)
            if os.path.abspath(p) == os.path.abspath(out):
                continue
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            lines.append(f"{h}  {os.path.relpath(p, root)}")
open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(len(lines), "files")
