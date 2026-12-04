"""1차 복원 시험에서 원본≠정정본인 건 대조 (호출 없음, 받은 zip 만).
판정: 정정본 값이 원본 XBRL 인스턴스 어디에도 (같은 숫자로) 없으면 '실제 차이', 다른 요소에 있으면 '추출 의심'(우리가 다른 항목을 집었을 수 있음).
추가로 원본에서 우리가 집은 값을 가진 요소 이름을 적는다."""
import io, json, re, sys, zipfile
from pathlib import Path
O = Path("research/m1/out")
FACT = re.compile(r"<([\w\-]+:[\w\-]+)\b([^>]*?)contextRef=\"([^\"]+)\"[^>]*>\s*(-?\d+(?:\.\d+)?)\s*</\1>")


def facts(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    inst = max((n for n in z.namelist() if n.lower().endswith(".xbrl")), key=lambda n: z.getinfo(n).file_size)
    t = z.read(inst).decode("utf-8", "replace")
    return [(m.group(1), m.group(3), m.group(4)) for m in FACT.finditer(t)]


def main(job):
    raw = Path(job.get("raw_dir", "research/m1/raw/xbrl"))
    logs = [r for f in sorted(O.glob("xbrl_restore_run*.json")) for r in json.loads(f.read_text(encoding="utf-8"))["log"]]
    out = []
    for r in logs:
        c = r.get("compare") or {}
        if c.get("verdict") != "DIFF":
            continue
        zp = raw / ("%s_%s.zip" % (r["co"], r["rcept_no"]))
        if not zp.exists():
            out.append({"co": r["co"], "period": r["period"], "rcept_no": r["rcept_no"], "판정": "zip 없음(표본 시험 값 재사용)"}); continue
        F = facts(zp.read_bytes())
        row = {"co": r["co"], "period": r["period"], "rcept_no": r["rcept_no"], "fs": c["book_fs"], "fields": {}}
        for k, (b, x) in c["fields"].items():
            if b == x:
                continue
            sb, sx = str(int(b)), str(int(x))
            hb = sorted({e for e, ctx, v in F if v.split(".")[0] == sb})
            hx = sorted({e for e, ctx, v in F if v.split(".")[0] == sx})
            row["fields"][k] = {"정정본": b, "원본": x, "비율": round(x / b, 4) if b else None,
                                "정정본 값이 원본에 있는 요소": hb, "우리가 집은 원본 값의 요소": hx}
        row["판정"] = "추출 의심" if any(v["정정본 값이 원본에 있는 요소"] for v in row["fields"].values()) else "실제 차이"
        out.append(row)
    (O / "xbrl_restore_audit.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print(Counter(r["판정"] for r in out))
    for r in out:
        if r["판정"] == "추출 의심":
            print(r["co"], r["period"], {k: (v["비율"], v["정정본 값이 원본에 있는 요소"], v["우리가 집은 원본 값의 요소"]) for k, v in r["fields"].items()})


if __name__ == "__main__":
    main({"raw_dir": sys.argv[1]} if len(sys.argv) > 1 else {})
