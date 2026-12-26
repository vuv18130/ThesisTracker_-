"""ThesisTracker offline evaluation, by explicit data version.
Usage:
  python evaluate.py RUN1 RUN2 --out evaluation
  python evaluate.py --legacy --root legacy_snapshot --out evaluation/v1
Do not score legacy trajectories against v2 labels or treat historical replay
as a fresh model experiment.
"""
from __future__ import annotations
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import timedelta
from itertools import combinations
from pathlib import Path
from statistics import mean
from score import (DEFAULT_BASELINE_DATE, LEADS, read_json, legacy_resolve,
                   task_fingerprint, histories, choose, score_row, metric, movement,
                   evidence_check, simple_baseline, issue_date, paired_robustness, _date)

DEFAULT_ROOT=Path(__file__).resolve().parent
HORIZONS=("first","issued","final",*(f"lead{d}" for d in LEADS))
CATEGORIES=("all","fundamental","market")

def catalog_from_results(root):
    catalog={}
    for p in sorted((Path(root)/"runs").glob("*/*/result.json")):
        d=read_json(p)
        for t in d.get("tasks",[]):
            tid=t["task_id"]
            if tid in catalog and task_fingerprint(t)!=task_fingerprint(catalog[tid]):
                raise ValueError(f"Inconsistent archived task definition {tid}")
            catalog[tid]=t
    return catalog

def current_catalog(root,codes):
    # current resolver is intentionally bound to installed code module. A foreign
    # root must use its own evaluate.py, or explicit --legacy if it is v1.
    if Path(root).resolve()!=DEFAULT_ROOT:
        raise ValueError("For V2 scoring, run evaluate.py from the installed current code root.")
    from resolver import build_tasks, resolve_all_for_stock
    catalog={}; outcomes={}
    for code in sorted(codes):
        ts=build_tasks(code)
        catalog.update({t["task_id"]:t for t in ts})
        outcomes.update(resolve_all_for_stock(code))
    return catalog,outcomes

def stockset(meta, results, legacy, root):
    codes=set(meta.get("codes",[]))|{d["code"] for d in results}
    # V1 archived meta was overwritten by partial rerun. Expected pool is
    # frozen historical event file set, not the inaccurate metadata.
    if legacy:
        codes|={p.stem for p in (Path(root)/"data"/"events").glob("*.json")}
    if not codes:
        codes={p.stem for p in (Path(root)/"data"/"events").glob("*.json")}
    return codes

def load_run_inputs(root,run_names,legacy):
    inputs={}
    all_codes=set()
    for name in run_names:
        run_dir=Path(root)/"runs"/name
        if not run_dir.is_dir():raise FileNotFoundError(f"Missing run: {run_dir}")
        meta=read_json(run_dir/"meta.json")
        results=[read_json(p) for p in sorted(run_dir.glob("*/result.json"))]
        codes=stockset(meta,results,legacy,root)
        all_codes|=codes
        failures={p.parent.name:read_json(p) for p in sorted(run_dir.glob("*/failure.json"))}
        inputs[name]={"meta":meta,"results":results,"codes":codes,"failures":failures}
    if legacy:
        catalog=catalog_from_results(root)
        catalog={tid:t for tid,t in catalog.items() if tid.split("-")[0] in all_codes}
        outcomes=legacy_resolve(root,catalog.values())
    else:
        catalog,outcomes=current_catalog(root,all_codes)
    streams={}
    for c in all_codes:
        p=Path(root)/"data"/"events"/f"{c}.json"
        streams[c]=read_json(p) if p.exists() else {}
    return inputs,catalog,outcomes,streams

def subset(rows,category):
    return [r for r in rows if category=="all" or r["category"]==category]

