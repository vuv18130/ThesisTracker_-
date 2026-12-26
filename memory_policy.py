"""Pre-registered, label-free gating. No SDK, network or outcome data."""
from __future__ import annotations

import math
import re

POLICY_VERSION = "financial-disclosure-shock-v1"
# All values are percentage points, fixed by metric before target scoring.
# Do not tune on this benchmark and still call the same evaluation holdout.
METRIC_RULES = {
    "revenue_yoy": ("revenue_yoy_pct", 10.0),
    "net_profit_yoy": ("net_profit_yoy_pct", 15.0),
    "gross_margin": ("gross_margin_pct", 2.0),
}
HARD_DOC = {"年报", "半年报", "一季报", "三季报", "年度报告", "半年度报告",
            "第一季度报告", "第三季度报告"}
BLEND_LIGHT = 0.60


def _pct_value(row, field):
    try:
        x = float(row.get(field))
        if math.isfinite(x):
            return x
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _latest_observable(rows, field, as_of):
    # Ignore lines with no available date. Handle revisions by (period, publication).
    viable = [r for r in rows if r.get("value_source") == "first_report_pdf_verified_fields"
              and isinstance(r.get("announce_date"), str)
              and r["announce_date"] <= as_of and _pct_value(r, field) is not None]
    return max(viable, key=lambda r: (str(r.get("period", "")), r["announce_date"]), default=None)


QUANTITATIVE = {
    "revenue_yoy": r"营业收入[^。！？]{0,100}(?:同比[^。！？]{0,28})?[-+−]?\d+(?:[.,]\d+)?\s*[%％亿元万元]",
    "net_profit_yoy": r"(?:归属于上市公司股东的净利润|归母净利润)[^。！？]{0,100}[-+−]?\d+(?:[.,]\d+)?\s*[%％亿元万元]",
    "gross_margin": r"(?:毛利率|毛利利率)[^。！？]{0,50}[-+−]?\d+(?:[.,]\d+)?\s*[%％]",
}


def gate_for_task(task, previous_fund, current_fund, previous_date, as_of, docs, new_evidence=()):
    """Strong evidence = a newly eligible financial report AND a material metric shock.

    The gate intentionally does not claim to classify whether news is good or bad.
    For market and unsupported metrics it passes the blind proposal through.
    """
    rule = METRIC_RULES.get(task.get("metric")) if task.get("category") == "fundamental" else None
    base = {"policy": POLICY_VERSION, "blind_weight": 1.0, "metric_change_pp": None}
    if rule is None:
        return {**base, "decision": "pass_unsupported_metric"}
    field, limit = rule
    old = _latest_observable(previous_fund, field, previous_date)
    new = _latest_observable(current_fund, field, as_of)
    hard = any(d.get("category") in HARD_DOC
               and previous_date < str(d.get("publish_date", "")) <= as_of for d in docs)
    if not old or not new:
        # Prospective fallback when no independently verified numeric snapshot exists.
        # Require a new formal disclosed source with a metric token and nearby number.
        hard_ids = {str(d["ann_id"]) for d in docs if d.get("category") in HARD_DOC
                    and previous_date < str(d.get("publish_date", "")) <= as_of}
        hits = [e["id"] for e in new_evidence if str(e.get("ann_id")) in hard_ids
                and re.search(QUANTITATIVE[task["metric"]], re.sub(r"\s+", "", e.get("text", "")))]
        return {**base, "blind_weight": 1.0 if hits else BLEND_LIGHT,
                "decision": "release_quantitative_report_proxy" if hits else "blend_insufficient_comparable_data",
                "source_evidence_ids": hits, "threshold_pp": limit}
    delta = _pct_value(new, field) - _pct_value(old, field)
    changed = (str(new.get("period")), new["announce_date"]) != (str(old.get("period")), old["announce_date"])
    strong = hard and changed and previous_date < new["announce_date"] <= as_of and abs(delta) >= limit
    return {**base, "blind_weight": 1.0 if strong else BLEND_LIGHT,
            "decision": "release_material_new_report" if strong else "blend_no_material_report",
            "threshold_pp": limit, "metric_change_pp": round(delta, 4)}


def blend(prior, proposal, weight):
    """Interpolate log odds, bounding the probabilities before the logit."""
    if weight == 1.0:
        return round(proposal, 4)
    def logit(p):
        p = max(.01, min(.99, p))
        return math.log(p / (1 - p))
    z = (1 - weight) * logit(prior) + weight * logit(proposal)
    return round(1 / (1 + math.exp(-z)), 4)


ADAPTIVE_POLICY_VERSION = "formal-disclosure-linear-fixed-v1"
ADAPTIVE_HARD_WEIGHT = 0.8
ADAPTIVE_SOFT_WEIGHT = 0.6


def adaptive_for_task(task, previous_date, as_of, docs):
    """Fixed event-category comparator; not an assessment of evidence surprise.

    Only public reports disclosed after the previous step are considered. This
    rule intentionally depends on report type alone, never labels or results.
    Market forecasts (once at issuance) are passed through.
    """
    base = {"policy": ADAPTIVE_POLICY_VERSION, "blend_space": "probability"}
    if task.get("category") != "fundamental":
        return {**base, "decision": "pass_unsupported_metric", "blind_weight": 1.0}
    hard = any(d.get("category") in HARD_DOC
               and previous_date < str(d.get("publish_date", "")) <= as_of for d in docs)
    return {**base, "decision": "formal_report_weight" if hard else "other_event_weight",
            "blind_weight": ADAPTIVE_HARD_WEIGHT if hard else ADAPTIVE_SOFT_WEIGHT}


def linear_blend(prior, proposal, weight):
    """Probability-space interpolation with a fixed policy coefficient."""
    if not (0.01 <= prior <= 0.99 and 0.01 <= proposal <= 0.99 and 0 <= weight <= 1):
        raise ValueError("invalid interpolation inputs")
    return round((1 - weight) * prior + weight * proposal, 4)
