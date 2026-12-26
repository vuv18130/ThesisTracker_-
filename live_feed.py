"""Explicit bounded CNINFO ingestion for ThesisTracker live observations.

Importing this module or reading the ledger makes no network requests. A scan
requires permit_network=True. Each accepted record is durable, with original PDF
bytes/sha256 and source/receipt timestamps kept distinct. Initial scans are
backfill, not proof of real-time arrival. Provider time is an unverified intraday
timestamp; classification is title-based, not a verified first-release claim.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Callable, Sequence
from urllib.parse import urlsplit
import uuid

import pymupdf
from pit_dates import identify_period

BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")
CODES = ("688256", "688041", "688981", "002371", "688008", "300308", "601138", "002230")
ORG_URL = "https://www.cninfo.com.cn/new/data/szse_stock.json"
QUERY_URL = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
PDF_HOST = "static.cninfo.com.cn"
UA={"User-Agent":"ThesisTracker-course-project/3.0 (bounded public announcement monitor)",
    "Accept":"application/json, application/pdf, */*"}
PAGE_SIZE=20
MAX_PDF_BYTES=32*1024*1024

class FeedError(RuntimeError): pass
class FeedRateLimited(FeedError): pass

def _now(clock: Callable | None) -> datetime:
    d = clock() if clock else datetime.now(BEIJING)
    if not isinstance(d,datetime) or d.tzinfo is None or d.utcoffset() is None:
        raise FeedError("clock must supply an aware datetime")
    return d.astimezone(BEIJING)

def _iso(d: datetime) -> str:
    return d.astimezone(BEIJING).isoformat(timespec="seconds")

def _read(path: Path, default=None):
    if not path.exists(): return default
    return json.loads(path.read_text("utf-8"))

def _atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".part")
    try:
        with tmp.open("xb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

def _write(path: Path, obj):
    _atomic(path,(json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))

def _dir(root: Path) -> Path:
    return Path(root).resolve()/"feed"

@contextmanager
def _exclusive(root: Path):
    d=_dir(root);d.mkdir(parents=True,exist_ok=True)
    lock=d/"ingest.lock"
    try:
        handle=lock.open("x")
    except FileExistsError as exc:
        raise FeedError("feed 已被使用；若上次进程异常退出，请确认无活跃进程后清理 ingest.lock") from exc
    try:
        with handle: handle.write(str(os.getpid()))
        yield d
    finally:
        lock.unlink(missing_ok=True)

def classify(title: str) -> tuple[str,str,str|None]:
    """Category, disclosure type, report-period candidate (title only)."""
    if re.search(r"业绩预告|业绩预[增减亏盈]|业绩快报|业绩预告修正",title):
        return "业绩预告","forecast",None
    for category in ("年报","半年报","一季报","三季报"):
        period=identify_period(title,category)
        if period:
            return category,"first_report",period
    return "其他","other",None

def _title(t) -> str:
    if not isinstance(t,str): raise FeedError("missing announcement title")
    # API may surround matches with em tags; do not render arbitrary HTML.
    s=re.sub(r"</?em>","",str(t)).strip()
    if not s or len(s)>500 or "<" in s or ">" in s or any(ord(c)<32 for c in s):
        raise FeedError("公告标题不符合预期")
    return s

def _ann_id(value) -> str:
    s=str(value)
    if not re.fullmatch(r"[0-9]{8,20}",s):
        raise FeedError("invalid announcement ID")
    return s

def _url(value, ann_id: str) -> str:
    s=str(value)
    if s.startswith("finalpage/"):s="https://"+PDF_HOST+"/"+s
    elif s.startswith("/finalpage/"):s="https://"+PDF_HOST+s
    elif s.startswith("http://"+PDF_HOST+"/"):s="https://"+s[len("http://"):]
    u=urlsplit(s)
    if u.scheme!="https" or u.netloc!=PDF_HOST or u.query or u.fragment:
        raise FeedError("PDF must come from the official CNINFO HTTPS static host")
    m=re.fullmatch(r"/finalpage/(20\d{2}-\d{2}-\d{2})/([0-9]+)\.[pP][dD][fF]",u.path)
    if not m or m.group(2)!=ann_id:
        raise FeedError("PDF path and announcement ID mismatch")
    try:date.fromisoformat(m.group(1))
    except ValueError as e:raise FeedError("invalid PDF path date") from e
    return s

def _published(value, observed: datetime, *, provider=False):
    """Provider millisecond time or an aware ISO instant/date from local import."""
    try:
        if provider:
            if isinstance(value,bool) or not re.fullmatch(r"\d{13}",str(value)):
                raise ValueError("expected Unix milliseconds")
            d=datetime.fromtimestamp(int(value)/1000,tz=BEIJING)
            precision="provider_timestamp_intraday_unverified"
        elif isinstance(value,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
            day=date.fromisoformat(value)
            if day>observed.date():raise ValueError("future day")
            return day.isoformat(),"date"
        else:
            d=datetime.fromisoformat(str(value))
            if d.tzinfo is None or d.utcoffset() is None:
                raise ValueError("timezone required")
            precision="imported_timestamp"
        if d>observed:raise ValueError("future timestamp")
        return _iso(d),precision
    except (TypeError,ValueError,OverflowError,OSError) as e:
        raise FeedError(f"invalid publication time: {e}") from e

def _metadata(meta:dict, observed:datetime, *, provider=False, code=None):
    if not isinstance(meta,dict):raise FeedError("invalid announcement object")
    aid=_ann_id(meta.get("announcementId" if provider else "ann_id",meta.get("id")))
    c=str(meta.get("secCode" if provider else "code",""))
    if c not in CODES or (code is not None and c!=code):
        raise FeedError("announcement stock code is not the requested universe member")
    title=_title(meta.get("announcementTitle" if provider else "title",""))
    pub,precision=_published(meta.get("announcementTime" if provider else "publish_at",meta.get("published_at")),observed,provider=provider)
    url=_url(meta.get("adjunctUrl" if provider else "url",meta.get("source_url")),aid)
    if url.split("/")[-2]!=pub[:10]:
        # CNINFO path date can differ because the PDF is staged before release.
        path_alignment="different_path_date_not_used_as_publication_time"
    else:path_alignment="matches_publication_date"
    category,kind,period=classify(title)
    return {"ann_id":aid,"id":aid,"code":c,"title":title,
            "publish_at":pub,"published_at":pub,"publish_precision":precision,
            "url":url,"source_url":url,"pdf_path_date_check":path_alignment,
            "category":category,"disclosure_type":kind,"report_period":period,
            "is_formal_report":kind=="first_report",
            "formal_report_classification":"title_candidate_not_verified_first_release"}

def _pdf_info(buf:bytes):
    if not 0<len(buf)<=MAX_PDF_BYTES or not buf.startswith(b"%PDF-") or b"%%EOF" not in buf[-4096:]:
        raise FeedError("invalid, truncated, or oversized PDF")
    try:
        with pymupdf.open(stream=buf,filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass or not (1<=len(document)<=2000):
                raise FeedError("PDF is encrypted or invalid, or has too many pages")
            return hashlib.sha256(buf).hexdigest(),len(document)
    except (ValueError,RuntimeError) as e:
        raise FeedError("PDF parse failure") from e

def _record_path(d:Path, m:dict):
    return d/"records"/(m["code"]+"-"+m["ann_id"]+".json")

def _prior(d:Path, m:dict):
    rec=_read(_record_path(d,m))
    if rec:
        for k in ("ann_id","code","title","publish_at","url"):
            if rec[k]!=m[k]:raise FeedError("same announcement ID has conflicting metadata")
        pdf=d/"pdf"/(rec["ann_id"]+"-"+rec["pdf_sha256"]+".pdf")
        if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest()!=rec["pdf_sha256"]:
            raise FeedError("prior PDF missing or hash mismatch")
    return rec

def _commit(d:Path, m:dict, buf:bytes, *, observed:datetime, source:str, kind:str, parsed=None):
    digest,pages=parsed if parsed else _pdf_info(buf)
    prior=_prior(d,m)
    if prior:
        if prior["pdf_sha256"]!=digest:raise FeedError("same announcement ID has conflicting PDF bytes")
        return None
    pdf=d/"pdf"/(m["ann_id"]+"-"+digest+".pdf")
    if pdf.exists() and hashlib.sha256(pdf.read_bytes()).hexdigest()!=digest:
        raise FeedError("archive PDF hash conflict")
    if not pdf.exists():_atomic(pdf,buf)
    rec={**m,"observed_at":_iso(observed),"pdf_path":str(pdf),
         "pdf_sha256":digest,"pdf_pages":pages,"pdf_bytes":len(buf),
         "source":source,"is_live":source=="cninfo_poll",
         "delivery_kind":kind,
         "archive_provenance":"official_https_fetch" if source=="cninfo_poll" else "user_supplied_pdf_not_independently_retrieved"}
    _write(_record_path(d,m),rec);return rec

def list_feed(root:Path) -> list[dict]:
    """Read-only. Verify saved document hash before presenting it as available."""
    records=[]
    for p in (_dir(root)/"records").glob("*.json"):
        record=_read(p)
        if record:
            # Resolve relative to the archive, allowing a moved self-contained run.
            pdf=_dir(root)/"pdf"/(record["ann_id"]+"-"+record["pdf_sha256"]+".pdf")
            if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest()!=record["pdf_sha256"]:
                raise FeedError(f"stored document missing or corrupted: {record['ann_id']}")
            record["pdf_path"]=str(pdf); records.append(record)
    return sorted(records,key=lambda r:(r["observed_at"],r["code"],r["ann_id"]))

def read_status(root:Path) -> dict:
    return _read(_dir(root)/"last_poll.json",{"state":"not_started"})

def import_local(root:Path, *, metadata:dict, pdf_path:Path, clock:Callable|None=None):
    """Copy provided local PDF into the archive. Never label it as a live poll."""
    p=Path(pdf_path)
    if not p.is_file() or p.stat().st_size>MAX_PDF_BYTES:
        raise FeedError("missing or oversized local PDF")
    with _exclusive(root) as d:
        m=_metadata(metadata,_now(clock));buf=p.read_bytes()
        parsed=_pdf_info(buf)
        existing=_prior(d,m)
        if existing:
            if existing["pdf_sha256"]!=parsed[0]:raise FeedError("local PDF conflicts with archived ID")
            return existing
        return _commit(d,m,buf,observed=_now(clock),source="local_import",kind="local_import",parsed=parsed)

class _BoundedClient:
    def __init__(self,session,sleeper):
        self.session=session
        self.sleeper=sleeper or time.sleep
        self.calls=0
        self.deadline=time.monotonic()+180
    def check_deadline(self):
        if time.monotonic()>=self.deadline:raise FeedError("scan time budget exhausted")
    def request(self,method,url,**kwargs):
        self.check_deadline()
        if self.calls: self.sleeper(1.5)
        self.check_deadline()
        self.calls+=1
        try:
            remaining=max(0.1,self.deadline-time.monotonic())
            r=self.session.request(method,url,headers=UA,timeout=(min(8,remaining),min(30,remaining)),
                                   allow_redirects=False,**kwargs)
        except OSError as e:
            raise FeedError("CNINFO connection failed: "+type(e).__name__) from e
        if r.status_code==429:
            r.close();raise FeedRateLimited("CNINFO returned HTTP 429; polling stopped, do not retry automatically")
        if not 200<=r.status_code<300:
            r.close();raise FeedError(f"CNINFO HTTP {r.status_code}; stopped without retry")
        return r

def _json_request(client,method,url,**kwargs):
    r=client.request(method,url,**kwargs)
    try:
        payload=r.json()
        if not isinstance(payload,dict):raise FeedError("unexpected CNINFO response")
        return payload
    except ValueError as e:raise FeedError("CNINFO response not JSON") from e
    finally:r.close()

def _download(client,url):
    r=client.request("GET",url,stream=True)
    try:
        n=r.headers.get("Content-Length")
        if n:
            if not re.fullmatch(r"\d+",str(n)) or int(n)>MAX_PDF_BYTES:raise FeedError("PDF length invalid or exceeds limit")
        parts=[];size=0
        for chunk in r.iter_content(chunk_size=65536):
            client.check_deadline()
            if not chunk:continue
            size+=len(chunk)
            if size>MAX_PDF_BYTES:raise FeedError("PDF exceeds limit")
            parts.append(chunk)
        return b"".join(parts)
    finally:r.close()

def poll_feed(root:Path, *, codes:Sequence[str]|None=None, lookback_days:int=1,
              max_pages:int=2, max_documents:int=20, permit_network:bool=False,
              session=None, clock:Callable|None=None, sleeper:Callable|None=None) -> list[dict]:
    """One bounded sequential scan; caller, not module, decides whether to scan.

    Initial scan backfills a date window. Subsequent scans overlap that window to
    find late listings; ledger deduplicates them. Partial/error scans never
    advance per-code coverage and cannot silently declare full history coverage.
    Source URL and redirect policy fixed; no alternate providers/proxies/retries.
    """
    if not permit_network:raise FeedError("explicit permit_network=True is required for a CNINFO scan")
    if not isinstance(lookback_days,int) or not 1<=lookback_days<=7 or not isinstance(max_pages,int) or not 1<=max_pages<=3 or not isinstance(max_documents,int) or not 1<=max_documents<=30:
        raise FeedError("invalid bounded scan parameters")
    selected=list(dict.fromkeys(codes if codes is not None else CODES))
    if not selected or any(c not in CODES for c in selected):raise FeedError("scan limited to the eight configured companies")
    seen=[];new=[];partial=[];done=[]
    now=_now(clock);start=(now.date()-timedelta(days=lookback_days)).isoformat();end=now.date().isoformat()
    if session is None:
        try: import requests
        except ImportError as e: raise FeedError("live polling requires requests; install the project requirements") from e
        sess=requests.Session()
    else: sess=session
    client=_BoundedClient(sess,sleeper)
    with _exclusive(root) as d:
        cursors=_read(d/"cursors.json",{})
        state={"state":"running","started_at":_iso(now),"window_start":start,"window_end":end,
               "max_pages":max_pages,"max_documents":max_documents,"codes":selected}
        _write(d/"last_poll.json",state)
        try:
            orgs=_read(d/"org_ids.json")
            if orgs is None:
                payload=_json_request(client,"GET",ORG_URL)
                rows=payload.get("stockList")
                if not isinstance(rows,list):raise FeedError("missing CNINFO stockList")
                orgs={}
                for row in rows:
                    if isinstance(row,dict) and row.get("code") in CODES and re.fullmatch(r"[A-Za-z0-9_-]{1,40}",str(row.get("orgId",""))):
                        orgs[row["code"]]=str(row["orgId"])
                if not all(c in orgs for c in selected):raise FeedError("universe org ID missing")
                _write(d/"org_ids.json",orgs)
            for code in selected:
                if len(new)>=max_documents:
                    partial.append({"code":code,"reason":"document_budget_exhausted"});continue
                org=orgs.get(code)
                if not org or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",org):raise FeedError("invalid cached org ID")
                complete=True
                for page in range(1,max_pages+1):
                    req={"pageNum":page,"pageSize":PAGE_SIZE,"column":"sse" if code.startswith("6") else "szse",
                         "tabName":"fulltext","stock":f"{code},{org}","searchkey":"","secid":"",
                         "category":"","trade":"","plate":"","seDate":start+"~"+end,
                         "sortName":"time","sortType":"desc","isHLtitle":"false"}
                    data=_json_request(client,"POST",QUERY_URL,data=req)
                    announcements=data.get("announcements")
                    more=data.get("hasMore")
                    if announcements is None:announcements=[]
                    if not isinstance(announcements,list) or len(announcements)>PAGE_SIZE or not isinstance(more,bool):
                        raise FeedError("unexpected CNINFO announcement page")
                    for row in announcements:
                        m=_metadata(row,_now(clock),provider=True,code=code)
                        if not start<=m["publish_at"][:10]<=end:
                            raise FeedError("announcement outside requested date window")
                        seen.append((code,m["ann_id"]))
                        if _prior(d,m):continue
                        if len(new)>=max_documents:
                            complete=False;break
                        old=cursors.get(code)
                        kind=("initial_backfill" if not old else
                              "overlap_backfill" if m["publish_at"]<=old else "incremental")
                        buf=_download(client,m["url"])
                        parsed=_pdf_info(buf)
                        rec=_commit(d,m,buf,observed=_now(clock),source="cninfo_poll",kind=kind,parsed=parsed)
                        if rec:new.append(rec)
                    if not complete:partial.append({"code":code,"reason":"document_budget_exhausted"});break
                    if not more:break
                    if page==max_pages:
                        complete=False;partial.append({"code":code,"reason":"page_limit_reached"})
                if complete:done.append(code)
            for c in done:cursors[c]=_iso(now)
            _write(d/"cursors.json",cursors)
            state["state"]="partial" if partial else "complete"
        except Exception as exc:
            state["state"]="rate_limited" if isinstance(exc,FeedRateLimited) else "error"
            state["error"]=str(exc)
            raise
        finally:
            state.update(finished_at=_iso(_now(clock)),network_requests=client.calls,
                         received=len(new),seen_count=len(set(seen)),complete_codes=done,
                         partial_codes=partial)
            _write(d/"last_poll.json",state)
            if session is None:sess.close()
    return new

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent/"live_data")
    sub=parser.add_subparsers(dest="command",required=True)
    scan=sub.add_parser("poll",help="Explicit one-shot public CNINFO scan")
    scan.add_argument("--permit-network",action="store_true",required=True)
    scan.add_argument("--codes",nargs="+",choices=CODES)
    scan.add_argument("--lookback-days",type=int,default=1)
    local=sub.add_parser("import",help="Local PDF, not a live network observation")
    local.add_argument("--metadata",type=Path,required=True)
    local.add_argument("--pdf",type=Path,required=True)
    sub.add_parser("list");sub.add_parser("status")
    a=parser.parse_args()
    if a.command=="poll": out=poll_feed(a.root,codes=a.codes,lookback_days=a.lookback_days,permit_network=a.permit_network)
    elif a.command=="import":out=import_local(a.root,metadata=json.loads(a.metadata.read_text("utf-8")),pdf_path=a.pdf)
    elif a.command=="status":out=read_status(a.root)
    else:out=list_feed(a.root)
    print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=="__main__":main()