def metrics_coverage(rows,catalog,outcomes,meta):
    out={}
    for h in HORIZONS:
        out[h]={}
        for cat in CATEGORIES:
            rr=subset(rows[h],cat)
            universe=[t for t in catalog.values() if cat=="all" or t["category"]==cat]
            settled=[t for t in universe if outcomes.get(t["task_id"],{}).get("resolved") and outcomes[t["task_id"]].get("outcome") in (0,1)]
            ids={r["task_id"] for r in rr}
            full=len(settled)
            opport={t["task_id"] for t in settled}
            if meta.get("mode")=="static":
                # Static has no structural chance to forecast newly issued market tasks.
                opport={t["task_id"] for t in settled if t["category"]!="market" or issue_date(t)==DEFAULT_BASELINE_DATE}
            if h.startswith("lead"):
                n=int(h[4:])
                opport={tid for tid in opport if (_date(outcomes[tid]["resolve_date"])-_date(issue_date(catalog[tid]))).days>=n}
            eligible=len(opport); covered=len(ids&opport)
            out[h][cat]={**metric(rr),"declared_tasks":len(universe),"settled_tasks":full,
                         "coverage_of_settled":len(rr)/full if full else None,
                         "structurally_eligible":eligible,
                         "eligible_coverage":covered/eligible if eligible else None,
                         "mean_lead_days":mean(r["lead_days"] for r in rr) if rr else None}
    return out

def evidence_verifier_for(root, legacy, verify_quotes):
    """Only the bundled legacy_v1 archive may reuse current root's shared
    official evidence manifest. External standalone archives never inherit
    another archive's page documents; their local source checks stay isolated.
    This changes lexical evidence lookup only, never settlement/data version.
    """
    if not verify_quotes:
        return None
    bundled_legacy = (legacy and Path(root).resolve() == (DEFAULT_ROOT / "legacy_v1").resolve()
                      and (DEFAULT_ROOT / "data" / "evidence_manifest.json").is_file())
    if legacy and not bundled_legacy:
        return None
    try:
        from pdf_store import verify_evidence_detail
        return verify_evidence_detail
    except ImportError:
        if bundled_legacy:
            # Local legacy archive can still check its own explicitly supplied pages.
            return None
        # Current proof schema must be checked by exact-offset/hash implementation.
        # Never downgrade missing current verifier into a weaker textual test.
        return lambda ev:dict(status="unverified",reason="current verifier unavailable")

