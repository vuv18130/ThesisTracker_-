"""Offline source-evidence audit for archived result JSONs. Does not assess entailment."""
import argparse
from collections import Counter
import json
from pathlib import Path

import config as C
from pdf_store import verify_evidence_detail


def check(runs: Path) -> dict:
    rows = []
    timing = Counter()
    for result in sorted(runs.glob("*/*/result.json")):
        run = json.loads(result.read_text("utf-8-sig"))
        ev_bank = run.get("cited_evidence", {})
        for h in run.get("history", []):
            for eid in h.get("evidence", []):
                ev = ev_bank.get(eid, {})
                publ = ev.get("publish_date")
                date = h.get("as_of")
                if not isinstance(publ, str) or not isinstance(date, str):
                    timing["missing_date_or_evidence"] += 1
                elif publ[:10] > date[:10]:
                    timing["future"] += 1
                else:
                    timing["not_later_than_prediction_date"] += 1
        for eid, ev in ev_bank.items():
            rows.append({"run": result.parent.parent.name, "company_code": run.get("code"),
                         "evidence_id": eid, "announcement_id": ev.get("ann_id"), "page": ev.get("page"),
                         **verify_evidence_detail(ev)})
    return {"total": len(rows), "result_unit": "evidence ID within each (run, company) file",
            "by_status": dict(Counter(row["status"] for row in rows)),
            "by_method": dict(Counter(row["method"] for row in rows)),
            "citation_dates": {"unit": "citation per historical prediction, date-level only",
                               "counts": dict(timing)},
            "source_kinds": dict(Counter(row["source_kind"] for row in rows)),
            "semantic_support": "not_assessed", "rows": rows}



if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=Path, default=C.RUNS)
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    results = check(args.runs)
    if not results["total"]:
        ap.error(f"No results found in {args.runs}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in results.items() if k != "rows"}, ensure_ascii=False, indent=2))
