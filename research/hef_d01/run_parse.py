"""파일 단위 체크포인트로 L1 파싱 실행. 이미 처리한 (sha256, parser_version)은 건너뛴다.

사용: python run_parse.py RAW_DIR OUT_DIR FILE [FILE ...]
"""
import json
import os
import re
import sys
import time
import resource

import polars as pl

from parse_bulk import PARSER_VERSION, parse_zip

NAME_RE = re.compile(r"^(\d{4})_(\d)Q_(BS|PL|CF|CE)_(\d{14})")


def main():
    raw_dir, out_dir, files = sys.argv[1], sys.argv[2], sys.argv[3:]
    os.makedirs(f"{out_dir}/l1", exist_ok=True)
    os.makedirs(f"{out_dir}/quarantine", exist_ok=True)
    ledger_path = f"{out_dir}/checkpoint_ledger.jsonl"
    done = set()
    if os.path.exists(ledger_path):
        for line in open(ledger_path, encoding="utf-8"):
            r = json.loads(line)
            if r["status"] == "DONE" and r["parser_version"] == PARSER_VERSION:
                done.add(r["file"])
    for f in files:
        if f in done:
            print("skip", f)
            continue
        m = NAME_RE.match(f)
        t0 = time.time()
        rec = {"file": f, "parser_version": PARSER_VERSION, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        try:
            sha, rows, q, members = parse_zip(f"{raw_dir}/{f}", m.group(3))
            rec["sha256"] = sha
            stem = f.rsplit(".", 1)[0]
            if rows:
                df = pl.DataFrame(rows, infer_schema_length=None)
                df = df.with_columns(pl.lit(int(m.group(1))).alias("file_year"), pl.lit(int(m.group(2))).alias("file_q"),
                                     pl.lit(m.group(3)).alias("statement"), pl.lit(m.group(4)).alias("file_generated"))
                p = f"{out_dir}/l1/{stem}.parquet"
                df.write_parquet(p)
                rec["parquet"] = p
            if q:
                pl.DataFrame(q, infer_schema_length=None).write_parquet(f"{out_dir}/quarantine/{stem}.parquet")
            rec.update(status="DONE", values=len(rows), quarantine=len(q), members=members,
                       secs=round(time.time() - t0, 1),
                       peak_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, rerun=False)
        except Exception as e:  # 실패는 기록하고 다음 파일로
            rec.update(status="FAILED", error=repr(e)[:500], rerun=True)
        with open(ledger_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(rec["status"], f, rec.get("values"), rec.get("quarantine"), rec.get("secs"))


if __name__ == "__main__":
    main()