def evaluate_one(root, name, inputs, catalog,outcomes,streams,legacy,verify_quotes):
    meta=inputs["meta"]; codes=inputs["codes"];results=inputs["results"]
    run_catalog={tid:t for tid,t in catalog.items() if tid.split("-")[0] in codes}
    all_by={}; rej=defaultdict(int);ev=defaultdict(int); costs=defaultdict(float); missing_task_defs=[]
    verifier=evidence_verifier_for(root,legacy,verify_quotes)
    for d in results:
        if d.get("mode")!=meta.get("mode") or d.get("model")!=meta.get("model"):
            raise ValueError(f"Run metadata conflict: {name}/{d.get('code')}")
        code=d["code"];d_tasks={t["task_id"]:t for t in d.get("tasks",[])}
        expected={tid:t for tid,t in run_catalog.items() if tid.split("-")[0]==code}
        for tid,t in d_tasks.items():
            if tid not in expected or task_fingerprint(t)!=task_fingerprint(expected[tid]):
                raise ValueError(f"Task definition mismatch in {name}/{code}/{tid}; use correct data version.")
        missing_task_defs.extend(sorted(set(expected)-set(d_tasks)))
        by,diag=histories(d,expected,outcomes,streams[code].get("baseline_date",DEFAULT_BASELINE_DATE),market_issue_only=not legacy)
        all_by.update(by)
        for k,v in diag.items():rej[k]+=v
        for k,v in evidence_check(d,root,verify_quotes,verifier=verifier).items():ev[k]+=v
        for k in ("calls","prompt_tokens","completion_tokens","requests","failures"):
            costs[k]+=d.get("usage",{}).get(k,0) or 0
        costs["sum_stock_elapsed_sec"]+=d.get("elapsed_sec",0) or 0
    rows={h:[] for h in HORIZONS}
    for tid,t in run_catalog.items():
        r=outcomes.get(tid,{})
        for h in HORIZONS:
            f=choose(all_by.get(tid,[]),t,r,h,streams[tid.split("-")[0]].get("baseline_date",DEFAULT_BASELINE_DATE))
            if f:rows[h].append(score_row(t,r,f,name))
    movement_summary,moves=movement(all_by,outcomes,run_catalog,legacy)
    cost=dict(costs)
    upstream_calls=0
    for d in results:
        if d.get("mode") in ("gated", "adaptive"):
            for k in ("upstream_usage","proposal_usage"):
                if isinstance(d.get(k),dict):
                    upstream_calls+=(d[k].get("calls",0) or 0); break
    cost["upstream_calls_if_recorded"]=upstream_calls
    dependency_seen=set()
    dep_total=defaultdict(float)
    def accumulate_dependencies(depname, selected_codes):
        if not depname or not isinstance(depname,str):return
        path=Path(root)/"runs"/depname
        mp=path/"meta.json"
        if not mp.exists():return
        dm=read_json(mp); included=[]
        for code in selected_codes:
            key=(depname,code)
            if key in dependency_seen:continue
            dependency_seen.add(key)
            rp=path/code/"result.json"
            if not rp.exists():continue
            d=read_json(rp); included.append(code)
            for k in ("calls","prompt_tokens","completion_tokens","requests","failures"):
                dep_total[k]+=d.get("usage",{}).get(k,0) or 0
        for sub in (dm.get("init_run"),dm.get("proposal_run")):
            if sub and included:accumulate_dependencies(sub,included)
    depnames=[meta.get("init_run"),meta.get("proposal_run")]
    if legacy and meta.get("mode") in ("gated", "adaptive") and not any(depnames):
        depnames.append("pro-stateless")
    for dep in depnames:accumulate_dependencies(dep,sorted(d["code"] for d in results))
    cost["dependency_inherited_usage"]=dict(dep_total)
    cost["end_to_end_calls"]=costs["calls"]+dep_total["calls"]
    cost["end_to_end_tokens"]=costs["prompt_tokens"]+costs["completion_tokens"]+dep_total["prompt_tokens"]+dep_total["completion_tokens"]
    cost["total_tokens"]=costs["prompt_tokens"]+costs["completion_tokens"]
    cost["cost_note"]="sum of stock wall times is not batch elapsed; base-init and proposal costs are upstream where reused; shadow arms zero incremental LLM calls does not mean end-to-end zero cost"
    detailed=metrics_coverage(rows,run_catalog,outcomes,meta)
    ev["semantic_support"]="not_assessed"
    if not verify_quotes: quote="not checked"
    elif ev["checked"]:quote=f"{ev['verified']}/{ev['checked']} checked; {ev['not_checked']} unverified"
    else:quote=f"not verified ({ev['not_checked']} source unavailable)"
    movement_all=movement_summary["all"]
    result={"run_name":name,"mode":meta["mode"],"model":meta.get("model"),"anonymize":meta.get("anonymize",False),
            "protocol":meta.get("protocol","legacy_v1" if legacy else "unspecified"),
            "execution_kind":"synthetic_mock_only" if meta.get("mock") or meta.get("model")=="mock-deterministic" else ("legacy_v1_shadow_no_new_model" if legacy and meta.get("mode") in ("gated", "adaptive") else ("archived_model" if legacy else (f"current_{meta.get('mode')}_shadow_no_new_model" if meta.get("mode") in ("gated", "adaptive") else "stored_current_model"))),
            "comparison_signature":meta.get("comparison_signature"),"init_run":meta.get("init_run"),"proposal_run":meta.get("proposal_run"),
            "data_version":"legacy_v1_historical_audit" if legacy else "current_v2",
            "n_stocks":len(results),"expected_codes":sorted(codes),"completed_codes":sorted(d["code"] for d in results),
            "missing_codes":sorted(codes-{d["code"] for d in results}),"failure_records":inputs["failures"],
            "meta_codes":meta.get("codes"),"metadata_code_set_mismatch":set(meta.get("codes",[]))!=codes,
            "missing_task_definitions":missing_task_defs,"forecast_exclusions":dict(rej),
            "first":detailed["first"]["all"],"final":detailed["final"]["all"],"fund":detailed["final"]["fundamental"],
            "flips":movement_all["flips"],"mean_abs_shift":movement_all["mean_abs_shift"],
            "n_updates":movement_all["n_updates"],"n_nonzero_updates":movement_all["n_nonzero_updates"],
            "update_dir_acc":movement_all["update_dir_acc"],"mean_aligned_shift":movement_all["mean_aligned_shift"],
            "quote_verified":quote,"evidence":dict(ev),
            "evidence_source_scope":"bundled_current_official_evidence_manifest_for_legacy_lexical_match" if legacy and verifier is not None else ("legacy_local_archive_only" if legacy else "current_official_evidence_manifest"),
            "cost":cost,"metrics":detailed,"movement":movement_summary,
            "settlement_source_counts":{key:sum(outcomes.get(tid,{}).get("label_source","legacy_or_unspecified")==key for tid in run_catalog) for key in sorted({outcomes.get(tid,{}).get("label_source","legacy_or_unspecified") for tid in run_catalog})},
            "threshold_source_counts":{key:sum(t.get("threshold_source","legacy_or_unspecified")==key for t in run_catalog.values()) for key in sorted({t.get("threshold_source","legacy_or_unspecified") for t in run_catalog.values()})}}
    if legacy and result["mode"] in ("gated", "adaptive"):
        result["legacy_note"]="Retrospective deterministic shadow on archived V1 stateless forecasts. No new model run, not a prospective holdout or independently validated policy."
    elif legacy:
        result["legacy_note"]="V1 archived trajectories, old task definitions and provider snapshots; final market predictions may use partial realized path. Original page recovery checked only where local sources exist."
    return result,rows,moves,run_catalog

