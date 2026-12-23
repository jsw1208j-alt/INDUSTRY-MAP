"""Offline Gate 5-C receipt replay over a frozen 5-B snapshot."""
import argparse
import csv
from datetime import date, datetime
import gzip
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import re
import tarfile
from zipfile import ZipFile


def read_rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def index_by(rows, key):
    index = {}
    for row in rows:
        name = row[key]
        if name in index:
            raise ValueError(f"duplicate {key}: {name}")
        index[name] = row
    return index


def check_bundle(path, asset, members, *, keep=()):
    """Verify the archive and every member. Retain only explicitly requested bytes."""
    captured = {}
    with path.open("rb") as raw:
        if path.stat().st_size != int(asset["asset_bytes"]):
            raise ValueError(f"asset size mismatch: {path.name}")
        if file_digest(raw, "sha256").hexdigest() != asset["asset_sha256"]:
            raise ValueError(f"asset hash mismatch: {path.name}")
        raw.seek(0)
        seen = set()
        with tarfile.open(fileobj=raw, mode="r|gz") as archive:
            for member in archive:
                name = member.name
                if not member.isfile() or name in seen or name not in members:
                    raise ValueError(f"unexpected or duplicate member: {name}")
                seen.add(name)
                row = members[name]
                if member.size != int(row["bytes"]):
                    raise ValueError(f"member size mismatch: {name}")
                with archive.extractfile(member) as stream:
                    if name in keep:
                        data = stream.read()
                        captured[name] = data
                        digest = sha256(data).hexdigest()
                    else:
                        digest = file_digest(stream, "sha256").hexdigest()
                if digest != row["sha256"]:
                    raise ValueError(f"member hash mismatch: {name}")
    if seen != members.keys() or len(seen) != int(asset["n_files"]):
        raise ValueError(f"missing archive members: {path.name}")
    return captured


def select_version(rows, as_of):
    """LEGACY, comparison only. The canonical decision is canonical.decide (R6 rule).
    Treat a date-only DART filing as eligible starting the next KST day."""
    dated = []
    for row in rows:
        receipt, published = row["rcept_no"], row["rcept_dt"]
        if not re.fullmatch(r"[0-9]{14}", receipt) or published != receipt[:8]:
            raise ValueError("invalid receipt date")
        public_day = datetime.strptime(published, "%Y%m%d").date()
        if public_day < as_of:
            dated.append((public_day, row))
    if not dated:
        return "NO_VISIBLE_FILING", None
    index_by((row for _, row in dated), "rcept_no")
    latest_date = max(day for day, _ in dated)
    latest = [row for day, row in dated if day == latest_date]
    if len(latest) != 1:
        return "VERSION_ORDER_UNPROVEN", None
    candidate = latest[0]
    if "철회" in candidate["tags"]:
        return "WITHDRAWN", None
    if candidate["tags"] not in ("", "기재정정"):
        return "VERSION_EFFECT_UNPROVEN", None
    originals = [row for _, row in dated if not row["tags"]]
    if len(originals) != 1:
        return "ORIGINAL_UNPROVEN", None
    original = originals[0]
    if any(row["rcept_dt"] < original["rcept_dt"] for _, row in dated):
        return "ORIGINAL_UNPROVEN", None
    if candidate["tags"] == "기재정정" and any("철회" in row["tags"] for _, row in dated):
        return "VERSION_EFFECT_UNPROVEN", None
    return "SELECTED", candidate


def replay(ledger, bundles, *, corp, kind, period, as_of, receipt_rows=None):
    assets = index_by(read_rows(ledger / "G5B_ASSET_MANIFEST.csv"), "asset_name")
    sources = index_by(read_rows(ledger / "G5B_SOURCE_MANIFEST.csv"), "raw_path")
    receipts = read_rows(ledger / "G5B_RECEIPT_INDEX.csv.gz") if receipt_rows is None else receipt_rows
    chain = [row for row in receipts if
             (row["corp_code"], row["report_kind"], row["period"]) == (corp, kind, period)]
    status, selected = select_version(chain, as_of)
    result = dict(status=status, corp_code=corp, period=period, report_kind=kind,
                  as_of=as_of.isoformat(), receipt=None, approval=False)
    if not selected:
        return result
    receipt = selected["rcept_no"]
    result["receipt"] = receipt
    xbrl_path = f"xbrl/{receipt[:6]}/{receipt}.zip"
    if xbrl_path not in sources:
        result["status"] = "SOURCE_UNAVAILABLE"
        return result

    def read_member(name):
        rec = sources[name]
        asset_name = rec["asset_name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+\.tar\.gz", asset_name):
            raise ValueError("invalid asset name")
        asset = assets[asset_name]
        if rec["asset_sha256"] != asset["asset_sha256"]:
            raise ValueError("asset pins conflict")
        members = {p: r for p, r in sources.items() if r["asset_name"] == asset_name}
        return check_bundle(bundles / asset_name, asset, members, keep=(name,))[name]

    for row in chain:
        public_day = datetime.strptime(row["rcept_dt"], "%Y%m%d").date()
        if public_day >= as_of:
            continue
        publication = json.loads(read_member(row["source_file"]))
        matches = [x for x in publication["list"] if x["rcept_no"] == row["rcept_no"]]
        title_tags = "|".join(re.findall(r"\[([^\]]+)\]", re.match(
            r"^(?:\s*\[[^\]]+\])*", row["report_nm"]).group()))
        if title_tags != row["tags"]:
            raise ValueError("receipt index tags disagree with title")
        if len(matches) != 1 or any(matches[0][field] != row[field]
                                   for field in ("corp_code", "rcept_dt", "report_nm")):
            raise ValueError("receipt index disagrees with preserved list")
    payload = read_member(xbrl_path)
    with ZipFile(BytesIO(payload)) as original:
        names = original.namelist()
        if len(names) != len(set(names)) or original.testzip() is not None:
            raise ValueError("invalid XBRL zip")
        instances = sum(name.lower().endswith(".xbrl") for name in names)
        if not instances:
            raise ValueError("missing XBRL instance")
    result.update(status="SOURCE_VERIFIED", sha256=sha256(payload).hexdigest(),
                  zip_entries=len(names), xbrl_instances=instances)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("bundles", type=Path)
    parser.add_argument("--corp", required=True)
    parser.add_argument("--kind", default="사업보고서")
    parser.add_argument("--period", required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    result = replay(args.ledger, args.bundles, corp=args.corp, kind=args.kind,
                    period=args.period, as_of=args.as_of)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "SOURCE_VERIFIED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
