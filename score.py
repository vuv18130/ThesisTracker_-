"""Offline scoring helpers (standard library only).

A forecast is evaluated only against a settled binary label from the chosen
data version and strictly before its resolution date. A missing forecast is
not a wrong forecast: coverage and paired sample sets are always reported.
"""
from __future__ import annotations
import csv
import json
import math
import random
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

LEADS = (7, 20, 30, 60, 90)
DEFAULT_BASELINE_DATE = "2026-01-01"
FUND_KEYS = {"revenue_yoy": "revenue_yoy_pct", "net_profit_yoy": "net_profit_yoy_pct", "gross_margin": "gross_margin_pct"}

def _date(value):
    return date.fromisoformat(str(value)[:10])

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def legacy_resolve(root, tasks):
    """Reproduce original v1 label definition without importing mutable v2 code.
    Uses the saved tasks (the original exact threshold/date), old price and
    financial CSV. Market definition in v1 is deliberately retained, not fixed.
    """
    data = Path(root) / "data"
    fund = {(r["code"], r["period"]): r for r in read_csv(data / "fundamentals.csv")}
    prices = {}
    def price(code):
        if code not in prices:
            prices[code] = read_csv(data / "raw" / "prices" / f"{code}.csv")
        return prices[code]
    out = {}
    for task in tasks:
        tid = task["task_id"]
        code = tid.split("-")[0]
        t = {"task_id": tid, "resolved": False, "actual": None, "outcome": None,
             "threshold": task["threshold"], "resolve_date": task["resolve_date"]}
        try:
            m = task["metric"]
            if m in FUND_KEYS:
                value = float(fund[code, task["period"]][m])
            elif m == "excess_ret_20d":
                p = [r for r in price(code) if r["date"] >= task["start_date"]]
                b = {r["date"]: float(r["close"]) for r in price(task["benchmark"])}
                d0, d20 = p[0]["date"], p[20]["date"]
                value = (float(p[20]["close"])/float(p[0]["close"]) - b[d20]/b[d0])*100
            else:
                raise ValueError(f"unknown metric {m}")
            if math.isfinite(value):
                t.update(resolved=True, actual=round(value, 4),
                         outcome=int(value > float(task["threshold"]) if task["op"] == ">" else value < float(task["threshold"])))
        except (KeyError, IndexError, ValueError, ZeroDivisionError, OSError):
            pass
        out[tid] = t
    return out

def metric(rows):
    if not rows:
        return {"n": 0, "brier": None, "acc": None, "correct": 0, "logloss": None}
    pairs = [(float(r["prob"]), int(r["outcome"])) for r in rows]
    n = len(pairs)
    correct = sum(int((p >= .5) == bool(y)) for p,y in pairs)
    return {"n":n, "brier":mean((p-y)**2 for p,y in pairs), "acc":correct/n, "correct":correct,
            "logloss":-mean(y*math.log(max(1e-12,p)) + (1-y)*math.log(max(1e-12,1-p)) for p,y in pairs)}

def task_fingerprint(t):
    # Only semantically defining fields; text labels and display fields may change.
    keys = ("task_id","category","metric","period","op","threshold","benchmark","start_date","issue_date","entry_date","resolve_date")
    return tuple((k,t.get(k)) for k in keys)

def issue_date(task, baseline_date=DEFAULT_BASELINE_DATE):
    return str(task.get("issue_date") or task.get("start_date") or baseline_date)

def forecast_is_valid(h):
    p=h.get("prob")
    return (isinstance(p,(int,float)) and not isinstance(p,bool) and math.isfinite(p)
            and 0.01 <= p <= .99
            and h.get("status","valid") in ("valid","ok","accepted")
            and h.get("forecast_valid",True) is not False)

