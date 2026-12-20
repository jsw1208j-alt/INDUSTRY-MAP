"""Compare a frozen 5-B plan, ledger, and Release. Never updates collection state."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
import tarfile

from replay import check_bundle, index_by, read_rows


def compare(ledger, targets, release, bundles, gaps):
    requested = index_by(read_rows(targets), "rcept_no")
    receipts = index_by(read_rows(ledger / "G5B_RECEIPT_INDEX.csv.gz"), "rcept_no")
    scoped = {key for key, row in receipts.items() if row["reprt_code"] in {"11011", "11012"}}
    plan_columns = ("corp_code", "rcept_dt", "reprt_code", "is_original", "link_status")
    divergent = [key for key in requested.keys() & scoped
                 if any(requested[key][field] != receipts[key][field] for field in plan_columns)]
    rows = read_rows(ledger / "G5B_COLLECTION_LEDGER.csv")
    finished, retried = {}, {}
    for row in rows:
        status = row["status"]
        task = row["task_type"]
        if status not in {"OK", "NO_DATA"} or task not in {"xbrl", "xbrl_recheck"}:
            continue
        receipt = row["task_key"]
        events = finished if task == "xbrl" else retried
        if receipt in events:
            raise ValueError(f"duplicate terminal {task}: {receipt}")
        events[receipt] = status
    assets = index_by(read_rows(ledger / "G5B_ASSET_MANIFEST.csv"), "asset_name")
    live_assets = index_by(json.loads(release.read_text())["assets"], "name")
    sources = index_by(read_rows(ledger / "G5B_SOURCE_MANIFEST.csv"), "raw_path")
    grouped = defaultdict(dict)
    for path, source in sources.items():
        asset = assets[source["asset_name"]]
        if source["asset_sha256"] != asset["asset_sha256"]:
            raise ValueError(f"conflicting asset hash: {path}")
        grouped[source["asset_name"]][path] = source
    raw_disagreements = [
        row["task_key"] for row in rows if row["status"] == "OK" and
        (row["raw_path"] not in sources or sources[row["raw_path"]]["sha256"] != row["sha256"])
    ]
    unknown_release = sorted(live_assets.keys() - assets.keys())
    missing_release = sorted(assets.keys() - live_assets.keys())
    size_diff = sorted(name for name in assets.keys() & live_assets.keys()
                       if int(assets[name]["asset_bytes"]) != int(live_assets[name]["size"]))
    verified_files = 0
    verified_assets = []
    bad_assets = {}
    for name in sorted(assets):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+\.tar\.gz", name):
            raise ValueError("invalid asset name")
        path = bundles / name
        if not path.is_file():
            continue
        try:
            check_bundle(path, assets[name], grouped[name])
        except (OSError, ValueError, tarfile.TarError) as error:
            bad_assets[name] = str(error)
            continue
        verified_assets.append(name)
        verified_files += len(grouped[name])
    no_data = {key for key, value in finished.items() if value == "NO_DATA"}
    classified = index_by(read_rows(ledger / "G5B_XBRL_NODATA_CLASSIFICATION.csv"), "rcept_no")
    alternatives = Counter()
    with gaps.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(["receipt", "status", "recheck", "alternate_receipts", "use_limit"])
        for receipt in sorted((no_data | (requested.keys() - finished.keys()))):
            if receipt in no_data:
                alt = classified[receipt]
                alternate = alt["alt_ok_rcept_nos"]
                alternatives[alt["alt_state"]] += 1
                recheck = retried.get(receipt, "PENDING")
                limit = ("EXACT_RECEIPT_NEEDS_VERIFICATION" if recheck == "OK" else
                         "OTHER_VINTAGE_ONLY" if alternate else "EXCLUDE_MISSING_EXACT_RECEIPT")
                writer.writerow([receipt, "NO_DATA", recheck, alternate, limit])
            else:
                writer.writerow([receipt, "NOT_DONE", "", "", "EXCLUDE_PENDING"])
    return {
        "target_receipts": len(requested),
        "target_not_derived_from_scope": len(requested.keys() - scoped),
        "scope_receipts_missing_from_target": len(scoped - requested.keys()),
        "target_field_disagreements": len(divergent),
        "unexpected_processed_receipts": len(finished.keys() - requested.keys()),
        "not_done": len(requested.keys() - finished.keys()),
        "original_attempts": dict(Counter(finished.values())),
        "recheck_attempts": dict(Counter(retried.values())),
        "no_data_recheck_pending": len(no_data - retried.keys()),
        "unexpected_recheck_receipts": len(retried.keys() - no_data),
        "no_data_alternatives": dict(alternatives),
        "unlinked_ok_source_records": len(raw_disagreements),
        "manifest_assets": len(assets),
        "manifest_files": len(sources),
        "release_assets_unlisted": unknown_release,
        "manifest_assets_unavailable": missing_release,
        "release_asset_size_disagreements": size_diff,
        "restored_assets": len(verified_assets),
        "restored_asset_names": verified_assets,
        "restored_files": verified_files,
        "restore_errors": bad_assets,
        "full_restore_completed": (len(verified_assets) == len(assets) and
                                   not (unknown_release or missing_release or size_diff)),
        "approval": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("ledger", "targets", "release_snapshot", "bundles", "local_gaps_csv"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    result = compare(args.ledger, args.targets, args.release_snapshot, args.bundles, args.local_gaps_csv)
    print(json.dumps(result, indent=2))
    values = ("target_not_derived_from_scope", "scope_receipts_missing_from_target",
              "target_field_disagreements", "unexpected_processed_receipts",
              "unlinked_ok_source_records", "unexpected_recheck_receipts", "restore_errors")
    if any(result[key] for key in values):
        return 1
    complete = (result["full_restore_completed"] and
                result["not_done"] == result["no_data_recheck_pending"] == 0)
    return 0 if complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