def compare_group(names,by_run,catalog,outcomes,streams,horizon,category):
    maps={n:{r["task_id"]:r for r in subset(by_run[n][horizon],category)} for n in names}
    ids=sorted(set.intersection(*(set(m) for m in maps.values())))
    for tid in ids:
        fps={maps[n][tid]["task_fingerprint"] for n in names}
        ys={maps[n][tid]["outcome"] for n in names}
        if len(fps)>1 or len(ys)>1:raise ValueError(f"Different task definitions/outcomes {tid}")
    result={"horizon":horizon,"category":category,"arms":names,"n_common":len(ids),
            "available_n_by_arm":{n:len(maps[n]) for n in names},
            "excluded_n_by_arm":{n:len(maps[n])-len(ids) for n in names},
            "scores":{},"paired_differences":{}}
    for n in names:
        rr=[maps[n][tid] for tid in ids]; result["scores"][n]={**metric(rr),"mean_lead_days":mean(r["lead_days"] for r in rr) if rr else None}
    baselines={"equal_0_5":[],"rolling_fixed_rule":[]}
    for tid in ids:
        row=maps[names[0]][tid]
        t=catalog[tid];r=outcomes[tid]
        # At first/issued compare only common initial observation dates for strict
        # paired-cutoff analysis; otherwise choose earliest first observation to
        # prevent baseline from living later than any arm. Fixed-horizon uses
        # exact common cutoff; final uses latest recorded date among arms.
        if horizon=="issued": cutoff=issue_date(t)
        elif horizon.startswith("lead"): cutoff=(_date(r["resolve_date"])-timedelta(days=int(horizon[4:]))).isoformat()
        elif horizon=="first":cutoff=min(maps[n][tid]["as_of"] for n in names)
        else:cutoff=max(maps[n][tid]["as_of"] for n in names)
        prob=simple_baseline(t,cutoff,catalog,outcomes,streams[row["code"]])
        baselines["equal_0_5"].append({**row,"prob":.5,"brier_loss":(.5-row["outcome"])**2})
        baselines["rolling_fixed_rule"].append({**row,"prob":prob,"brier_loss":(prob-row["outcome"])**2})
    result["baseline_scores"]={k:metric(v) for k,v in baselines.items()}
    result["baseline_rule"]="Fixed .65/.35 from last available same-metric value; .5 when unavailable; same-company Laplace-smoothed resolved market outcomes strictly before cutoff. Not fit to evaluation results."
    result["baseline_cutoff_note"]="final cutoffs use latest available arm date; rolling baseline at common final cutoff can use more information than static. Primary comparison: issued/fixed lead."
    result["as_of_alignment"]={"same_observation_date_n":sum(len({maps[n][tid]["as_of"] for n in names})==1 for tid in ids),
        "note":"Common task + decision cutoff; an older forecast carried forward is visible via lead days. Different actual update times are regime effects."}
    for a,b in combinations(names,2):
        result["paired_differences"][f"{b} minus {a}"]=paired_robustness([maps[a][t] for t in ids],[maps[b][t] for t in ids],reps=1000)
    return result