def histories(result, tasks, outcomes, baseline_date=DEFAULT_BASELINE_DATE, market_issue_only=False):
    """Return unique valid forecasts and explicit rejected-row diagnostics."""
    by=defaultdict(list); counts=defaultdict(int); seen=set()
    for h in result.get("history",[]):
        tid=h.get("task_id"); t=tasks.get(tid); r=outcomes.get(tid)
        if not t or not r:
            counts["unknown_task"]+=1; continue
        if not forecast_is_valid(h):
            counts["invalid_or_fallback"]+=1; continue
        try:
            d=_date(h["as_of"])
            rd=_date(r.get("resolve_date") or t["resolve_date"])
            issued=_date(issue_date(t,baseline_date))
        except (TypeError, KeyError, ValueError):
            counts["bad_date"]+=1; continue
        if d>=rd or d<issued or (market_issue_only and t["category"]=="market" and d!=issued):
            counts["out_of_window"]+=1; continue
        key=(tid,d)
        if key in seen:
            counts["duplicate_task_date"]+=1; continue
        seen.add(key)
        by[tid].append(h)
    for seq in by.values(): seq.sort(key=lambda h: h["as_of"])
    return by,dict(counts)

def choose(seq, task, outcome, horizon, baseline_date=DEFAULT_BASELINE_DATE):
    if not seq or not outcome.get("resolved") or outcome.get("outcome") not in (0,1): return None
    rd=_date(outcome["resolve_date"])
    if horizon=="first": return seq[0]
    if horizon=="final": return seq[-1]
    if horizon=="issued":
        idate=_date(issue_date(task,baseline_date))
        return next((h for h in seq if _date(h["as_of"])==idate),None)
    # Calendar-day horizons, measured strictly from realized settlement date,
    # not injected into the model prompt. Last forecast on/before cutoff.
    if horizon.startswith("lead"):
        cutoff=rd-timedelta(days=int(horizon[4:]))
        return next((h for h in reversed(seq) if _date(h["as_of"])<=cutoff),None)
    raise ValueError(f"unknown horizon {horizon}")

def score_row(t,r,h,run):
    return {"run":run,"code":t["task_id"].split("-")[0],"task_id":t["task_id"],
            "category":t["category"],"prob":float(h["prob"]),"outcome":int(r["outcome"]),
            "as_of":str(h["as_of"]),"resolve_date":r["resolve_date"],
            "lead_days":(_date(r["resolve_date"])-_date(h["as_of"])).days,
            "brier_loss":(float(h["prob"])-int(r["outcome"]))**2,
            "label_source":r.get("label_source","legacy_or_unspecified"),"threshold_source":t.get("threshold_source","legacy_or_unspecified"),
            "task_fingerprint":task_fingerprint(t)}

