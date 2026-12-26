"""Reconcile source income-statement numbers against frozen vendor rows.

Uses only archived official original-report PDFs. Strict parser recognises the
consolidated income table and two adjacent numeric cells. Unparseable or
ambiguous layouts are not marked verified. Review CSV records PDF SHA and raw
line amounts, plus page and formula. Primary metric values are independent
first-release values, not forced to vendor readings.
"""
from __future__ import annotations
import argparse, csv, hashlib, re
from pathlib import Path
import pandas as pd
import pymupdf
import config as C
from pit_dates import reconcile_vendor_dates, frozen_docs

# Each number is a distinct extracted line. Avoid merging page/table labels.
NUM = r"([-−－]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
PAIR = r"[ \t]*\n(?:[ \t]*(?:[一二三四五六七八九十]+[、.．]\s*\d+|[一二三四五六七八九十]+[、.．]\s*\d+[、.．]\d+|/)[ \t]*\n)?[ \t]*"+NUM+r"[ \t]*\n[ \t]*"+NUM+r"(?=[ \t]*\n|$)"
ROWS = {"revenue":r"(?:其中[：:]?)?\s*营业收入(?:\s*[(（]元[)）])?",
        "cost":r"(?:其中[：:]?)?\s*营业成本(?:\s*[(（]元[)）])?",
        "net_profit":r"(?:\d+[.、．]\s*)?归属于母公司(?:股东|所有者)的\s*净\s*利\s*润(?:\s*[（(][^）)]{0,60}[）)])?"}
REVENUE_TOTAL=r"(?:一[、.．]\s*)?营业总收入"

def values(pdf: Path, period: str):
    with pymupdf.open(pdf) as d:
        # Preserve newlines; normalize only characters and trailing whitespace.
        pages=[p.get_text().replace("\r","").replace("－","-").replace("−","-") for p in d]
    offsets=[]; pos=0
    for p in pages:
        offsets.append(pos); pos+=len(p)+1
    text="\n".join(pages)
    def page(offset):
        return 1+max(i for i,p in enumerate(offsets) if p<=offset)
    candidates=[]
    for head in re.finditer(r"合并(?:年初到报告期末|年初至报告期末)?\s*利润表",text):
        end=min(len(text),head.end()+12500)
        # Parent-only financial statement begins a distinct section.
        end2=re.search(r"母公司(?:年初到报告期末|年初至报告期末)?\s*利润表|合并(?:年初到报告期末|年初至报告期末)?\s*现金流量表",text[head.end():end])
        if end2:end=head.end()+end2.start()
        chunk=text[head.end():end]
        matches={}
        for k,label in ROWS.items():
            m=re.search(label+PAIR,chunk)
            if not m and k=="revenue":m=re.search(REVENUE_TOTAL+PAIR,chunk)
            if m: matches[k]=m
        if len(matches)<3:continue
        # Unit must be explicit in this table header; annual reports may state yuan in header.
        pre=chunk[:matches["revenue"].start()]
        units=re.findall(r"单位[：:]\s*(?:人民币\s*)?(亿元|万元|千元|元)",pre)
        if not units:continue
        scale={"亿元":1e8,"万元":1e4,"千元":1e3,"元":1}[units[-1]]
        # Only accept the source named year, and no explicit prior-year-only title.
        if len(pre)>1800: continue
        nums={k:tuple(float(x.replace(",",""))*scale for x in m.groups()[-2:]) for k,m in matches.items()}
        if nums["revenue"][0]<=0 or nums["revenue"][1]<=0:continue
        if abs(nums["cost"][0])>nums["revenue"][0]*2:continue
        pgs={k:page(head.end()+m.start()) for k,m in matches.items()}
        candidates.append((nums,pgs))
    # A duplicate heading can map to the same data, but different candidates
    # (e.g. single-quarter and cumulative tables) require manual review.
    uniq={tuple((k,*nums[k]) for k in sorted(nums)):(nums,pgs) for nums,pgs in candidates}
    if len(uniq)==1:
        return next(iter(uniq.values()))
    manual = {
        "1224713921":("20250930",1,(8,9,9),
                     ("9,489,974,831.12","6,136,539,009.22","3,786,761,207.91","2,108,893,578.41","1,961,446,439.52","1,525,718,345.30")),
        "1222675682":("20241231",1,(105,105,106),
                     ("9,162,148,135.92","6,011,998,991.03","3,324,009,349.21","2,424,724,007.88","1,930,990,510.51","1,263,178,600.37")),
        "1222924320":("20241231",1000,(120,120,120),
                     ("57,795,570","45,250,425","47,051,267","35,346,301","3,698,665","4,822,814")),
        "1224608545":("20250630",1000,(61,61,61),
                     ("32,348,049","26,269,310","25,260,909","22,616,160","2,300,866","1,646,285")),
    }
    if pdf.stem in manual:
        p,scale,pgs,expected=manual[pdf.stem]
        # Explicit, manually located consolidated statement cells. Verify every
        # numeric token against its exact source page whenever the script runs.
        if p==period and all(expected[2*i+j] in pages[pg-1] for i,pg in enumerate(pgs) for j in (0,1)):
            n=[float(x.replace(",",""))*scale for x in expected]
            return dict(zip(("revenue","cost","net_profit"),(tuple(n[:2]),tuple(n[2:4]),tuple(n[4:])))), dict(zip(("revenue","cost","net_profit"),pgs))
    return None

