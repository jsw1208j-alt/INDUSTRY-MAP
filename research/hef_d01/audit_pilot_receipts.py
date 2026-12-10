"""Reconcile the frozen 100-company filing index against the archived DART list pages."""
import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup


def read_page(path):
    raw = path.read_bytes()
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    rows = {}
    for link in page.select("a[href*='rcpNo=']"):
        receipt, = parse_qs(urlsplit(link["href"]).query)["rcpNo"]
        cells = link.find_parent("tr").find_all("td", recursive=False)
        title = " ".join(link.stripped_strings)
        firm = re.search(r"openCorpInfoNew\('(\d+)'", str(cells[1])).group(1)
        date = cells[4].get_text(strip=True).replace(".", "")
        if receipt in rows:
            raise ValueError(f"duplicate receipt in {path.name}")
        rows[receipt] = (firm, date, "".join(title.split()))
    return hashlib.sha256(raw).hexdigest(), rows


def audit(manifest, pages):
    companies = json.loads(manifest.read_text(encoding="utf-8"))
    sources = {}
    seen = set()
    groups = defaultdict(set)
    errors = []
    for company in companies:
        firm = company["corp_code"]
        for row in company["filings"]:
            filename = f"{firm}_{row['page_start']}_{row['page_end']}_{row['page']}.html"
            if filename not in sources:
                sources[filename] = read_page(pages / filename)
            sha, entries = sources[filename]
            receipt = row["rcept_no"]
            title = "".join(row["title"].split())
            expected = (firm, row["rcept_date"], title)
            if sha != row["page_sha256"] or entries.get(receipt) != expected or receipt in seen:
                errors.append(receipt)
            seen.add(receipt)
            # Attachments and content corrections need separate lineage review.
            groups[(firm, row["rcept_date"], re.sub(r"^(?:\[[^\]]+\])+", "", title))].add(receipt)
    referenced_pages = len(sources)
    firms = {row["corp_code"] for row in companies}
    if len(firms) != len(companies):
        raise ValueError("duplicate company in pilot")
    for path in sorted(pages.glob("*.html")):
        if path.name.split("_")[0] in firms and path.name not in sources:
            sources[path.name] = read_page(path)
    extra = set().union(*(set(rows) for _, rows in sources.values())) - seen
    return {
        "companies": len(companies), "status_counts": dict(Counter(row["status"] for row in companies)),
        "referenced_pages": referenced_pages, "all_cached_pages": len(sources), "unique_receipts": len(seen),
        "mismatched_or_duplicate": errors, "extra_receipts_on_cached_pages": sorted(extra),
        "same_company_day_report_groups": [sorted(group) for group in groups.values() if len(group) > 1],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("pages", type=Path)
    args = parser.parse_args()
    result = audit(args.manifest, args.pages)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    complete = result["status_counts"] == {"COMPLETE": 100} and result["companies"] == 100
    clean = not result["mismatched_or_duplicate"] and not result["extra_receipts_on_cached_pages"]
    raise SystemExit(0 if complete and clean else 1)
