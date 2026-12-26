"""Exploratory V1 shadow replay of recorded Stateless probabilities; never an online V2 run."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from agent import atomic_write, file_digest, read_json
from memory_policy import POLICY_VERSION, blend, gate_for_task


def replay(source, events_dir, output):
    source, events_dir, output = map(Path, (source, events_dir, output))
    original = read_json(source / "meta.json")
    if original.get("mode") != "stateless" or original.get("schema_version") or original.get("protocol"):
        raise ValueError("source must be the original V1 Stateless tape, never a V2 or synthetic run")
    # Exclusive output directory: the source and previous outputs are read-only.
    if output.exists():
        raise ValueError("output directory already exists; use a distinct path")
    output.mkdir(parents=True)
    fingerprints, counts, processed = {}, Counter(), []
    for path in sorted(source.glob("*/result.json")):
        data = read_json(path)
        code = data["code"]
        if path.parent.name != code or data.get("mode") != "stateless":
            raise ValueError("stock result is not part of V1 Stateless")
        if not code.isdecimal() or len(code) != 6:
            raise ValueError("invalid stock code")
        event_path = events_dir / f"{code}.json"
        stream = read_json(event_path)
        if stream["code"] != code:
            raise ValueError("event metadata mismatches forecast tape")
        events = {e["event_id"]: e for e in stream["events"]}
        tasks = {t["task_id"]: t for t in data["tasks"]}
        seen, hist, memory = set(), [], {}
        step_date = previous_date = stream["baseline_date"]
        for r in data["history"]:
            if r["as_of"] < step_date:
                raise ValueError("V1 forecast tape is not chronological")
            if r["as_of"] > step_date:
                previous_date, step_date = step_date, r["as_of"]
            ev = events.get(r["event_id"], {})
            if ev and ev["date"] != r["as_of"]:
                raise ValueError("V1 event date mismatch")
            if (r["task_id"], r["as_of"]) in seen:
                raise ValueError("duplicate V1 prediction")
            seen.add((r["task_id"], r["as_of"]))
            cited = [data["cited_evidence"][x] for x in r["evidence"]]
            if not cited or any(e["publish_date"] > r["as_of"] for e in cited):
                raise ValueError("V1 event quote provenance fails")
            t = tasks[r["task_id"]]
            prev = memory.get(r["task_id"])
            p_raw = r["prob"]
            if type(p_raw) not in (int, float) or not .01 <= p_raw <= .99:
                raise ValueError("invalid probability")
            # Do not use the V1 structured financial values with known PIT defects.
            # The report-text gate sees only the already cached *cited* excerpts.
            policy = gate_for_task(t, [], [], previous_date, r["as_of"], ev.get("docs", []), cited)
            if prev is None:
                policy = {**policy, "decision": "init_or_new_task", "blind_weight": 1.0}
            p = blend(prev, p_raw, policy["blind_weight"]) if prev is not None else p_raw
            action = "init" if prev is None else "raise" if p > prev else "lower" if p < prev else "keep"
            hist.append({**r, "prob": p, "prev_prob": prev, "raw_prob": p_raw, "gate": policy,
                         "action": action, "status": "valid"})
            memory[r["task_id"]] = p
            counts[policy["decision"]] += 1
        f = {"forecast_tape_sha256": file_digest(path), "events_sha256": file_digest(event_path)}
        fingerprints[code] = f
        processed.append(code)
        out = output / code
        out.mkdir()
        atomic_write(out / "result.json", {**data, "protocol": "legacy_v1_shadow", "mode": "gated",
            "execution_kind": "frozen_v1_shadow_no_model", "status": "complete", "gate_policy": POLICY_VERSION,
            "history": hist, "usage": {"calls": 0, "requests": 0, "failures": 0, "prompt_tokens": 0,
                                        "completion_tokens": 0}, "shadow_source": f})
    if not processed:
        raise ValueError("no original V1 stock result.json found")
    metadata = {
        "run_name": output.name, "mode": "gated", "protocol": "legacy_v1_shadow",
        "model": original.get("model"), "codes": processed, "gate_policy": POLICY_VERSION,
        "execution_kind": "frozen_v1_shadow_no_model", "source_fingerprints": fingerprints,
        "gate_counts": dict(counts), "limitations": [
            "Legacy V1 label and timing conventions remain unchanged.",
            "Only already-cited V1 evidence spans are used; full V2 evidence deck was unavailable here.",
            "No outcomes or quality metrics are supplied to the gate. Not a V2 or online model experiment.",
        ],
    }
    atomic_write(output / "meta.json", metadata)
    return metadata


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--events-dir", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    opts = ap.parse_args()
    print(replay(opts.source, opts.events_dir, opts.output)["gate_counts"])