def compare_moves(a,b,moves):
    ka={(m["task_id"],m["from"],m["to"]):m for m in moves[a]}
    kb={(m["task_id"],m["from"],m["to"]):m for m in moves[b]}
    ids=set(ka)&set(kb)
    out={}
    for category in CATEGORIES:
        shared=[i for i in sorted(ids) if category=="all" or ka[i]["category"]==category]
        def stats(k):
            rr=[k[i] for i in shared];n=len(rr);nz=sum(r["is_nonzero"] for r in rr)
            return {"paired_updates":n,"n_nonzero":nz,"coverage":nz/n if n else None,
                    "dir_correct_conditional":sum(r["toward_outcome"] and r["is_nonzero"] for r in rr),
                    "direction_accuracy_conditional":sum(r["toward_outcome"] and r["is_nonzero"] for r in rr)/nz if nz else None,
                    "mean_brier_gain":mean(r["brier_gain"] for r in rr) if rr else None,
                    "flip_rate":sum(r["flip"] for r in rr)/n if n else None}
        out[category]={a:stats(ka),b:stats(kb)}
    return out

def evaluate_suite(run_names,root=DEFAULT_ROOT,legacy=False,verify_quotes=True):
    root=Path(root); inputs,catalog,outcomes,streams=load_run_inputs(root,run_names,legacy)
    summaries=[]; byr={}; moves={}; rc={}
    for n in run_names:
        z,rows,mm,cc=evaluate_one(root,n,inputs[n],catalog,outcomes,streams,legacy,verify_quotes)
        summaries.append(z);byr[n]=rows;moves[n]=mm;rc[n]=cc
    kinds={r["execution_kind"] for r in summaries}
    if "synthetic_mock_only" in kinds and len(kinds)>1:
        raise ValueError("Never mix synthetic mock and real/archived model metrics in the same suite.")
    signatures={r["comparison_signature"] for r in summaries}
    if legacy:
        fairness="legacy retrospective audit; differing prompts/data access and independent initial forecasts"
    elif len(signatures)!=1 or None in signatures:
        fairness="exploratory only: comparison signatures differ or are absent, not controlled evidence"
    else:
        fairness="comparison signature matches; inspect shared initialization, coverage and evidence before interpretation"
    if len(run_names)>1:
        comparisons=[compare_group(run_names,byr,catalog,outcomes,streams,h,cat) for h in HORIZONS for cat in CATEGORIES]
        pairs={f"{a} vs {b}":[compare_group([a,b],byr,catalog,outcomes,streams,h,cat) for h in HORIZONS for cat in CATEGORIES] for a,b in combinations(run_names,2)}
        update_pairs={f"{a} vs {b}":compare_moves(a,b,moves) for a,b in combinations(run_names,2)}
    else:comparisons=[];pairs={};update_pairs={}
    report={"data_version":"legacy_v1_historical_audit" if legacy else "current_v2",
            "interpretation":"Stored forecast replay only; no new LLM inference. One run per arm is not evidence of general significance. V1 task/market/date semantics preserved." if legacy else "Scoring stored current-protocol results; no simulated results are manufactured.",
            "runs":summaries,"common_comparisons":comparisons,
            "comparison_fairness":fairness,"synthetic_only":kinds=={"synthetic_mock_only"},"pairwise_comparisons":pairs,
            "paired_update_comparisons":update_pairs,
            "settled_task_count":sum(bool(x.get("resolved")) for x in outcomes.values()),
            "task_count":len(catalog)}
    return report,byr,moves,outcomes

