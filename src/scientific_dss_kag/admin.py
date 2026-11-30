"""Admin operations on user-created corpora: create a domain, turn a PDF into reviewable passages, store them, delete them.

Everything here is local file work. No network and no model call happens in this module. Built-in domains are package
data and are never written; only directories under DSS_DATA_DIR are. Client-supplied names are validated and never used
to build a path except the domain name (pattern-checked) and generated IDs.
"""
import csv
import hashlib
import io
import json
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timezone
from .domain import NAME_PATTERN, REQUIRED_FILES, available_domains, builtin_domains, is_user_domain, user_domains_dir
from .kag_config import evidence_rows, write_evidence_csv
from .retrieval import Retriever

MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PAGES = 200
MAX_CHARS = 2_000_000
MAX_PASSAGES = 400
MAX_CORPUS_BYTES = 20 * 1024 * 1024
PASSAGE_TARGET = 1200
PASSAGE_MERGE_BELOW = 200
PASSAGE_MIN = 40
PREVIEW_TTL_SECONDS = 30 * 60
MAX_PREVIEWS = 8
EVIDENCE_CONCEPTS = ["Evidence"]
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_write_lock = threading.Lock()


class AdminError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code, self.status = code, status


# ---------- text and passages ----------

def extract_pdf_text(data):
    """Text of a PDF (its own text layer only: no OCR, no network). Returns (text, pages)."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    if not data.startswith(b"%PDF-"):
        raise AdminError("not_a_pdf", "The upload is not a PDF file.")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise AdminError("pdf_encrypted", "Encrypted PDFs are not accepted; remove the password first.")
        pages = len(reader.pages)
        if pages > MAX_PAGES:
            raise AdminError("pdf_too_long", f"The PDF has {pages} pages; the limit is {MAX_PAGES}.")
        parts, total = [], 0
        for page in reader.pages:
            piece = page.extract_text() or ""
            total += len(piece)
            if total > MAX_CHARS:
                raise AdminError("pdf_too_much_text", "The PDF holds more text than the limit allows.")
            parts.append(piece)
    except AdminError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError):
        raise AdminError("pdf_unreadable", "The PDF could not be read.") from None
    return "\n\n".join(parts), pages


RAGGED_RATIO = 0.9          # a last line of a paragraph is usually shorter than the block's typical line; the next-line capital guards false breaks
PARAGRAPH_END = re.compile(r"[.?!][\"')\]]?$")
PARAGRAPH_START = re.compile(r"^(?:[A-Z\u00c0-\u00de]|\d+[.)]\s|[\u2022\-\*]\s)")


def _split_single_newlines(block):
    """Paragraph breaks inside a block that has only single line breaks (the usual PDF text layer: pypdf emits one newline per
    line and none between paragraphs). A break is a line that ends a sentence, is noticeably shorter than the block's typical
    line, and is followed by a line that starts like a new paragraph (capital letter, numbered item or bullet)."""
    lines = [l.strip() for l in block.split("\n") if l.strip()]
    if len(lines) < 3:
        return [" ".join(lines)] if lines else []
    lengths = sorted(len(l) for l in lines)
    median = lengths[len(lengths) // 2]
    paragraphs, current = [], []
    for i, line in enumerate(lines):
        current.append(line)
        last = i == len(lines) - 1
        if not last and PARAGRAPH_END.search(line) and len(line) < RAGGED_RATIO * median and PARAGRAPH_START.match(lines[i + 1]):
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    return paragraphs


def _paragraphs(text):
    text = CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = re.sub(r"\u00ad\s*", "", text)  # soft hyphens (publishers' line-break hints) leave "cap\u00ad tured" behind
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # join words hyphenated across lines
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        for paragraph in _split_single_newlines(block):
            flat = " ".join(paragraph.split())
            if flat:
                paragraphs.append(flat)
    return paragraphs


def _wrap(paragraph, target):
    if len(paragraph) <= target:
        return [paragraph]
    pieces, current = [], ""
    for sentence in SENTENCE_END.split(paragraph):
        while len(sentence) > target:  # one sentence longer than the target: cut at a space near it
            cut = sentence.rfind(" ", 0, target) or target
            cut = cut if cut > 0 else target
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and len(current) + 1 + len(sentence) > target:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return [p for p in pieces if p]


def split_passages(text, target=PASSAGE_TARGET, merge_below=PASSAGE_MERGE_BELOW, minimum=PASSAGE_MIN):
    """Paragraphs, long ones wrapped at sentence ends, short neighbours merged, fragments dropped."""
    pieces = [piece for paragraph in _paragraphs(text) for piece in _wrap(paragraph, target)]
    merged, buffer = [], ""
    for piece in pieces:
        if buffer and len(buffer) < merge_below and len(buffer) + 1 + len(piece) <= target:
            buffer = f"{buffer} {piece}"
        else:
            if buffer:
                merged.append(buffer)
            buffer = piece
    if buffer:
        merged.append(buffer)
    return [p for p in merged if len(p) >= minimum]


def build_records(passages, title, license_text, origin_text, filename=None, now=None):
    """(source, evidence list). The source text is the kept passages joined by a blank line, so every passage is an exact
    slice of it; its hash is over that text. Evidence is marked reviewed: confirming the preview is the review act."""
    text = "\n\n".join(passages)
    digest = hashlib.sha256(text.encode()).hexdigest()
    source_id = f"up-{digest[:12]}"
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    source = {"id": source_id, "title": title, "text": text, "uri": f"urn:scientific-dss:upload:{source_id}",
              "origin": origin_text, "license": license_text, "ingest": {"method": "admin_pdf_upload", "at": stamp,
                                                                          "filename": filename, "text_extracted_locally": True}}
    evidence, position = [], 0
    for number, passage in enumerate(passages, 1):
        evidence.append({"id": f"ev-{source_id}-{number:03d}", "source_id": source_id, "source_hash": digest, "passage": passage,
                         "start": position, "end": position + len(passage), "concepts": list(EVIDENCE_CONCEPTS),
                         "review_status": "reviewed", "origin": "admin_pdf_upload"})
        position += len(passage) + 2
    return source, evidence


def clean_filename(value):
    """For display only; never used in a path."""
    return re.sub(r"[^A-Za-z0-9._ -]", "_", (value or "upload.pdf"))[:120]


# ---------- previews ----------

class PreviewStore:
    """Extracted passages held in memory between the preview and the confirm. Nothing is written until confirm."""

    def __init__(self, ttl=PREVIEW_TTL_SECONDS, limit=MAX_PREVIEWS, clock=time.monotonic):
        self.ttl, self.limit, self.clock, self._items = ttl, limit, clock, {}

    def _expire(self):
        now = self.clock()
        for key in [k for k, v in self._items.items() if v["expires"] <= now]:
            del self._items[key]

    def put(self, domain, filename, passages, pages):
        self._expire()
        while len(self._items) >= self.limit:
            del self._items[min(self._items, key=lambda k: self._items[k]["expires"])]
        key = secrets.token_urlsafe(16)
        self._items[key] = {"domain": domain, "filename": filename, "passages": passages, "pages": pages, "expires": self.clock() + self.ttl}
        return key

    def take(self, key, domain):
        self._expire()
        item = self._items.get(key)
        if item is None or item["domain"] != domain:
            raise AdminError("preview_not_found", "That preview has expired or does not belong to this corpus; upload the PDF again.", 404)
        return item

    def discard(self, key):
        self._items.pop(key, None)


def preview_pdf(store, domain, data, filename):
    require_user_domain(domain)
    text, pages = extract_pdf_text(data)
    passages = split_passages(text)
    if len(text.strip()) < 200 or not passages:
        raise AdminError("pdf_no_text", "The PDF has little or no text layer (a scan?). OCR is not part of this tool.")
    if len(passages) > MAX_PASSAGES:
        raise AdminError("pdf_too_many_passages", f"The PDF yields {len(passages)} passages; the limit is {MAX_PASSAGES}.")
    name = clean_filename(filename)
    key = store.put(domain, name, passages, pages)
    return {"preview_id": key, "filename": name, "pages": pages, "characters": sum(map(len, passages)), "expires_in_seconds": store.ttl,
            "passages": [{"index": i, "text": p} for i, p in enumerate(passages)],
            "warnings": ["Check the text against the PDF: columns, tables, figures and equations often extract badly. Drop passages that are wrong; "
                         "confirming marks the rest as reviewed and they will be used in retrieval, KAG and pgvector."]}


# ---------- domains on disk ----------

def require_user_domain(name):
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name) or name not in available_domains():
        raise AdminError("domain_not_found", "No such corpus.", 404)
    if not is_user_domain(name):
        raise AdminError("domain_read_only", "Built-in corpora are read-only.", 403)


def _write_json(directory, filename, value):
    descriptor, tmp = tempfile.mkstemp(dir=directory, prefix=f".{filename}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=1, ensure_ascii=False)
        os.replace(tmp, directory / filename)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def create_domain(name, title):
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise AdminError("bad_name", "Use 1 to 60 characters: lowercase letters, digits and hyphens, starting with a letter or digit.")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
        raise AdminError("bad_title", "A title of 1 to 200 characters is required.")
    if name in available_domains() or name in builtin_domains():
        raise AdminError("domain_exists", "A corpus with that name already exists.", 409)
    directory = user_domains_dir() / name
    with _write_lock:
        directory.mkdir(parents=True, exist_ok=False)
        files = {"domain.json": {"name": name, "title": title.strip(), "benchmark": None, "user_created": True},
                 "corpus.json": {"version": "1", "synthetic": False, "sources": [], "evidence": []},
                 "catalog.json": {"models": [], "variables": []},
                 "pathway.json": {"objective": "", "information_needs": [], "alternatives": [], "uncertainties": [], "evidence_ids": []},
                 "crosswalk.json": {"catalog_source": "none", "checked_on": "", "catalog_counts": {}, "entries": [], "gaps": [],
                                    "status_note": "No catalog alignment has been attempted for this corpus; nothing counts as aligned."}}
        assert set(files) == set(REQUIRED_FILES)
        for filename, value in files.items():
            _write_json(directory, filename, value)
    return {"name": name, "title": title.strip()}


def _corpus_path(name):
    return user_domains_dir() / name / "corpus.json"


def _read_corpus(name):
    return json.loads(_corpus_path(name).read_text(encoding="utf-8"))


def _store_corpus(name, corpus):
    """Validate the whole corpus the way the retriever does, then replace the file atomically."""
    if len(json.dumps(corpus)) > MAX_CORPUS_BYTES:
        raise AdminError("corpus_too_large", "The corpus would exceed its size limit.", 413)
    try:
        Retriever(corpus=corpus, domain=name)
    except ValueError as exc:
        raise AdminError("corpus_invalid", f"The corpus failed validation: {exc}") from None
    _write_json(_corpus_path(name).parent, "corpus.json", corpus)


def confirm_preview(store, domain, preview_id, title, license_text, origin_text, drop=()):
    require_user_domain(domain)
    for label, value, limit in (("title", title, 300), ("license", license_text, 100), ("origin", origin_text, 300)):
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise AdminError("bad_metadata", f"A {label} of 1 to {limit} characters is required.")
    item = store.take(preview_id, domain)
    if not isinstance(drop, (list, tuple)) or any(not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(item["passages"]) for i in drop):
        raise AdminError("bad_drop", "drop must list passage indexes from the preview.")
    kept = [p for i, p in enumerate(item["passages"]) if i not in set(drop)]
    if not kept:
        raise AdminError("nothing_to_store", "Every passage was dropped; nothing to store.")
    source, evidence = build_records(kept, title.strip(), license_text.strip(), origin_text.strip(), item["filename"])
    with _write_lock:
        corpus = _read_corpus(domain)
        if any(s["id"] == source["id"] for s in corpus["sources"]):
            raise AdminError("source_exists", "This exact text is already in the corpus.", 409)
        corpus["sources"].append(source)
        corpus["evidence"].extend(evidence)
        _store_corpus(domain, corpus)
    store.discard(preview_id)
    return {"source_id": source["id"], "passages": len(evidence), "domain": domain, "indexes_stale": True}


def delete_source(domain, source_id):
    require_user_domain(domain)
    with _write_lock:
        corpus = _read_corpus(domain)
        if not any(s["id"] == source_id for s in corpus["sources"]):
            raise AdminError("source_not_found", "No such source in this corpus.", 404)
        corpus["sources"] = [s for s in corpus["sources"] if s["id"] != source_id]
        removed = len(corpus["evidence"])
        corpus["evidence"] = [e for e in corpus["evidence"] if e["source_id"] != source_id]
        _store_corpus(domain, corpus)
    return {"deleted_source": source_id, "passages_removed": removed - len(corpus["evidence"]), "indexes_stale": True}


def export_kag_csv(domain):
    """Write the reviewed evidence as the CSV scripts/kag_ingest.py reads. KAG ingestion itself is run by a person (docs/setup.md)."""
    retriever = Retriever(domain=domain)
    directory = user_domains_dir().parent / "kag"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{domain}-evidence.csv"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        write_evidence_csv(evidence_rows(retriever.corpus), handle)
    return {"csv_path": str(path), "rows": sum(1 for e in retriever.evidence if e.review_status == "reviewed")}


def domain_summary(name, active):
    retriever = Retriever(domain=name)
    reviewed = sum(e.review_status == "reviewed" for e in retriever.evidence)
    from .domain import load
    return {"name": name, "title": load(name, "domain.json").get("title", name), "user_created": is_user_domain(name), "active": name == active,
            "sources": len(retriever.sources), "reviewed": reviewed, "candidate": len(retriever.evidence) - reviewed,
            "corpus_hash": retriever.corpus_hash, "synthetic": bool(retriever.corpus.get("synthetic", True))}
