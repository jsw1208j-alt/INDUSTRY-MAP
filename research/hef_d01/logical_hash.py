"""정렬된 논리 레코드 기준 해시 (Parquet 바이너리·메타데이터 차이와 무관).

L1 values/rows/quarantine 와 L2 values/core 를 정해진 열·정렬로 직렬화해 sha256 을 낸다.
사용: python logical_hash.py L1_DIR L2_DIR  → JSON (데이터셋별 행 수·해시)
"""
import hashlib
import json
import os
import sys

import polars as pl

SPECS = {
    "l1_values": ("values", ["src_sha256", "member", "line_no", "col_index"],
                  ["src_sha256", "member", "line_no", "col_index", "role", "stock_code", "scope", "period_end",
                   "item_code", "raw_value", "value_int", "flags"]),
    "l1_rows": ("rows", ["src_sha256", "member", "line_no"], ["src_sha256", "member", "line_no", "raw_line"]),
    "l1_quarantine": ("quarantine", ["src_sha256", "member", "line_no", "col_index"],
                      ["src_sha256", "member", "line_no", "col_index", "reason", "raw_value"]),
}
L2_KEY = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "statement", "item_code", "role"]


def digest(df: pl.DataFrame, cols, h):
    s = df.select([pl.col(c).cast(pl.String).fill_null("\u0000") for c in cols])
    for chunk in s.iter_slices(200_000):
        h.update(chunk.write_csv(include_header=False, separator="\t").encode("utf-8"))


def per_file(dirpath, sort_cols, cols):
    h, n = hashlib.sha256(), 0
    files = sorted(os.listdir(dirpath)) if os.path.isdir(dirpath) else []
    # 파일명 앞 16자는 원천 sha → 원천 기준 정렬이 곧 논리 정렬
    for f in files:
        if not f.endswith(".parquet"):
            continue
        df = pl.read_parquet(os.path.join(dirpath, f), columns=cols).sort(sort_cols)
        digest(df, cols, h)
        n += df.height
    return {"rows": n, "sha256": h.hexdigest()}


def main():
    l1, l2 = sys.argv[1], sys.argv[2]
    out = {k: per_file(os.path.join(l1, d), s, c) for k, (d, s, c) in SPECS.items()}
    out["l2_values"] = per_file(os.path.join(l2, "values"), L2_KEY, L2_KEY + ["value_int", "l1_refs", "item_std"])
    core = pl.read_parquet(os.path.join(l2, "core_long.parquet"))
    ck = ["stock_code", "scope", "fy_end_month", "period_end", "report_type", "metric", "role"]
    h = hashlib.sha256()
    digest(core.sort(ck), ck + ["value_int", "item_codes"], h)
    out["core_long"] = {"rows": core.height, "sha256": h.hexdigest()}
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
