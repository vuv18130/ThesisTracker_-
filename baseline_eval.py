"""Deterministic V2 baseline benchmark. No LLM inference or credentials.
Run from the current V2 code/data directory:
    python baseline_eval.py --out evaluation/v2_baseline
All financial predictive features are sourced only from first-report-PDF
verified fields. Unverified labels/anchors and price proxies are reported as
separate tiers. Rolling market frequency uses only outcomes known before issue.
"""
from __future__ import annotations
import argparse
import csv
import json
import math
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from statistics import mean
from score import read_json,read_csv,metric,issue_date,_date

ROOT=Path(__file__).resolve().parent
FUND_HORIZONS=("initial","lead30","lead60","lead90","last_pre_resolution_event")
BASELINES=("equal_0_5","rolling_fixed_rule_verified_only")

def choose_cutoff(task,outcome,stream,horizon):
    """Return decision cutoff and latest scheduled event (not future)."""
    if task["category"]=="market":
        if horizon!="issue":return None
        d=issue_date(task);return d,d
    if horizon=="issue":return None
    first=stream["baseline_date"]
    rd=_date(outcome.get("resolve_date") or task["resolve_date"])
    if horizon=="initial":cutoff=_date(first)
    elif horizon=="last_pre_resolution_event":cutoff=rd-timedelta(days=1)
    elif horizon.startswith("lead"):cutoff=rd-timedelta(days=int(horizon[4:]))
    else:raise ValueError(horizon)
    if cutoff<_date(first):return None
    dates=[first]+[e["date"] for e in stream["events"]]
    allowed=[d for d in dates if _date(d)<=cutoff and _date(d)<rd]
    if not allowed:return None
    return cutoff.isoformat(),max(allowed)

def latest_verified_fundamental(task,as_of,rows):
    """Pick last publicly released verified field (not vendor fallback)."""
    field=task["metric"]+"_verified";code=task["task_id"].split("-")[0]
    candidates=[]
    for r in rows:
        if r.get("code")!=code or not r.get("first_report_ann_id") or not r.get("announce_date"):continue
        if r["announce_date"]>as_of:continue
        try:v=float(r[field])
        except (KeyError,ValueError,TypeError):continue
        if math.isfinite(v): candidates.append((r["period"],r["announce_date"],v,r["first_report_ann_id"]))
    if not candidates:return .5,{"feature_available":False,"feature_source":"no_verified_metric_as_of; p=.5"}
    period,ann_date,value,ann_id=max(candidates,key=lambda x:(x[0],x[1]))
    above=value>float(task["threshold"]) if task["op"]==">" else value<float(task["threshold"])
    return .65 if above else .35,{"feature_available":True,"feature_source":"first_report_pdf_verified_field","source_period":period,
                                    "source_announce_date":ann_date,"source_ann_id":ann_id,"source_value":value}

def rolling_market(task,as_of,all_tasks,outcomes):
    prior=[]
    code=task["task_id"].split("-")[0]
    for tid,t in all_tasks.items():
        if t["category"]!="market" or tid.split("-")[0]!=code or tid==task["task_id"]:continue
        r=outcomes.get(tid,{})
        if r.get("resolved") and r.get("outcome") in (0,1) and str(r.get("resolve_date","9999"))<as_of:prior.append(r["outcome"])
    return (1+sum(prior))/(2+len(prior)),{"feature_available":bool(prior),
           "feature_source":"prior_settled_same_company_market_proxy_only","n_prior_labels":len(prior)}

def tier(task,label):
    if not label.get("resolved"):return "unresolved"
    if task["category"]=="market":return "market_forward_adjusted_price_proxy"
    if label.get("label_source")=="first_report_pdf_verified":
        if task.get("threshold_source")=="first_report_pdf_verified":return "fundamental_verified_label_and_anchor"
        return "fundamental_verified_label_unverified_anchor"
    return "fundamental_unverified_label"

