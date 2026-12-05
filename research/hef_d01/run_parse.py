"""파일 단위 체크포인트 실행기 v0.2.

체크포인트 키 = (원천 sha256, 파서 버전, 스키마 버전). 파일명은 키가 아니다.
건너뛰기 조건: 원장에 같은 키의 완료 기록이 있고, 기록된 모든 출력 파일이 존재하며 sha256이 일치할 때만.
저장은 원자적: 임시 파일에 쓰고 → 다시 읽어 행 수 확인 → sha256 기록 → os.replace 로 확정.

사용: python run_parse.py RAW_DIR OUT_DIR FILE [FILE ...]
"""
import hashlib
import json
import os
import re
import resource
import sys
import time

import polars as pl

from parse_bulk import PARSER_VERSION, SCHEMA_VERSION, parse_zip

NAME_RE = re.compile(r"^(\d{4})_(\d)Q_(BS|PL|CF|CE)_(\d{14})")
FINAL = ("PARSED", "PARTIAL", "RAW_ONLY")


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_ledger(path):
    """키별 마지막 기록."""
    last = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            r = json.loads(line)
            last[(r.get("sha256"), r["parser_version"], r.get("schema_version"))] = r
    return last


def outputs_valid(rec, out_dir):
    for o in rec.get("outputs", []):
        p = os.path.join(out_dir, o["path"])
        if not os.path.exists(p) or sha_file(p) != o["sha256"]:
            return False
    return True


def write_atomic(df: pl.DataFrame, out_dir: str, rel: str) -> dict:
    final = os.path.join(out_dir, rel)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    tmp = final + ".tmp"
    df.write_parquet(tmp)
    n = pl.scan_parquet(tmp).select(pl.len()).collect().item()
    if n != df.height:
        os.remove(tmp)
        raise IOError(f"row count mismatch {rel}: {n} != {df.height}")
    digest = sha_file(tmp)
    os.replace(tmp, final)
    return {"path": rel, "rows": n, "sha256": digest}


def process(raw_dir, out_dir, f, ledger_path, last):
    m = NAME_RE.match(f)
    if not m:
        raise ValueError(f"unrecognised file name {f}")
    data = open(os.path.join(raw_dir, f), "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    key = (sha, PARSER_VERSION, SCHEMA_VERSION)
    prev = last.get(key)
    if prev and prev["status"] in FINAL and outputs_valid(prev, out_dir):
        return "SKIP", prev
    t0 = time.time()
    rec = {"file": f, "sha256": sha, "parser_version": PARSER_VERSION, "schema_version": SCHEMA_VERSION,
           "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if prev:
        rec["reprocess_reason"] = "OUTPUT_MISSING_OR_CHANGED" if prev["status"] in FINAL else "PREVIOUS_" + prev["status"]
    try:
        res = parse_zip(data, f, m.group(3))
        extra = {"file_year": int(m.group(1)), "file_q": int(m.group(2)), "statement": m.group(3),
                 "file_generated": m.group(4)}
        outputs = []
        stem = f"{sha[:16]}_{f.rsplit('.', 1)[0]}"
        for part in ("rows", "values", "quarantine"):
            if res[part]:
                df = pl.DataFrame(res[part], infer_schema_length=None)
                if part == "values":
                    df = df.with_columns(pl.col("value_int").cast(pl.Int64))
                df = df.with_columns([pl.lit(v).alias(k) for k, v in extra.items()])
                outputs.append(write_atomic(df, out_dir, f"{part}/{stem}.parquet"))
        rec.update(status=res["file_status"], outputs=outputs, members=res["members"],
                   values=len(res["values"]), quarantine=len(res["quarantine"]), rows=len(res["rows"]),
                   secs=round(time.time() - t0, 1),
                   peak_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    except Exception as e:
        rec.update(status="FAILED", error=repr(e)[:1000])
    with open(ledger_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    last[key] = rec
    return rec["status"], rec


def main():
    raw_dir, out_dir, files = sys.argv[1], sys.argv[2], sys.argv[3:]
    os.makedirs(out_dir, exist_ok=True)
    ledger_path = os.path.join(out_dir, "checkpoint_ledger.jsonl")
    last = load_ledger(ledger_path)
    for f in files:
        st, rec = process(raw_dir, out_dir, f, ledger_path, last)
        print(st, f, rec.get("values"), rec.get("quarantine"), rec.get("secs"), rec.get("reprocess_reason", ""))


if __name__ == "__main__":
    main()