def movement(by,outcomes,tasks,legacy=False):
    """Update count is all adjacent forecast pairs. Direction accuracy, by
    definition, is conditional on a >=1pp change. The coverage denominator
    exposes selection. Brier improvement counts ALL valid adjacent pairs;
    positive = lower squared error after updating. For v1 exact reproduction
    separately retain the archived floating-point comparison.
    """
    acc=defaultdict(lambda:defaultdict(float))
    records=[]
    for tid,seq in by.items():
        r=outcomes[tid]; t=tasks[tid]
        if not r.get("resolved") or r.get("outcome") not in (0,1): continue
        y=r["outcome"]
        for a,b in zip(seq,seq[1:]):
            dp=b["prob"]-a["prob"]
            nz=abs(dp)+1e-12>=.01
            old_nz=abs(dp)>=.01
            toward=dp>0 and y==1 or dp<0 and y==0
            gain=(a["prob"]-y)**2-(b["prob"]-y)**2
            flip=(a["prob"]>=.5)!=(b["prob"]>=.5)
            row={"task_id":tid,"category":t["category"],"outcome":y,"from":a["as_of"],"to":b["as_of"],
                 "prev_prob":a["prob"],"prob":b["prob"],"delta_prob":dp,
                 "is_nonzero":nz,"toward_outcome":toward,"flip":flip,"brier_gain":gain}
            records.append(row)
            for typ in ("all",t["category"]):
                s=acc[typ];s["n_updates"]+=1;s["n_nonzero_updates"]+=nz;s["dir_correct"]+=nz and toward
                s["archived_n_nonzero"]+=old_nz;s["archived_dir_correct"]+=old_nz and toward
                s["flips"]+=flip;s["abs_shift"]+=abs(dp);s["gain"]+=gain
                s["gain_positive"]+=gain>1e-12;s["gain_negative"]+=gain< -1e-12
                s["toward"]+=toward;s["signed_nonzero"]+=(dp if y==1 else -dp) if nz else 0
    def finish(a):
        n=int(a["n_updates"]);nz=int(a["n_nonzero_updates"]);on=int(a["archived_n_nonzero"])
        return {"n_updates":n, "n_nonzero_updates":nz, "dir_correct":int(a["dir_correct"]),
                "update_dir_acc":a["dir_correct"]/nz if nz else None,
                "update_coverage":nz/n if n else None, "flips":int(a["flips"]),
                "flip_rate":a["flips"]/n if n else None,
                "mean_abs_shift":a["abs_shift"]/n if n else 0.0,
                "mean_aligned_shift":a["signed_nonzero"]/nz if nz else None,
                "mean_brier_gain_all_updates":a["gain"]/n if n else None,
                "sum_brier_gain_all_updates":a["gain"],
                "n_gain_positive":int(a["gain_positive"]), "n_gain_negative":int(a["gain_negative"]),
                "n_gain_zero":n-int(a["gain_positive"])-int(a["gain_negative"]),
                "toward_outcome_rate_all_pairs":a["toward"]/n if n else None,
                "archived_n_nonzero":on,"archived_dir_correct":int(a["archived_dir_correct"]),
                "archived_update_dir_acc":a["archived_dir_correct"]/on if on else None}
    return {k:finish(acc[k]) for k in ("all","fundamental","market")},records

def _norm(text):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",text or "").casefold().replace("\u00ad","").replace("\u200b",""))

def evidence_check(result, root, verify=True, verifier=None):
    """Reference integrity and textual matching are distinct from semantics.
    If original/cached page evidence is absent, report not_checked, never fail.
    """
    data=Path(root)/"data"; bank=result.get("cited_evidence",{})
    counts=defaultdict(int); pages_cache={}; referenced=set()
    for h in result.get("history",[]):
        for eid in h.get("evidence",[]):
            counts["references"]+=1; referenced.add(eid)
            ev=bank.get(eid)
            if not ev:
                counts["missing_id"]+=1
            elif str(ev.get("publish_date","9999"))[:10] > str(h.get("as_of",""))[:10]:
                counts["future_reference"]+=1
            else: counts["reference_integrity_pass"]+=1
    for eid in referenced:
        ev=bank.get(eid)
        if not ev: continue
        if not verify: counts["not_checked"]+=1;continue
        if verifier is not None:
            try:
                detail=verifier(ev)
                status=detail.get("status")
            except (KeyError,TypeError,ValueError,OSError,RuntimeError):
                status="unverified";detail={}
            if status in ("verified","mismatch"):
                counts["checked"]+=1;counts[status]+=1
                counts["source_"+str(detail.get("source_kind","unknown"))]+=1
                counts["method_"+str(detail.get("method","unknown"))]+=1
            elif status=="invalid": counts["invalid"]+=1
            else: counts["not_checked"]+=1
            continue
        aid=str(ev.get("ann_id",""))
        if aid not in pages_cache:
            pages=None;source=None
            # Only local cache / PDF, no network. Restrict IDs to simple archive names.
            if re.fullmatch(r"[A-Za-z0-9_-]+",aid):
                cache=data/"raw"/"pdf_text"/f"{aid}.json"
                pdf=data/"pdf"/f"{aid}.pdf"
                try:
                    # PDF extraction directly is preferred if both are present.
                    if pdf.is_file():
                        import pymupdf
                        with pymupdf.open(pdf) as doc:
                            pages=[p.get_text("text") or "" for p in doc]
                        source="pdf"
                    elif cache.is_file():
                        pages=read_json(cache);source="cached_pages"
                except (ImportError,OSError,ValueError,RuntimeError,TypeError):
                    pages=None
            pages_cache[aid]=(pages,source)
        pages,source=pages_cache[aid]
        if not pages:
            counts["not_checked"]+=1; continue
        counts["checked"]+=1;counts[f"source_{source}"]+=1
        try:
            page=int(ev["page"]); txt=_norm(ev["text"])
            ok=0<page<=len(pages) and bool(txt) and txt in _norm(pages[page-1])
        except (ValueError,TypeError,KeyError,IndexError): ok=False
        counts["verified" if ok else "mismatch"]+=1
    counts["unique_references"]=len(referenced)
    for k in ("references","missing_id","future_reference","reference_integrity_pass","checked","verified","mismatch","not_checked","invalid","source_pdf","source_cached_pages"):
        counts[k]+=0
    return dict(counts)

