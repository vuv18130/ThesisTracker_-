"""Offline fixtures only: fake CNINFO transport, synthetic PDF, fixed clock."""
import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pymupdf
import live_feed as F

NOW=datetime(2026,12,25,15,30,tzinfo=F.BEIJING)
CODE="688256";AID="1234567890"
URL=f"https://static.cninfo.com.cn/finalpage/2026-12-25/{AID}.PDF"
def pdf_bytes():
    with pymupdf.open() as d:
        p=d.new_page()
        p.insert_text((72,72),"Offline fixture only")
        return d.tobytes()
def row(aid=AID,*,code=CODE,title="2026年第三季度报告",pub=NOW-timedelta(hours=2),url=None):
    return {"secCode":code,"announcementId":aid,"announcementTitle":title,
            "announcementTime":int(pub.timestamp()*1000),"adjunctUrl":url or f"finalpage/{pub.date()}/{aid}.PDF"}
class Response:
    def __init__(self,status=200,payload=None,body=None):
        self.status_code=status;self.payload=payload;self.body=body
        self.headers={"Content-Length":str(len(body))} if body else {};self.closed=False
    def json(self):return self.payload
    def iter_content(self,chunk_size):
        for i in range(0,len(self.body),chunk_size):yield self.body[i:i+chunk_size]
    def close(self):self.closed=True
class Fake:
    def __init__(self,*replies):self.replies=list(replies);self.calls=[]
    def request(self,method,url,**kw):
        self.calls.append((method,url,kw))
        if not self.replies:raise AssertionError("unexpected request")
        return self.replies.pop(0)
def org():return Response(payload={"stockList":[{"code":CODE,"orgId":"test-org"}]})
def page(rows=None,more=False):return Response(payload={"announcements":rows or [],"hasMore":more})
def pdf():return Response(body=pdf_bytes())

class FeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.clock=lambda:NOW
        self.sleeps=[]
    def scan(self,session,**kw):
        return F.poll_feed(self.root,codes=[CODE],session=session,permit_network=True,
                           clock=self.clock,sleeper=self.sleeps.append,**kw)
    def test_guard(self):
        t=Fake(org())
        with self.assertRaises(F.FeedError):
            F.poll_feed(self.root,codes=[CODE],session=t)
        self.assertEqual(t.calls,[])
        self.assertEqual(F.read_status(self.root)["state"],"not_started")
    def test_live_and_hash_and_dedup(self):
        a=Fake(org(),page([row()]),pdf())
        rec=self.scan(a)[0]
        self.assertEqual(rec["delivery_kind"],"initial_backfill")
        self.assertEqual(rec["source"],"cninfo_poll")
        self.assertEqual(rec["publish_at"],"2026-12-25T13:30:00+08:00")
        self.assertEqual(rec["observed_at"],NOW.isoformat())
        self.assertEqual(rec["pdf_sha256"],hashlib.sha256(Path(rec["pdf_path"]).read_bytes()).hexdigest())
        self.assertEqual(rec["report_period"],"20260930")
        self.assertTrue(rec["is_formal_report"])
        self.assertEqual(rec["publish_precision"],"provider_timestamp_intraday_unverified")
        self.assertEqual(len(a.calls),3);self.assertEqual(self.sleeps,[1.5,1.5])
        self.assertTrue(all(call[2]["allow_redirects"] is False for call in a.calls))
        b=Fake(page([row()]))
        self.assertEqual(self.scan(b),[])
        self.assertEqual(len(F.list_feed(self.root)),1)
        self.assertEqual(F.read_status(self.root)["state"],"complete")
    def test_incremental(self):
        self.scan(Fake(org(),page()))
        self.clock=lambda:NOW+timedelta(hours=1)
        rec=self.scan(Fake(page([row(pub=NOW+timedelta(minutes=10))]),pdf()))[0]
        self.assertEqual(rec["delivery_kind"],"incremental")
    def test_429_stop(self):
        a=Fake(org(),page([row()]),Response(status=429),pdf())
        with self.assertRaises(F.FeedRateLimited):self.scan(a)
        self.assertEqual(len(a.calls),3)
        self.assertEqual(F.read_status(self.root)["state"],"rate_limited")
        self.assertEqual(F.list_feed(self.root),[])
    def test_host_and_stock_rejected(self):
        for bad in [row(url="https://example.test/"+AID+".PDF"),row(code="000001")]:
            a=Fake(org(),page([bad])) if not (self.root/"feed/org_ids.json").exists() else Fake(page([bad]))
            with self.assertRaises(F.FeedError):self.scan(a)
            self.assertEqual(F.list_feed(self.root),[])
            self.assertFalse(any(url.startswith("https://example.test") for _,url,_ in a.calls))
    def test_future_rejected(self):
        with self.assertRaises(F.FeedError):self.scan(Fake(org(),page([row(pub=NOW+timedelta(minutes=1))])))
    def test_page_limit(self):
        a=Fake(org(),page([row()],more=True),pdf())
        self.assertEqual(len(self.scan(a,max_pages=1)),1)
        st=F.read_status(self.root);self.assertEqual(st["state"],"partial")
        self.assertEqual(st["partial_codes"][0]["reason"],"page_limit_reached")
        self.assertEqual(st["complete_codes"],[])
    def test_document_budget(self):
        aid2="1234567891"
        a=Fake(org(),page([row(),row(aid2)]),pdf())
        self.assertEqual(len(self.scan(a,max_documents=1)),1)
        self.assertEqual(len(a.calls),3)
        self.assertEqual(F.read_status(self.root)["state"],"partial")
    def test_bad_pdf(self):
        with self.assertRaises(F.FeedError):
            self.scan(Fake(org(),page([row()]),Response(body=b"%PDF-broken")))
        self.assertEqual(F.list_feed(self.root),[])
    def test_local_import(self):
        p=self.root/"fixture.pdf";p.write_bytes(pdf_bytes())
        meta={"ann_id":AID,"code":CODE,"title":"2026年度业绩预告","published_at":"2026-12-24","source_url":URL}
        a=F.import_local(self.root,metadata=meta,pdf_path=p,clock=self.clock)
        self.assertFalse(a["is_live"]);self.assertEqual(a["delivery_kind"],"local_import")
        self.assertEqual(a["publish_precision"],"date")
        self.assertEqual(a["published_at"],"2026-12-24")
        self.assertEqual(a["disclosure_type"],"forecast")
        self.assertEqual(len(F.list_feed(self.root)),1)
        b=F.import_local(self.root,metadata=meta,pdf_path=p,clock=self.clock)
        self.assertEqual(a,b)
        p.write_bytes(pdf_bytes())
        if hashlib.sha256(p.read_bytes()).hexdigest()!=a["pdf_sha256"]:
            with self.assertRaises(F.FeedError):F.import_local(self.root,metadata=meta,pdf_path=p,clock=self.clock)
    def test_title_not_proof(self):
        self.assertEqual(F.classify("2026年三季度报告摘要"),("其他","other",None))
        self.assertEqual(F.classify("2026年年度报告"),("年报","first_report","20261231"))
        self.assertEqual(F.classify("2026年年度业绩快报"),("业绩预告","forecast",None))

if __name__=="__main__":unittest.main()