def baseline_rows(tasks,outcomes,streams,fund):
    result=[]
    for tid,t in sorted(tasks.items()):
        label=outcomes.get(tid,{})
        stream=streams[tid.split("-")[0]]
        horizons=("issue",) if t["category"]=="market" else FUND_HORIZONS
        for h in horizons:
            cut=choose_cutoff(t,label,stream,h)
            if not cut:continue
            cutoff,as_of=cut
            if t["category"]=="market":
                p,feature=rolling_market(t,as_of,tasks,outcomes)
            else:
                p,feature=latest_verified_fundamental(t,as_of,fund)
            for name,prob in [(BASELINES[0],.5),(BASELINES[1],p)]:
                y=label.get("outcome")
                valid=bool(label.get("resolved")) and y in (0,1)
                row={"execution_kind":"deterministic_baseline_no_model","baseline":name,"task_id":tid,
                     "code":tid.split("-")[0],"category":t["category"],"metric":t["metric"],"horizon":h,
                     "cutoff":cutoff,"as_of":as_of,"resolve_date":label.get("resolve_date",t["resolve_date"]),
                     "lead_days":(_date(label.get("resolve_date") or t["resolve_date"])-_date(as_of)).days,
                     "prob":prob,"outcome":y if valid else None,
                     "resolved":valid,"brier_loss":(prob-y)**2 if valid else None,
                     "label_source":label.get("label_source","unresolved_or_unspecified"),
                     "threshold_source":t.get("threshold_source","market_zero_threshold"),"tier":tier(t,label)}
                if name==BASELINES[1]:row.update(feature)
                else:row.update(feature_available=False,feature_source="fixed_probability_no_features")
                result.append(row)
    return result

def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        for tier_name in ("all_in_category",r["tier"]):
            groups[(r["category"],r["horizon"],tier_name,r["baseline"])].append(r)
    summaries=[]
    for keys,rr in sorted(groups.items()):
        scored=[r for r in rr if r["resolved"]]
        n_feature=sum(r["feature_available"] for r in rr)
        summaries.append(dict(category=keys[0],horizon=keys[1],tier=keys[2],baseline=keys[3],
            expected_count=len(rr),settled_count=len(scored),unresolved_count=len(rr)-len(scored),
            feature_available_count=n_feature,feature_coverage=n_feature/len(rr),
            mean_lead_days=mean(r["lead_days"] for r in scored) if scored else None,
            **metric(scored)))
    return summaries

def _csv(path,rr):
    if not rr:return
    keys=list(dict.fromkeys(k for r in rr for k in r))
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows(rr)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--codes",nargs="+")
    p.add_argument("--out",type=Path,default=ROOT/"evaluation"/"v2_baseline")
    args=p.parse_args()
    from resolver import build_tasks,resolve_all_for_stock
    from config import UNIVERSE
    codes=args.codes or list(UNIVERSE)
    catalog={};outcomes={};streams={}
    for c in codes:
        streams[c]=read_json(ROOT/"data"/"events"/f"{c}.json")
        catalog.update({t["task_id"]:t for t in build_tasks(c)})
        outcomes.update(resolve_all_for_stock(c))
    rr=baseline_rows(catalog,outcomes,streams,read_csv(ROOT/"data"/"fundamentals.csv"))
    summary=summarize(rr)
    args.out.mkdir(exist_ok=True,parents=True)
    report={"data_version":"current_v2","execution_kind":"deterministic_baselines_no_model","n_tasks":len(catalog),
            "n_resolved":sum(bool(r.get("resolved")) for r in outcomes.values()),
            "rules":{"equal_0_5":"constant 0.5 probability; p>=0.5 ties predict true",
              "rolling_fixed_rule_verified_only":"Fundamental: p=.65/.35 when latest first-report PDF verified field exceeds/not exceeds threshold, otherwise .5; Market: Beta(1,1)-smoothed same-company past resolved market outcomes, strict prior date only. No hyperparameter fit.",
              "horizons":"Initial and last event on/before common 30/60/90-calendar-day cutoffs or last event before resolution; market issue only.",
              "tier":"Label and anchor verification distinguished; rolling financial features verified-only, market proxy labels separate. Unresolved tasks excluded from score but not denominator."},
            "limitations":"Predetermined deterministic rule on the reconstructed V2 historical data, not evidence of model performance, generalization, or investment returns. Vendor labels/anchors carry unverified status; market uses archived forward-adjusted prices.",
            "summaries":summary}
    (args.out/"baseline_summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    _csv(args.out/"baseline_summary.csv",summary)
    _csv(args.out/"baseline_predictions.csv",rr)
    (args.out/"settlements.json").write_text(json.dumps(outcomes,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(f"Deterministic benchmark only: {len(catalog)} tasks; {report['n_resolved']} labels settled. Saved {args.out}")
    for r in summary:
        if r["tier"]=="all_in_category":
            print(r["category"],r["horizon"],r["baseline"],r["settled_count"],r["feature_available_count"],r["brier"],sep=" | ")
if __name__=="__main__":main()
