"""PDF text extraction, evidence indexing, keyword search, and verbatim quote verification."""
from __future__ import annotations

import json
from functools import lru_cache
from threading import Lock
from uuid import uuid4
import re
import unicodedata
from pathlib import Path

import pymupdf

import config as C

TEXT_CACHE = C.RAW / "pdf_text"
TEXT_CACHE.mkdir(parents=True, exist_ok=True)
PDF_LOCK = Lock()


def _norm(text: str) -> str:
    """Normalize text for robust cross-extraction quote verification."""
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = text.replace("\u00ad", "").replace("\u200b", "")
    return re.sub(r"\s+", "", text)


def load_pages(ann_id: str) -> list[str]:
    """Return list of page texts (0-indexed; PDF page number = index + 1), cached as JSON."""
    pdf = C.PDF / f"{ann_id}.pdf"
    if not pdf.exists():
        return []
    stat = pdf.stat()
    return _pages(pdf, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=32)
def _pages(pdf, timestamp, size):
    cache = TEXT_CACHE / (pdf.stem + '.json')
    if cache.exists():
        try:
            entry = json.loads(cache.read_text('utf8'))
            if isinstance(entry, dict) and entry.get('version') == [timestamp, size]:
                return entry['pages']
        except (OSError, ValueError, KeyError):
            pass
    with PDF_LOCK, pymupdf.open(pdf) as doc:
        pages = [page.get_text("text") or "" for page in doc]
    tmp = cache.with_suffix('.'+uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(dict(version=[timestamp, size], pages=pages), ensure_ascii=False), 'utf8')
    tmp.replace(cache)
    return pages


def make_ev(code: str, ann_id: str, page: int, start: int, end: int, text: str,
            publish_date: str, title: str) -> dict:
    return {
        "id": f"{code}-A{ann_id}-p{page}-{start}-{end}",
        "ann_id": str(ann_id),
        "page": int(page),
        "start": int(start),
        "end": int(end),
        "publish_date": publish_date,
        "title": title,
        "text": text,
    }


def make_digest(code: str, ann_id: str, publish_date: str, title: str,
                max_chars: int = 3200) -> list[dict]:
    """Return concise opening / key-data evidence snippets for one announcement.

    For short disclosures (业绩预告 / 业绩快报), this usually captures the entire document.
    For long periodic reports, it captures the key financial summary pages.
    """
    pages = load_pages(ann_id)
    if not pages:
        return []
    out = []
    # Prefer pages that contain core financial numbers / management discussion highlights.
    scored = []
    keywords = ("主要会计数据", "主要财务指标", "营业收入", "归属于上市公司股东的净利润",
                "毛利率", "业绩预告", "业绩快报", "变动原因", "经营情况")
    for idx, txt in enumerate(pages, 1):
        hits = sum(k in txt for k in keywords)
        if idx <= 3 or hits >= 3:
            scored.append((0 if idx <= 2 else -hits, idx, txt))
    scored.sort()
    chosen_pages = sorted({idx for _, idx, _ in scored[:4]})

    used = 0
    for pno in chosen_pages:
        if used >= max_chars:
            break
        raw = re.sub(r"\n{3,}", "\n\n", pages[pno - 1]).strip()
        if not raw:
            continue
        take = min(len(raw), max_chars - used, 1400)
        snippet = raw[:take]
        out.append(make_ev(code, ann_id, pno, 0, len(snippet), snippet, publish_date, title))
        used += len(snippet)
    return out


def search_doc(code: str, ann_id: str, query: str, publish_date: str, title: str,
               limit: int = 4, window: int = 700) -> list[dict]:
    """Search one announcement PDF for query terms and return evidence spans."""
    pages = load_pages(ann_id)
    if not pages:
        return []
    terms = [t for t in re.split(r"[\s,，;；/]+", query.strip()) if t]
    if not terms:
        return []
    hits = []
    for pno, txt in enumerate(pages, 1):
        score = sum(txt.count(t) for t in terms)
        if not score:
            continue
        pos = min(txt.find(t) for t in terms if t in txt)
        start = max(0, pos - 200)
        end = min(len(txt), start + window)
        snippet = txt[start:end].strip()
        hits.append((score, make_ev(code, ann_id, pno, start, end, snippet, publish_date, title)))
    hits.sort(key=lambda x: (-x[0], x[1]["page"]))
    return [ev for _, ev in hits[:limit]]


def read_doc_page(code: str, ann_id: str, page: int, publish_date: str, title: str,
                  max_chars: int = 2400) -> list[dict]:
    pages = load_pages(ann_id)
    if not pages or page < 1 or page > len(pages):
        return []
    txt = pages[page - 1].strip()
    if not txt:
        return []
    snippet = txt[:max_chars]
    return [make_ev(code, ann_id, page, 0, len(snippet), snippet, publish_date, title)]


def evidence_status(ev, verify=True):
    if not verify:
        return 'unchecked'
    if not (C.PDF / f"{ev['ann_id']}.pdf").exists():
        return 'missing'
    try:
        pages = load_pages(ev['ann_id'])
        page = int(ev['page'])
        txt = _norm(ev['text'])
        match = txt and 1 <= page <= len(pages) and txt in _norm(pages[page-1])
        return 'verified' if match else 'mismatch'
    except (OSError, RuntimeError, ValueError):
        return 'unreadable'


def verify_evidence(ev):
    return evidence_status(ev) == 'verified'
