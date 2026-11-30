#!/usr/bin/env python
"""Build a part of the shared `dss` knowledge layer from local PDFs named in a manifest.

Offline: text comes from each PDF's own text layer (pypdf, no OCR, no network) through the same helpers the admin page uses.
Passage IDs are `ev-dk-<source key>-NNN`, numbered by position in the raw split, so they depend only on the PDF text and the
split rules; the manifest pins each PDF's sha256 and the build refuses a mismatch, which keeps committed tags and links valid.
Passages start as `candidate`; `--tags` promotes the ones the benchmark needs (with their concept tags) and `--links` copies
the authored links for the built sources, adding each linked entity's class to the passage's concepts so the loader's
tag-and-link rule holds. Writing inside the repository is refused unless every built source is marked redistributable.

Usage:
  python scripts/build_knowledge_layer.py --manifest knowledge/dss/manifest.json --out "$DSS_DATA_DIR/knowledge/dss" \
      --tags knowledge/dss/tags.json --links knowledge/dss/authored-links.json --reviewer wmobley [--sources yanez2025,...] [--record-hash]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from scientific_dss_kag.admin import AdminError, MAX_CHARS, MAX_PAGES, MAX_PASSAGES, extract_pdf_text, split_passages  # noqa: E402
from scientific_dss_kag.entities import EntityGraph  # noqa: E402
from scientific_dss_kag.models import Evidence  # noqa: E402
from scientific_dss_kag.retrieval import CONCEPTS, validate_evidence  # noqa: E402

KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
YEAR = re.compile(r"\b(?:1[89]|20)\d{2}\b")
MIN_CHARS = 120
MIN_ALPHA_RATIO = 0.6


class BuildError(Exception):
    pass


def is_junk(passage, mode="legacy"):
    """Reference-list entries, running headers and footers, tables of numbers and fragments. A tag `keep: true` overrides.
    `mode="conservative"` (2026-11-18) calls a passage citation-dense only when its years look like reference entries
    ("Smith, J., 2011. Title"), so prose paragraphs with many author-year citations are kept."""
    if len(passage) < MIN_CHARS:
        return "short"
    letters = sum(c.isalpha() for c in passage)
    if letters / max(1, sum(not c.isspace() for c in passage)) < MIN_ALPHA_RATIO:
        return "non-prose"
    if len(YEAR.findall(passage)) >= 4 and len(passage) < 1500 and (mode == "legacy" or len(re.findall(r"\b(?:19|20)\d{2}[a-z]?\.\s", passage)) >= 2):
        return "citation-dense"
    if passage.lower().count("doi") >= 2:
        return "citation-dense"
    if BOILERPLATE.search(passage) and len(passage) < 600:
        return "boilerplate"
    return None


BOILERPLATE = re.compile(r"(?i)(downloaded from https?://|terms and conditions|wiley online library|all rights reserved|creative commons license|"
                         r"authorized licensed use limited to|^\s*©|this article is licensed under|permission to make digital or hard copies)")
PAGE_MARK = re.compile(r"^\s*\d{1,3}\s*of\s*\d{1,3}\b|\b\d{1,3}\s*of\s*\d{1,3}\s*$")


def pdftotext_available():
    return shutil.which("pdftotext") is not None


def extract_with_pdftotext(path):
    """poppler's pdftotext (already on the machine when available): proper word spacing and blank lines between paragraphs,
    two-column reading order. Pages are separated by form feeds. Returns (text, pages)."""
    result = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=120, check=False)
    if result.returncode != 0:
        raise AdminError("pdf_unreadable", "pdftotext could not read the PDF.")
    text = result.stdout.decode("utf-8", errors="replace")
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    if len(pages) > MAX_PAGES:
        raise AdminError("pdf_too_long", "Too many pages.")
    if sum(len(p) for p in pages) > MAX_CHARS:
        raise AdminError("pdf_too_much_text", "Too much text.")
    return "\n\n".join(pages), len(pages)


def pdftotext_version():
    try:
        out = subprocess.run(["pdftotext", "-v"], capture_output=True, timeout=10, check=False)
        return (out.stderr or out.stdout).decode("utf-8", errors="replace").splitlines()[0][:60]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "unknown"


def strip_running_lines(text, pages, mode="legacy"):
    """Remove running headers, footers and publisher boilerplate: lines that recur (digits ignored) on three or more pages,
    page marks such as '4 of 32', and known boilerplate phrases. Applied before splitting so they cannot glue onto a paragraph.
    `mode="conservative"` (2026-11-18) only treats a recurring line as a running line when it has at least 12 letters, so
    short wrapped fragments of author-year citations such as "2010)." survive; the default `legacy` keeps earlier builds byte-identical."""
    def norm(line):
        return re.sub(r"\d+", "#", " ".join(line.split())).lower()
    page_texts = text.split("\n\n") if pages <= 1 else re.split(r"\n\n(?=\S)", text)  # best effort; recurrence counting only needs rough pages
    seen = Counter()
    for page in page_texts:
        for line in {norm(l) for l in page.splitlines() if l.strip()}:
            seen[line] += 1
    threshold = 3 if pages >= 3 else 10 ** 9
    kept = []
    for line in text.splitlines():
        flat = line.strip()
        if not flat:
            kept.append("")
            continue
        if seen[norm(flat)] >= threshold and len(flat) < 160 and (mode == "legacy" or len(re.findall(r"[A-Za-z]", flat)) >= 12):
            continue
        if PAGE_MARK.search(flat) and len(flat) < 160:
            continue
        if BOILERPLATE.search(flat):
            continue
        kept.append(line)
    return "\n".join(kept)


def extract_text(data, path=None, extractor="auto"):
    """The PDF's text layer. `pdftotext` when present (or asked for) and pypdf otherwise. Publisher PDFs are often flagged encrypted with an empty user password (owner restrictions
    only); those are opened with the empty password, which the admin upload path refuses by design."""
    if extractor == "pdftotext" or (extractor == "auto" and pdftotext_available() and path is not None):
        return extract_with_pdftotext(path)
    try:
        return extract_pdf_text(data)
    except AdminError as exc:
        if exc.code != "pdf_encrypted":
            raise
    import io
    from pypdf import PdfReader
    from pypdf.errors import DependencyError, PyPdfError
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.decrypt("") == 0:
            raise AdminError("pdf_encrypted", "The PDF needs a password.")
        if len(reader.pages) > MAX_PAGES:
            raise AdminError("pdf_too_long", "Too many pages.")
        parts, total = [], 0
        for page in reader.pages:
            piece = page.extract_text() or ""
            total += len(piece)
            if total > MAX_CHARS:
                raise AdminError("pdf_too_much_text", "Too much text.")
            parts.append(piece)
        return "\n\n".join(parts), len(reader.pages)
    except DependencyError:  # AES-locked PDFs need the optional `cryptography` package, which this project does not install
        raise AdminError("pdf_encrypted", "AES-encrypted PDF; the optional cryptography package would be needed to read it.") from None
    except PyPdfError:
        raise AdminError("pdf_unreadable", "The PDF could not be read.") from None
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError):
        raise AdminError("pdf_unreadable", "The PDF could not be read.") from None


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildError(f"cannot read {path}: {exc.__class__.__name__}") from None


def select_sources(manifest, wanted):
    sources = manifest.get("sources") or []
    keys = [s.get("key") for s in sources]
    if len(set(keys)) != len(keys) or not all(isinstance(k, str) and KEY.fullmatch(k) for k in keys):
        raise BuildError("manifest source keys must be unique lowercase slugs")
    if wanted:
        missing = [w for w in wanted if w not in keys]
        if missing:
            raise BuildError(f"unknown sources {missing}")
        return [s for s in sources if s["key"] in wanted]
    return [s for s in sources if s.get("pdf") and (ROOT / s["pdf"]).is_file() or (s.get("pdf") and Path(s["pdf"]).is_file())]


def pdf_path(source):
    raw = source.get("pdf")
    if not raw:
        raise BuildError(f"source {source['key']}: no pdf path in the manifest")
    path = Path(raw)
    return path if path.is_absolute() else (ROOT / path if (ROOT / path).is_file() else path)


def build_source(source, tags, reviewer, record_hash, manifest, extractor="auto", promote=False, cleaning="legacy"):
    key = source["key"]
    path = pdf_path(source)
    if not path.is_file():
        raise BuildError(f"source {key}: {path} is not a file (download it first)")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if not source.get("sha256"):
        if not record_hash:
            raise BuildError(f"source {key}: the manifest has no sha256; verify the PDF and re-run with --record-hash")
        source["sha256"] = digest
    elif source["sha256"] != digest:
        raise BuildError(f"source {key}: PDF sha256 does not match the manifest (a different file would renumber every passage)")
    try:
        text, pages = extract_text(data, path, extractor)
    except AdminError as exc:
        raise BuildError(f"source {key}: {exc.code}") from None
    used = "pdftotext" if (extractor == "pdftotext" or (extractor == "auto" and pdftotext_available())) else "pypdf"
    text = strip_running_lines(text, pages, cleaning)
    raw_passages = split_passages(text)
    if len(raw_passages) > MAX_PASSAGES:
        raise BuildError(f"source {key}: {len(raw_passages)} passages exceed the limit of {MAX_PASSAGES}")
    source_id = f"dk-{key}"
    kept, dropped, seen = [], {}, set()
    for number, passage in enumerate(raw_passages, 1):
        evidence_id = f"ev-dk-{key}-{number:03d}"
        tag = tags.get(evidence_id, {})
        normalized = " ".join(passage.lower().split())
        reason = is_junk(passage, cleaning)
        if normalized in seen:
            reason = reason or "duplicate"
        seen.add(normalized)
        if tag.get("keep") is False or (reason and tag.get("keep") is not True):
            dropped[evidence_id] = "tagged keep=false" if tag.get("keep") is False else reason
            continue
        kept.append((evidence_id, passage, tag))
    joined = "\n\n".join(p for _, p, _ in kept)
    source_hash = hashlib.sha256(joined.encode()).hexdigest()
    reviewed = 0
    evidence, position = [], 0
    for evidence_id, passage, tag in kept:
        concepts, status = ["Evidence"], "candidate"
        if promote:
            # Whole-source promotion: the passage becomes searchable as plain Evidence. No concept tag, so no class filter
            # or link can select it; only text similarity reaches it. Used to make the pool realistic, not to author.
            if not reviewer:
                raise BuildError("--reviewer is required when --promote-sources promotes passages")
            status = "reviewed"
            reviewed += 1
        if tag.get("concepts"):
            if not reviewer:
                raise BuildError("--reviewer is required when tags promote passages")
            concepts = sorted(set(tag["concepts"]) | {"Evidence"})
            bad = sorted(set(concepts) - CONCEPTS)
            if bad:
                raise BuildError(f"{evidence_id}: unknown concepts {bad}")
            if status != "reviewed":
                reviewed += 1
            status = "reviewed"
        evidence.append({"id": evidence_id, "source_id": source_id, "source_hash": source_hash, "passage": passage, "start": position,
                         "end": position + len(passage), "concepts": concepts, "review_status": status, "origin": "pdf_extract"})
        position += len(passage) + 2
    record = {"id": source_id, "title": source.get("title") or key, "text": joined, "uri": source.get("uri") or (f"https://doi.org/{source['doi']}" if source.get("doi") else f"urn:scientific-dss:dss:{key}"),
              "origin": f"{source.get('kind', 'publication')}; text extracted locally from a PDF", "license": source.get("license") or "unknown",
              "redistributable": bool(source.get("redistributable")), "kind": source.get("kind"), "doi": source.get("doi"), "topic": source.get("topic"),
              "authors": list(source.get("authors") or []), "venue": source.get("venue"), "year": source.get("year"), "cited_as": source.get("cited_as"),
              "ingest": {"method": "build_knowledge_layer", "extractor": used, "extractor_version": pdftotext_version() if used == "pdftotext" else "pypdf",
                         "pdf_sha256": digest, "pages": pages, "filename": path.name, "raw_passages": len(raw_passages), "dropped": dropped, **({"review": {"by": reviewer, "date": manifest.get("review_date") or "unknown"}} if reviewed else {})}}
    return record, evidence, {"key": key, "pages": pages, "raw_passages": len(raw_passages), "kept": len(kept), "dropped": len(dropped), "reviewed": reviewed}


def apply_links(links_doc, evidence, entities):
    """Links for the built passages; each linked entity's class is added to its passage's concept tags."""
    by_id = {e["id"]: e for e in evidence}
    classes = {e["id"]: e["class"] for e in entities}
    chosen = []
    for link in links_doc.get("links", []):
        target = by_id.get(link.get("evidence_id"))
        if target is None:
            continue  # a link for a source that is not being built now
        klass = classes.get(link.get("entity"))
        if klass is None:
            raise BuildError(f"link {link.get('evidence_id')} -> {link.get('entity')}: unknown entity (not in entities.json)")
        if klass not in target["concepts"]:
            target["concepts"] = sorted(set(target["concepts"]) | {klass})
        chosen.append(link)
    return chosen


def validate(evidence, sources, entities_doc, links):
    models = [Evidence.model_validate(e) for e in evidence]
    source_map = {s["id"]: s for s in sources}
    for model in models:
        validate_evidence(model, source_map)
    EntityGraph.from_records(entities_doc.get("entities", []), entities_doc.get("edges", []), links, models, layer="dss")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out", required=True, help="layer part directory to write (layer.json, corpus.json, links.json)")
    parser.add_argument("--sources", help="comma-separated manifest keys (default: every source whose PDF exists)")
    parser.add_argument("--tags", help="tags.json: {evidence_id: {concepts: [...], keep: bool}}")
    parser.add_argument("--links", help="authored links for the layer's passages ({links: [...]})")
    parser.add_argument("--entities", help="entities.json the links refer to (default: beside the manifest)")
    parser.add_argument("--reviewer", help="handle recorded for promoted passages (never a personal name)")
    parser.add_argument("--promote-sources", help="comma-separated manifest keys (or 'all') whose kept passages are promoted to reviewed Evidence without concept tags")
    parser.add_argument("--record-hash", action="store_true", help="write a missing PDF sha256 into the manifest")
    parser.add_argument("--extractor", choices=["auto", "pdftotext", "pypdf"], default="auto", help="text extractor (auto: pdftotext when installed, else pypdf)")
    parser.add_argument("--cleaning", choices=["legacy", "conservative"], default="legacy",
                        help="text cleaning; conservative keeps wrapped author-year citation fragments and citation-dense prose (use for author-year literature; legacy keeps earlier builds byte-identical)")
    parser.add_argument("--repo-root", default=str(ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        manifest_path = Path(args.manifest)
        manifest = load_json(manifest_path)
        wanted = [w.strip() for w in args.sources.split(",")] if args.sources else None
        sources = select_sources(manifest, wanted)
        if not sources:
            raise BuildError("no source to build: no PDF from the manifest is present")
        out = Path(args.out).resolve()
        repo = Path(args.repo_root).resolve()
        data_dir = Path(os.environ.get("DSS_DATA_DIR", "") or repo / "data").resolve()
        inside_repo = (out == repo or repo in out.parents) and not (out == data_dir or data_dir in out.parents)  # data/ is git-ignored local storage
        if inside_repo and not all(s.get("redistributable") is True for s in sources):
            raise BuildError("refusing to write inside the repository (outside the data directory): only sources marked redistributable: true may be committed")
        if args.extractor == "pdftotext" and not pdftotext_available():
            raise BuildError("pdftotext is not installed (poppler); use --extractor pypdf")
        tags = load_json(args.tags) if args.tags else {}
        entities_doc = load_json(args.entities or manifest_path.parent / "entities.json")
        records, evidence, report, skipped = [], [], [], []
        for source in sources:
            try:
                promote = bool(args.promote_sources) and (args.promote_sources.strip() == "all" or source["key"] in {w.strip() for w in args.promote_sources.split(",")})
                record, items, summary = build_source(source, tags, args.reviewer, args.record_hash, manifest, args.extractor, promote=promote, cleaning=args.cleaning)
            except BuildError as exc:
                skipped.append({"key": source["key"], "reason": str(exc)})  # one bad PDF must not stop the others
                continue
            records.append(record)
            evidence.extend(items)
            report.append(summary)
        if not records:
            raise BuildError("no source could be built: " + "; ".join(s["reason"] for s in skipped))
        links = apply_links(load_json(args.links), evidence, entities_doc.get("entities", [])) if args.links else []
        validate(evidence, records, entities_doc, links)
        out.mkdir(parents=True, exist_ok=True)
        if not (out / "layer.json").is_file():
            (out / "layer.json").write_text(json.dumps({"name": manifest.get("layer", "dss"), "title": manifest.get("title", "dss layer (local part)")}, indent=2) + "\n")
        corpus = {"version": "0.2.0", "synthetic": False, "note": "Built by scripts/build_knowledge_layer.py from local PDFs; see manifest.json. Candidate passages are not retrieved.",
                  "sources": records, "evidence": evidence}
        (out / "corpus.json").write_text(json.dumps(corpus, indent=1, ensure_ascii=False) + "\n")
        (out / "links.json").write_text(json.dumps({"note": "Authored links for the passages in this part; only reviewed links affect retrieval.", "links": links}, indent=1) + "\n")
        if args.record_hash:
            manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps({"out": str(out), "sources": report, "skipped": skipped, "links": len(links),
                          "reviewed_passages": sum(e["review_status"] == "reviewed" for e in evidence),
                          "candidate_passages": sum(e["review_status"] == "candidate" for e in evidence)}, indent=2))
    except BuildError as exc:
        parser.exit(1, f"build_knowledge_layer: {exc}\n")
    except ValueError as exc:
        parser.exit(1, f"build_knowledge_layer: the built layer does not validate: {exc}\n")


if __name__ == "__main__":
    main()