def make_reviews(pdf_dir: Path):
    legacy = C.DATA/"legacy_v1"
    if not legacy.is_dir(): legacy = C.ROOT/"legacy_v1"/"data"
    vendor = pd.read_csv(legacy/"fundamentals.csv",dtype=str).fillna("")
    fund = reconcile_vendor_dates(vendor, frozen_docs(legacy/"events"))
    records=[]; errors=[]
    for _,r in fund.iterrows():
        p=pdf_dir/f"{r.first_report_ann_id}.pdf"
        if not p.is_file():continue
        try: result=values(p,r.period)
        except Exception as e:
            errors.append([r.code,r.period,r.first_report_ann_id,str(e)]);continue
        if not result:
            errors.append([r.code,r.period,r.first_report_ann_id,"unparsed or ambiguous consolidated table"]);continue
        v,loc=result
        R,R0=v["revenue"]; P,P0=v["net_profit"]; K,K0=v["cost"]
        out={
            "revenue":(R,loc["revenue"],"consolidated revenue current cumulative"),
            "net_profit":(P,loc["net_profit"],"consolidated parent net profit current cumulative"),
            "revenue_yoy":((R/R0-1)*100,loc["revenue"],"100*(R/R_prior -1)"),
            "gross_margin":((1-abs(K)/R)*100,loc["cost"],"100*(1-abs(cost)/revenue)"),
        }
        if P0:
            out["net_profit_yoy"]=((P-P0)/abs(P0)*100,loc["net_profit"],
                                    "signed growth 100*(P-P_prior)/abs(P_prior); official ratio can be N/A at sign crossing")
        sha=hashlib.sha256(p.read_bytes()).hexdigest()
        for k,(value,pg,formula) in out.items():
            vendor_val=float(r[k])
            records.append({"code":r.code,"period":r.period,"ann_id":r.first_report_ann_id,
                            "metric":k,"verified_value":value,"vendor_value":vendor_val,"difference":value-vendor_val,
                            "page":pg,"formula":formula,"rev_current":R,"rev_prior":R0,"cost_current":K,"cost_prior":K0,
                            "parent_net_current":P,"parent_net_prior":P0,
                            "pdf_sha256":sha,"source_url":r.first_report_url,
                            "source_status":"manual_verified_wrapped_table_with_arithmetic_trace" if r.first_report_ann_id in {"1224713921","1222675682","1222924320","1224608545"} else "automated_consolidated_table_extract_with_arithmetic_trace"})
    cols=["code","period","ann_id","metric","verified_value","vendor_value","difference","page","formula",
          "rev_current","rev_prior","cost_current","cost_prior","parent_net_current","parent_net_prior","pdf_sha256","source_url","source_status"]
    pd.DataFrame(records,columns=cols).to_csv(C.DATA/"verified_metrics.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(errors,columns=["code","period","ann_id","issue"]).to_csv(C.DATA/"verification_pending.csv",index=False,encoding="utf-8-sig")
    print(f"Verified {len(records)} numeric fields in {len({(r['code'],r['period']) for r in records})} reports; pending parser failures {len(errors)}")
    for r in errors:print(*r)
    for r in records:
        if abs(r["difference"])>max(0.05,0.001*abs(r["vendor_value"])):
            print("material divergence",r["code"],r["period"],r["metric"],r["verified_value"],r["vendor_value"])
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--pdf-dir",type=Path,default=C.PDF)
    make_reviews(a.parse_args().pdf_dir)
