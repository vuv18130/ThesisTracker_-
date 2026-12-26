"""Make a fixed-seed, blinded manual evidence-reason review sample from historical runs."""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
import json
from pathlib import Path
import random

import config as C
from restore_evidence import catalog

DEFAULT_SEED = 20261225
QUOTAS = {("static", "fundamental"): 2, ("static", "market"): 2,
          ("stateless", "fundamental"): 4, ("stateless", "market"): 4,
          ("full", "fundamental"): 4, ("full", "market"): 4}


def safe(val):
    # Embedded evidence goes through spreadsheet cells as plain text, never formulae.
    if isinstance(val, str) and val.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + val
    return val


def generate(runs: Path, output: Path, seed: int):
    rng = random.Random(seed)
    sources = catalog(C.EVENTS)
    pools = defaultdict(list)
    for path in sorted(runs.glob("pro-*/*/result.json")):
        obj = json.loads(path.read_text("utf-8-sig"))
        tasks = {x["task_id"]: x for x in obj["tasks"]}
        for row in obj["history"]:
            task = tasks[row["task_id"]]
            mode, cat, stock = obj["mode"], task["category"], str(obj["code"])
            if (mode, cat) not in QUOTAS:
                continue
            evs = [obj["cited_evidence"][eid] for eid in row["evidence"] if eid in obj["cited_evidence"]]
            if not evs or any(ev.get("ann_id") not in sources for ev in evs):
                continue
            pools[(mode, cat)].append((stock, task, row, evs, path.parent.parent.name))
    pool_count = {
        f"{mode}_{cat}": len(pools[(mode, cat)])
        for mode, cat in sorted(QUOTAS)
    }
    seen_codes = set()
    seen_pred = set()
    picked = []
    for stratum, n in sorted(QUOTAS.items()):
        candidates = pools[stratum][:]
        rng.shuffle(candidates)
        for _ in range(n):
            # Prefer unrepresented companies and avoid drawing the same company/task/date twice.
            eligible = [(i, x) for i, x in enumerate(candidates)
                        if (x[0], x[1]["task_id"], x[2]["as_of"]) not in seen_pred]
            if not eligible:
                raise ValueError(f"Too few reviewable records for {stratum}")
            i, x = min(eligible, key=lambda pair: pair[1][0] in seen_codes)
            candidates.pop(i)
            seen_codes.add(x[0])
            seen_pred.add((x[0], x[1]["task_id"], x[2]["as_of"]))
            picked.append((stratum, x))
    rng.shuffle(picked)
    rows, key = [], []
    for i, ((mode, cat), (stock, t, pred, evs, run)) in enumerate(picked, 1):
        rid = f"R{i:02d}"
        texts = []
        pages = []
        for ev in evs:
            src = sources[ev["ann_id"]]
            loc = f"[{ev['ann_id']} 第{ev['page']}页 | {ev['publish_date']} | {src['title']}]"
            texts.append(loc + "\n" + ev["text"])
            pages.append(f"{loc} {src['source_url']}#page={ev['page']}")
        rows.append(dict(sample_id=rid, company_code=stock, forecast_date=pred["as_of"],
                         category=cat, forecast_claim=t["claim"], previous_probability=pred.get("prev_prob", ""),
                         stated_probability=pred.get("prob"), model_reason=pred["reason"],
                         source_pages="\n".join(pages), source_fragments="\n\n".join(texts),
                         reviewer_id="", evidence_support_0_2="", numeric_alignment_0_2="",
                         reasoning_alignment_0_2="", notes=""))
        key.append(dict(sample_id=rid, mode=mode, run=run, company_code=stock,
                        task_id=t["task_id"], date=pred["as_of"],
                        evidence_ids=[e["id"] for e in evs]))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows({k: safe(v) for k, v in row.items()} for row in rows)
    output.with_name("review_sampling_key.json").write_text(json.dumps({
        "seed": seed, "quotas": {f"{k[0]}_{k[1]}": v for k, v in QUOTAS.items()},
        "selection": "stratified seeded shuffle; diversify company coverage greedily; unique company/task/date",
        "pool_counts": pool_count, "company_count": len(seen_codes),
        "records": key,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} records, {len(seen_codes)} companies: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=C.RUNS)
    parser.add_argument("--output", type=Path,
                        default=C.ROOT / "evidence_review" / "review_sample_blinded.csv")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    generate(args.runs, args.output, args.seed)
