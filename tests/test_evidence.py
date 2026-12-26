"""Offline unit tests, using a generated PDF with no user or network data."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
import pdf_store as ps
import config as C
from restore_evidence import source_url

ID = "1234567890"


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.pdfs = self.data / "pdf"
        self.pdfs.mkdir()
        self.text = self.data / "raw" / "pdf_text"
        for p in [patch.object(C, "PDF", self.pdfs), patch.object(C, "DATA", self.data),
                  patch.object(ps, "TEXT_CACHE", self.text)]:
            p.start()
            self.addCleanup(p.stop)
        self.pdf = self.pdfs / f"{ID}.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((72, 72), "Fiscal Q3 revenue was 27.5 million.")
            doc.new_page().insert_text((72, 72), "Cash flow improved.")
            doc.save(self.pdf)

    def page(self):
        return ps.read_doc_page("000001", ID, 1, "2026-10-30", "Quarter report")[0]

    def pin(self):
        doc = ps.build_page_archive(ID)
        (self.data / "evidence_manifest.json").write_text(json.dumps({
            "schema_version": 2, "documents": {ID: {
                "pdf_sha256": doc["pdf_sha256"], "page_sha256": doc["page_sha256"],
            }}}), encoding="utf-8")

    def test_new_quote_exact_offsets_and_hash(self):
        ev = self.page()
        result = ps.verify_evidence_detail(ev)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["method"], "exact_offsets_and_hash")
        self.assertEqual(result["semantic_support"], "not_assessed")
        self.assertEqual(ps.load_pages(ID)[0][ev["start"]:ev["end"]], ev["text"])

    def test_modified_text_fails(self):
        ev = self.page()
        ev["text"] = ev["text"].replace("27.5", "25.7")
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "mismatch")

    def test_legacy_normalized_match(self):
        ev = dict(ann_id=ID, page=1, text="Fiscal Q3\nrevenue was 27.5 million.")
        result = ps.verify_evidence_detail(ev)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["method"], "normalized_page_match")
        ev["page"] = 2
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "mismatch")

    def test_empty_is_invalid_missing_is_unverified(self):
        self.assertEqual(ps.verify_evidence_detail(dict(ann_id=ID, page=1, text="   "))["status"], "invalid")
        self.pdf.unlink()
        self.assertEqual(ps.verify_evidence_detail(dict(ann_id=ID, page=1, text="test"))["status"], "unverified")

    def test_pinned_archive_with_no_pdf(self):
        ev = self.page()
        self.pin()
        self.pdf.unlink()
        result = ps.verify_evidence_detail(ev)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["source_kind"], "pinned_page_archive")

    def test_unpinned_cache_not_authoritative(self):
        ev = self.page()
        self.pdf.unlink()
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "unverified")

    def test_tampered_cache_without_pdf_is_unverified(self):
        ev = self.page()
        self.pin()
        self.pdf.unlink()
        path = self.text / f"{ID}.json"
        text = json.loads(path.read_text("utf-8"))
        text["pages"][0] = text["pages"][0].replace("27.5", "25.7")
        # Even a self-consistent altered page archive cannot match the original pin.
        text["page_sha256"][0] = ps._sha(text["pages"][0])
        path.write_text(json.dumps(text))
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "unverified")

    def test_changed_pdf_is_unverified_even_with_intact_cache(self):
        ev = self.page()
        self.pin()
        self.pdf.write_bytes(self.pdf.read_bytes() + b"\nchanged\n")
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "unverified")

    def test_search_returns_exact_span(self):
        ev = ps.search_doc("000001", ID, "revenue", "2026-10-30", "Quarter report")[0]
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "verified")

    def test_unavailable_v2_source_version(self):
        ev = self.page()
        ev["pdf_sha256"] = "0" * 64
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "unverified")

    def test_unpinned_local_cache_is_rebuilt_from_real_pdf(self):
        ev = self.page()
        path = self.text / f"{ID}.json"
        altered = json.loads(path.read_text("utf-8"))
        altered["pages"][0] = "Not present in the real quarterly report."
        altered["page_sha256"][0] = ps._sha(altered["pages"][0])
        path.write_text(json.dumps(altered), "utf-8")
        self.assertEqual(ps.verify_evidence_detail(ev)["status"], "verified")
        self.assertEqual(ps.verify_evidence_detail(
            dict(ann_id=ID, page=1, text=altered["pages"][0]))["status"], "mismatch")

    def test_only_cninfo_pdf_urls(self):
        self.assertEqual(source_url("http://static.cninfo.com.cn/finalpage/2026-10-30/1234567890.PDF", ID),
                         "https://static.cninfo.com.cn/finalpage/2026-10-30/1234567890.PDF")
        with self.assertRaises(ValueError):
            source_url("https://example.org/finalpage/2026-10-30/1234567890.PDF", ID)


if __name__ == "__main__":
    unittest.main()
