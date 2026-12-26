"""Page-indexed source evidence, with independent PDF provenance and lexical verification.

Evidence is not a semantic entailment claim. Historical snippets can be checked for a
normalized match on the claimed page; V2 evidence also pins the precise source bytes,
raw page text and exact offsets. A missing source is 'unverified', never a mismatch.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

import pymupdf

import config as C

TEXT_CACHE = C.RAW / "pdf_text"
_VERSION = 2
_ID_RE = re.compile(r"[0-9]{8,20}\Z")
_HEX_RE = re.compile(r"[a-f0-9]{64}\Z")


def _checked_id(ann_id: str) -> str:
    text = str(ann_id)
    if not _ID_RE.fullmatch(text):
        raise ValueError("Invalid CNINFO announcement ID")
    return text


def _sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    return re.sub(r"\s+", "", text.replace("\u00ad", "").replace("\u200b", ""))


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Different stocks may be evaluated in parallel; use an exclusive temp name.
    from tempfile import NamedTemporaryFile
    f = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                           prefix=f".{path.name}.", suffix=".tmp", delete=False)
    temp = Path(f.name)
    try:
        with f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _manifest() -> dict:
    p = C.DATA / "evidence_manifest.json"
    if not p.is_file():
        return {}
    doc = json.loads(p.read_text("utf-8"))
    items = doc.get("documents")
    if doc.get("schema_version") != _VERSION or not isinstance(items, dict):
        raise ValueError("Unsupported evidence manifest")
    return items


def _validate_archive(archive: dict, ann_id: str, trusted_pdf_sha256=None,
                      trusted_page_sha256=None) -> None:
    if not isinstance(archive, dict) or archive.get("schema_version") != _VERSION:
        raise ValueError("Missing versioned PDF archive")
    if str(archive.get("announcement_id")) != ann_id:
        raise ValueError("Announcement does not match the cached ID")
    pages = archive.get("pages")
    if not isinstance(pages, list) or not pages or any(not isinstance(x, str) for x in pages):
        raise ValueError("Invalid archive pages")
    pdf_sha256 = archive.get("pdf_sha256")
    if not isinstance(pdf_sha256, str) or not _HEX_RE.fullmatch(pdf_sha256):
        raise ValueError("Invalid original PDF hash")
    if trusted_pdf_sha256 and trusted_pdf_sha256 != pdf_sha256:
        raise ValueError("Cache PDF hash does not match the source version")
    actual = [_sha(page) for page in pages]
    if archive.get("page_sha256") != actual:
        raise ValueError("Cached page text fails its SHA-256 fingerprint")
    if trusted_page_sha256 is not None and trusted_page_sha256 != actual:
        raise ValueError("Cached page text does not match the source manifest")


def build_page_archive(ann_id: str, *, pdf: Path | None = None,
                       trusted_pdf_sha256: str | None = None,
                       trusted_page_sha256: list[str] | None = None) -> dict:
    """Extract verbatim page text from local public PDF bytes, pin both layers."""
    aid = _checked_id(ann_id)
    pdf = pdf or C.PDF / f"{aid}.pdf"
    raw = pdf.read_bytes()
    digest = _sha(raw)
    if trusted_pdf_sha256 and digest != trusted_pdf_sha256:
        raise ValueError("PDF hash differs from pinned source")
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("Locked source PDF cannot be verified")
        pages = [page.get_text("text") or "" for page in doc]
    if not pages:
        raise ValueError("No pages extracted from source PDF")
    archive = {"schema_version": _VERSION, "announcement_id": aid, "pdf_sha256": digest,
               "extractor": f"PyMuPDF {pymupdf.VersionBind}",
               "page_sha256": [_sha(x) for x in pages], "pages": pages}
    _validate_archive(archive, aid, trusted_pdf_sha256, trusted_page_sha256)
    _atomic_json(TEXT_CACHE / f"{aid}.json", archive)
    return archive


def load_document(ann_id: str) -> tuple[dict | None, str, str]:
    """Return (archive, source_kind, reason). No network or untrusted excerpt fallback."""
    try:
        aid = _checked_id(ann_id)
        manifest = _manifest()
        entry = manifest.get(aid, {})
        expected_pdf_hash = entry.get("pdf_sha256")
        expected_page_hashes = entry.get("page_sha256")
        path = C.PDF / f"{aid}.pdf"
        cache = TEXT_CACHE / f"{aid}.json"
        raw_hash = _sha(path.read_bytes()) if path.exists() else None
        if expected_pdf_hash and raw_hash and raw_hash != expected_pdf_hash:
            raise ValueError("Local PDF differs from pinned source in the manifest")
        if cache.exists():
            try:
                archive = json.loads(cache.read_text("utf-8"))
                if expected_pdf_hash and expected_page_hashes is not None:
                    _validate_archive(archive, aid, expected_pdf_hash, expected_page_hashes)
                    return archive, "local_pdf" if raw_hash else "pinned_page_archive", ""
                # Without a trusted full-page manifest, validate by re-extracting the actual PDF.
            except (OSError, ValueError):
                # A real source PDF can repair a bad/stale cache. A bad cache alone cannot verify anything.
                if not raw_hash:
                    raise
        if raw_hash:
            archive = build_page_archive(aid, pdf=path, trusted_pdf_sha256=expected_pdf_hash or raw_hash,
                                         trusted_page_sha256=expected_page_hashes)
            return archive, "local_pdf", ""
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
        return None, "none", str(exc)
    return None, "none", "Source PDF or manifest-pinned full-page archive unavailable"


def load_pages(ann_id: str) -> list[str]:
    archive, _, _ = load_document(ann_id)
    return archive["pages"] if archive else []


def make_ev(code: str, ann_id: str, page: int, start: int, end: int, text: str,
            publish_date: str, title: str, archive: dict | None = None) -> dict:
    out = {"id": f"{code}-A{ann_id}-p{page}-{start}-{end}", "ann_id": str(ann_id),
           "page": page, "start": start, "end": end, "publish_date": publish_date, "title": title,
           "text": text}
    if archive:
        out.update(proof_schema=_VERSION, pdf_sha256=archive["pdf_sha256"],
                   page_sha256=archive["page_sha256"][page - 1], quote_sha256=_sha(text))
    return out


def trim_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def make_digest(code: str, ann_id: str, publish_date: str, title: str,
                max_chars: int = 3200) -> list[dict]:
    archive, _, _ = load_document(ann_id)
    if not archive:
        return []
    pages = archive["pages"]
    keywords = ("主要会计数据", "主要财务指标", "营业收入", "归属于上市公司股东的净利润",
                "毛利率", "业绩预告", "业绩快报", "变动原因", "经营情况")
    scored = []
    for n, txt in enumerate(pages, 1):
        hits = sum(k in txt for k in keywords)
        if n <= 3 or hits >= 3:
            scored.append((0 if n <= 2 else -hits, n))
    chosen = sorted(n for _, n in sorted(scored)[:4])
    out = []
    used = 0
    for pno in chosen:
        if used >= max_chars:
            break
        text = pages[pno - 1]
        start, _ = trim_span(text, 0, len(text))
        end = min(len(text), start + min(max_chars - used, 1400))
        start, end = trim_span(text, start, end)
        if start == end:
            continue
        snippet = text[start:end]
        out.append(make_ev(code, ann_id, pno, start, end, snippet, publish_date, title, archive))
        used += len(snippet)
    return out


def search_doc(code: str, ann_id: str, query: str, publish_date: str, title: str,
               limit: int = 4, window: int = 700) -> list[dict]:
    archive, _, _ = load_document(ann_id)
    if not archive:
        return []
    terms = [t for t in re.split(r"[\s,，;；/]+", query.strip()) if t]
    if not terms:
        return []
    hits = []
    for pno, txt in enumerate(archive["pages"], 1):
        score = sum(txt.count(t) for t in terms)
        if not score:
            continue
        pos = min(txt.find(t) for t in terms if t in txt)
        start = max(0, pos - 200)
        start, end = trim_span(txt, start, min(len(txt), start + window))
        if start < end:
            e = make_ev(code, ann_id, pno, start, end, txt[start:end], publish_date, title, archive)
            hits.append((score, e))
    hits.sort(key=lambda x: (-x[0], x[1]["page"]))
    return [ev for _, ev in hits[:limit]]


def read_doc_page(code: str, ann_id: str, page: int, publish_date: str, title: str,
                  max_chars: int = 2400) -> list[dict]:
    archive, _, _ = load_document(ann_id)
    if not archive or page < 1 or page > len(archive["pages"]):
        return []
    text = archive["pages"][page - 1]
    start, _ = trim_span(text, 0, len(text))
    start, end = trim_span(text, start, min(len(text), start + max_chars))
    if start == end:
        return []
    return [make_ev(code, ann_id, page, start, end, text[start:end], publish_date, title, archive)]


def verify_evidence_detail(ev: dict) -> dict:
    """Verify lexical anchoring only, separating invalid or missing data from disagreement."""
    def result(status, method, reason="", source_kind="none"):
        return {"status": status, "method": method, "reason": reason,
                "source_kind": source_kind, "semantic_support": "not_assessed"}
    if not isinstance(ev, dict) or not isinstance(ev.get("text"), str) or not _norm(ev["text"]):
        return result("invalid", "none", "Empty or malformed cited text")
    try:
        aid = _checked_id(ev.get("ann_id", ""))
        page = int(ev.get("page"))
    except (ValueError, TypeError, OverflowError):
        return result("invalid", "none", "Missing or malformed announcement ID or page")
    if page < 1 or isinstance(ev.get("page"), bool) or page != float(ev.get("page")):
        return result("invalid", "none", "Page must be a positive integer")
    archive, source_kind, issue = load_document(aid)
    if not archive:
        return result("unverified", "none", issue)
    if page > len(archive["pages"]):
        return result("mismatch", "page_lookup", "Cited page outside the source", source_kind)
    text_page = archive["pages"][page - 1]
    if ev.get("proof_schema") == _VERSION:
        method = "exact_offsets_and_hash"
        start, end = ev.get("start"), ev.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text_page):
            return result("invalid", method, "Invalid source offsets", source_kind)
        if ev.get("pdf_sha256") != archive["pdf_sha256"]:
            return result("unverified", method, "Original PDF version not available", source_kind)
        if ev.get("page_sha256") != archive["page_sha256"][page - 1]:
            return result("unverified", method, "Page extraction version not available", source_kind)
        if ev.get("quote_sha256") != _sha(ev["text"]) or text_page[start:end] != ev["text"]:
            return result("mismatch", method, "Quote differs from the bytes at its stated offsets", source_kind)
        return result("verified", method, source_kind=source_kind)
    if _norm(ev["text"]) not in _norm(text_page):
        return result("mismatch", "normalized_page_match", "Text not found on claimed source page", source_kind)
    return result("verified", "normalized_page_match", "Legacy evidence: exact raw offsets were not pinned", source_kind)


def verify_evidence(ev: dict) -> bool:
    return verify_evidence_detail(ev)["status"] == "verified"