def evaluate_run(run_name,verify_quotes=True,root=None,legacy=False):
    return evaluate_suite([run_name],root or DEFAULT_ROOT,legacy,verify_quotes)[0]["runs"][0]

def _csv(path,rows):
    if not rows:return
    fields=list(dict.fromkeys(k for row in rows for k in row if k!="task_fingerprint"))
    with Path(path).open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(rows)

def write_outputs(out,report,byr,moves,outcomes):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    def js(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    js(out/"evaluation.json",report);js(out/"settlements.json",outcomes)
    _csv(out/"scores.csv",[dict(r,horizon=h) for n,x in byr.items() for h,rows in x.items() for r in rows])
    _csv(out/"updates.csv",[dict(r,run=n) for n,rr in moves.items() for r in rr])
    cmp=[]
    for group in report["common_comparisons"]:
        for arm,s in {**group["scores"],**group["baseline_scores"]}.items():
            cmp.append({"horizon":group["horizon"],"category":group["category"],"arm":arm,**s})
    _csv(out/"common_metrics.csv",cmp)
    print(f"Saved {out}")

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs",nargs="*");p.add_argument("--root",type=Path,default=None)
    p.add_argument("--legacy",action="store_true",help="explicitly audit v1 archive without current labels")
    p.add_argument("--out",type=Path,default=None);p.add_argument("--no-quote-check",action="store_true")
    args=p.parse_args(argv)
    root=args.root or ((DEFAULT_ROOT/"legacy_v1" if (DEFAULT_ROOT/"legacy_v1").exists() else DEFAULT_ROOT/"legacy_snapshot") if args.legacy else DEFAULT_ROOT)
    names=args.runs or sorted(p.name for p in (root/"runs").iterdir() if p.is_dir() and (p/"meta.json").exists())
    if not names:raise SystemExit("No stored runs; no results can be evaluated.")
    report,byr,moves,outcomes=evaluate_suite(names,root,args.legacy,not args.no_quote_check)
    output=args.out or DEFAULT_ROOT/"evaluation"/("legacy_v1" if args.legacy else "current_v2")
    write_outputs(output,report,byr,moves,outcomes)
    print(report["interpretation"]); print(report["comparison_fairness"]);
    if report["synthetic_only"]: print("SYNTHETIC MOCK TEST ONLY: NOT MODEL EXPERIMENT EVIDENCE")
    print("run | covered final | Brier final | fundamental Brier | market issue Brier | evidence text")
    for s in report["runs"]:
        print(s["run_name"],s["final"]["n"],s["final"]["brier"],s["fund"]["brier"],s["metrics"]["issued"]["market"]["brier"],s["quote_verified"],sep=" | ")
    return 0

if __name__=="__main__":sys.exit(main())