def simple_baseline(task, cutoff, all_tasks, outcomes, stream):
    """Fixed, pre-specified, non-optimized rule. No future labels.
    Fundamentals: probability .65/.35 according to latest visible value, or .5.
    Market: Laplace-smoothed frequency of same-company tasks resolved strictly
    before cutoff. None of these hyperparameters is fit to the evaluation set.
    """
    d=str(cutoff)[:10]
    if task["category"]=="fundamental":
        visible=[]
        if str(stream.get("baseline_date","9999"))<=d:
            visible.extend(stream.get("baseline_fundamentals",[]))
        for e in stream.get("events",[]):
            if str(e.get("date","9999"))<=d:
                visible.extend(e.get("fundamentals_pit",[]))
        valid=[r for r in visible if str(r.get("announce_date","9999"))<=d and FUND_KEYS.get(task["metric"]) in r]
        if not valid:return .5
        try: value=float(max(valid,key=lambda r:(str(r.get("period","")),str(r.get("announce_date",""))))[FUND_KEYS[task["metric"]]])
        except (ValueError,TypeError,KeyError): return .5
        if not math.isfinite(value): return .5
        pred=value>float(task["threshold"]) if task["op"]==">" else value<float(task["threshold"])
        return .65 if pred else .35
    earlier=[]
    for tid,t in all_tasks.items():
        if tid==task["task_id"] or tid.split("-")[0]!=task["task_id"].split("-")[0] or t["category"]!="market":
            continue
        r=outcomes.get(tid,{})
        if r.get("resolved") and r.get("outcome") in (0,1) and str(r.get("resolve_date","9999"))<d:
            earlier.append(r["outcome"])
    return (1+sum(earlier))/(2+len(earlier))

def paired_robustness(left,right,seed=20261225,reps=2000):
    """Descriptive cluster-bootstrap and leave-one-company-out sensitivity.
    Sampling unit is company. Positive difference = right worse Brier.
    A bootstrap interval from eight related firms/single run is not a proof
    of statistical significance, and overlapping market windows are dependent.
    """
    if not left:return {"n":0,"n_companies":0,"difference":None,"bootstrap95":None,"loo_range":None}
    xs=defaultdict(list)
    for a,b in zip(left,right):
        if a["task_id"]!=b["task_id"] or a["outcome"]!=b["outcome"]: raise ValueError("unpaired rows")
        xs[a["code"]].append(b["brier_loss"]-a["brier_loss"])
    groups=[xs[k] for k in sorted(xs)]; num=len(groups)
    rng=random.Random(seed)
    dif=mean(x for g in groups for x in g)
    if num<2:return {"n":len(left),"n_companies":num,"difference":dif,"bootstrap95":None,"loo_range":None}
    bs=sorted(mean(v for g in rng.choices(groups,k=num) for v in g) for _ in range(reps))
    loo=[mean(v for j,g in enumerate(groups) if j!=i for v in g) for i in range(num)]
    return {"n":len(left),"n_companies":num,"difference":dif,"bootstrap95":[bs[int(.025*reps)],bs[min(reps-1,int(.975*reps))]],
            "loo_range":[min(loo),max(loo)],"bootstrap_seed":seed,"bootstrap_reps":reps,
            "interpretation":"descriptive, conditional on archived firms and model runs; not a significance claim"}
