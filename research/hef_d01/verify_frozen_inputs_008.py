"""CLOSEOUT-008: re-verify frozen inputs (freeze_inputs.json) against independently obtained sources.
usage: python3 verify_frozen_inputs_008.py FREEZE_JSON OUT_JSON group=DIR [group=DIR ...] [--raw RAW_DIR SOURCE_MANIFEST_CSV]
Per group, every file listed in freeze_inputs.json is hashed in DIR (relative path) and classified match/diff/missing.
"""
import csv, hashlib, json, os, sys

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()

def main(a):
    fz, out = json.load(open(a[0])), a[1]
    res, i = {}, 2
    while i < len(a):
        if a[i] == "--raw":
            raw, man = a[i + 1], a[i + 2]; i += 3
            rows = list(csv.DictReader(open(man, encoding="utf-8-sig")))
            keys = {k.lower(): k for k in rows[0]}
            fk = next(keys[k] for k in keys if k in ("release_asset", "file", "filename", "file_name", "name", "asset"))
            hk = next(keys[k] for k in keys if "sha256" in k)
            m = {"match": 0, "diff": [], "absent_in_dir": []}
            for r in rows:
                p = os.path.join(raw, os.path.basename(r[fk]))
                if not os.path.isfile(p):
                    m["absent_in_dir"].append(r[fk]); continue
                if sha(p) == r[hk].lower():
                    m["match"] += 1
                else:
                    m["diff"].append(r[fk])
            m["manifest_rows"] = len(rows)
            res["raw_dart_bulk_vs_source_manifest"] = m
            continue
        g, d = a[i].split("=", 1); i += 1
        exp = fz["inputs"][g]["file_sha256"]
        m = {"frozen": len(exp), "match": 0, "diff": [], "missing": []}
        for rel, h in exp.items():
            p = os.path.join(d, rel)
            if not os.path.isfile(p):
                m["missing"].append(rel)
            elif sha(p) == h:
                m["match"] += 1
            else:
                m["diff"].append(rel)
        res[g] = m
    json.dump(res, open(out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: {x: (len(v) if isinstance(v, list) else v) for x, v in m.items()} for k, m in res.items()}))

if __name__ == "__main__":
    main(sys.argv[1:])
