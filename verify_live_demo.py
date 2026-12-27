"""Verify the 2026-12-25 demo baseline with real pinned evidence, without LLM calls."""
import argparse
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import HTTPRedirectHandler, build_opener

import config as C
import live_engine as live
import pdf_store
from restore_evidence import download, source_url

AID = "1225007336"
CODE = "688256"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ensure_source(fetch=False):
    entry = live.load_catalog(C.ROOT)[AID]
    expected = entry["pdf_sha256"]
    pages = entry["page_sha256"]
    if (entry["company_code"] != CODE or not re.fullmatch("[0-9a-f]{64}", expected)
            or not isinstance(pages, list) or len(pages) < 103):
        raise ValueError("Missing or inconsistent pins for the annual report")
    target = C.PDF / (AID + ".pdf")
    archive, kind, problem = pdf_store.load_document(AID)
    if not target.exists() and fetch:
        url = source_url(entry["source_url"], AID)
        with TemporaryDirectory() as tmp:
            candidate = Path(tmp) / target.name
            result = download(build_opener(NoRedirect()), AID, url, candidate)
            if result != "downloaded":
                raise ValueError(result)
            raw = candidate.read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError("PDF does not match the frozen manifest")
            # This validates all pages before writing the local cache.
            archive = pdf_store.build_page_archive(
                AID, pdf=candidate, trusted_pdf_sha256=expected, trusted_page_sha256=pages)
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as out:
                out.write(raw)
            kind = "downloaded and verified"
    if not archive:
        raise ValueError(f"{problem}. Supply data/pdf/{AID}.pdf or its pinned cache.")
    print(AID, kind, len(archive["pages"]), "verified pages", flush=True)


def verify_thresholds(tasks):
    from verify_pdf_metrics import values
    path = C.PDF / (AID + ".pdf")
    if not path.exists():
        print("Pinned cache only: no re-extraction from the PDF.", flush=True)
        return
    parsed = values(path, "20251231")
    if not parsed:
        raise ValueError("Consolidated income statement not found")
    numbers, pages = parsed
    rev, prev = numbers["revenue"]
    profit, prev_profit = numbers["net_profit"]
    expected = {
        "gross_margin": 100 * (1 - abs(numbers["cost"][0]) / rev),
        "revenue_yoy": 100 * (rev / prev - 1),
        "net_profit_yoy": 100 * (profit - prev_profit) / abs(prev_profit),
    }
    for task in tasks:
        key = task["metric"]
        row = {"gross_margin": "cost", "revenue_yoy": "revenue", "net_profit_yoy": "net_profit"}[key]
        if (round(expected[key], 4) != task["threshold"]
                or pages[row] != int(task["baseline"]["page"])):
            raise ValueError(f"Baseline mismatch for {key}")
        print(key, task["threshold"], "page", pages[row], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true",
                        help="Fetch only the missing sample PDF from the pinned CNINFO URL")
    args = parser.parse_args()
    try:
        ensure_source(args.download)
        now = datetime(2026, 12, 25, 23, tzinfo=live.BJ)
        tasks = live.create_tasks(C.ROOT, live.new_state(), now, [CODE])
        if len(tasks) != 3 or {t["metric"] for t in tasks} != set(live.METRICS) or any(
            t["baseline"]["ann_id"] != AID or t["prob"] is not None for t in tasks
        ):
            raise ValueError("Expected three unscored tasks backed by the pinned report")
        verify_thresholds(tasks)
    except (KeyError, OSError, ValueError, TypeError, RuntimeError) as exc:
        print(f"Real archive NOT verified: {exc}", file=sys.stderr)
        return 1
    return subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", "tests",
                            "-p", "test_live_engine.py", "-v"], cwd=C.ROOT,
                           env=dict(os.environ, THESISTRACKER_REAL_ARCHIVE="1"))


if __name__ == "__main__":
    sys.exit(main())
