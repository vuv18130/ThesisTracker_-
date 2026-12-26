"""Restore public CNINFO source PDFs for a frozen event stream, or build a local evidence index.

Offline by default. Use --download explicitly to retrieve missing public PDFs in sequence.
No login or credentials; stop immediately on throttling/authorization errors.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit, urlunsplit

import config as C

MAX_PDF = 32 * 1024 * 1024
AUTH_OR_THROTTLE = {401, 403, 407, 421, 429}
ID_RE = re.compile(r"[0-9]{8,20}\Z")
VALID_HOST = "static.cninfo.com.cn"


def source_url(src: str, ann_id: str) -> str:
    """Allow only direct links to the original CNINFO PDF; require HTTPS."""
    u = urlsplit(src)
    if (u.scheme not in {"http", "https"} or u.netloc != VALID_HOST
            or u.query or u.fragment or not ID_RE.fullmatch(ann_id)
            or not re.fullmatch(rf"/finalpage/\d{{4}}-\d{{2}}-\d{{2}}/{re.escape(ann_id)}\.pdf", u.path, re.I)):
        raise ValueError(f"Not an approved direct source URL for {ann_id}")
    return urlunsplit(("https", u.netloc, u.path, "", ""))


def catalog(events_dir: Path) -> dict[str, dict]:
    docs = {}
    for p in sorted(events_dir.glob("*.json")):
        s = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(s, dict) or "baseline_docs" not in s:
            continue
        for d in s["baseline_docs"] + [d for e in s["events"] for d in e["docs"]]:
            aid = str(d["ann_id"])
            item = {"announcement_id": aid, "title": d["title"], "publish_date": d["publish_date"],
                    "company_code": s["code"], "source_url": source_url(d["url"], aid)}
            if aid in docs and docs[aid] != item:
                raise ValueError(f"Conflicting source metadata for {aid}")
            docs[aid] = item
    if not docs:
        raise ValueError(f"No announcement sources in {events_dir}")
    return docs


def references(runs_dir: Path) -> Counter:
    return Counter(str(e["ann_id"]) for p in sorted(runs_dir.glob("*/*/result.json"))
                   for e in json.loads(p.read_text(encoding="utf-8-sig"))["cited_evidence"].values())


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def download(opener, aid: str, url: str, path: Path) -> str:
    """Download bounded strictly public source; no redirects or retries."""
    from http.client import HTTPException
    from urllib.error import HTTPError, URLError
    from urllib.request import Request
    try:
        with opener.open(Request(url, headers={"User-Agent": "ThesisTracker/2.0 (document verification)"}), timeout=12) as response:
            length = int(response.headers.get("Content-Length") or 0)
            if length > MAX_PDF:
                return "source exceeds size cap"
            data = response.read(MAX_PDF + 1)
            if len(data) > MAX_PDF:
                return "source exceeds size cap"
            if not data.startswith(b"%PDF"):
                return "source did not return a PDF"
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".pdf.part")
            tmp.write_bytes(data)
            tmp.replace(path)
            return "downloaded"
    except HTTPError as exc:
        if exc.code in AUTH_OR_THROTTLE or (exc.headers and exc.headers.get("Retry-After")):
            raise PermissionError(f"HTTP {exc.code}; stopped further requests") from exc
        return f"HTTP {exc.code}"
    except (URLError, HTTPException, TimeoutError, ValueError) as exc:
        return f"{type(exc).__name__}: {exc}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--events", type=Path, default=C.EVENTS)
    ap.add_argument("--runs", type=Path, default=C.RUNS)
    ap.add_argument("--scope", choices=("cited", "all"), default="cited")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="Cap new downloads (0 = no additional cap)")
    ap.add_argument("--interval", type=float, default=1.0, help="Minimum pause after a request (>= 0.8s)")
    args = ap.parse_args()
    if args.limit < 0 or args.interval < 0.8:
        ap.error("--limit must be nonnegative, --interval must be at least 0.8s")
    docs = catalog(args.events)
    refs = references(args.runs)
    missing_sources = sorted(refs.keys() - docs.keys())
    if missing_sources:
        ap.error(f"Missing frozen source for referenced announcements: {', '.join(missing_sources)}")
    aids = sorted(docs.keys() if args.scope == "all" else refs.keys())
    if not aids:
        ap.error("No cited announcements; point --runs to saved run folders or select --scope all")
    errors = {}
    stop_reason = None
    if args.download:
        from urllib.request import HTTPRedirectHandler, build_opener
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        opener = build_opener(NoRedirect())
        attempts = failures = 0
        # Prioritize 2025Q3 anchors, other cited, then uncited sources when --scope all is chosen.
        ordered = sorted(aids, key=lambda aid: (
            not (docs[aid]["publish_date"].startswith("2025-") and "第三季度报告" in docs[aid]["title"] or
                 docs[aid]["publish_date"].startswith("2025-") and "三季度报告" in docs[aid]["title"]),
            -refs[aid], aid))
        for n, aid in enumerate(ordered, 1):
            path = C.PDF / f"{aid}.pdf"
            if path.exists() or (args.limit and attempts >= args.limit):
                continue
            attempts += 1
            try:
                result = download(opener, aid, docs[aid]["source_url"], path)
            except PermissionError as exc:
                stop_reason = str(exc)
                print(stop_reason, flush=True)
                break
            print(f"{n}/{len(aids)}  {aid}  {result}", flush=True)
            if result == "downloaded":
                failures = 0
            else:
                failures += 1
                errors[aid] = result
            if failures >= 3:
                stop_reason = "3 consecutive download failures; stopped further requests"
                print(stop_reason, flush=True)
                break
            time.sleep(args.interval)
    # Generate index from local independently acquired source PDFs only, never from excerpts in result.json.
    import pdf_store as ps
    manifest_path = C.DATA / "evidence_manifest.json"
    previous = json.loads(manifest_path.read_text("utf-8")) if manifest_path.exists() else {}
    # Keep existing index entries outside this run's scope and never silently replace a pinned PDF version.
    rows = dict(previous.get("documents", {})) if isinstance(previous, dict) else {}
    for aid in aids:
        row = {**docs[aid], "historical_cited_instances": refs[aid]}
        pdf = C.PDF / f"{aid}.pdf"
        if pdf.exists():
            try:
                prior_sha = rows.get(aid, {}).get("pdf_sha256")
                got = hashlib.sha256(pdf.read_bytes()).hexdigest()
                if prior_sha and got != prior_sha:
                    raise ValueError("source bytes differ from pinned PDF hash")
                doc = ps.build_page_archive(aid, pdf=pdf, trusted_pdf_sha256=prior_sha,
                                            trusted_page_sha256=rows.get(aid, {}).get("page_sha256"))
                row.update({"status": "archived", "pdf_sha256": doc["pdf_sha256"],
                            "page_sha256": doc["page_sha256"], "page_count": len(doc["pages"]),
                            "extractor": doc["extractor"], "pdf_size_bytes": pdf.stat().st_size})
            except Exception as exc:
                row.update({"status": "source_error", "note": str(exc)})
                if rows.get(aid, {}).get("pdf_sha256"):
                    for field in ("pdf_sha256", "page_sha256", "page_count", "extractor", "pdf_size_bytes"):
                        if field in rows[aid]:
                            row[field] = rows[aid][field]
        else:
            prior = rows.get(aid, {})
            for field in ("pdf_sha256", "page_sha256", "page_count", "extractor", "pdf_size_bytes"):
                if field in prior:
                    row[field] = prior[field]
            archive, kind, issue = ps.load_document(aid)
            if archive and kind == "pinned_page_archive":
                row["status"] = "archived"
            else:
                row.update({"status": "missing", "note": errors.get(aid, issue)})
        rows[aid] = row
    manifest = {"schema_version": 2, "description": "CNINFO source PDFs and independent per-page archives; not semantic support.",
                "documents": rows}
    write_json(manifest_path, manifest)
    print(f"Manifest: {len(rows)} sources, {sum(x['status']=='archived' for x in rows.values())} archived; {sum(refs.values())} historical cited instances.")
    if stop_reason:
        print(stop_reason)


if __name__ == "__main__":
    main()
