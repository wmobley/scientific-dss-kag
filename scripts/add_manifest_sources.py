"""Add downloaded cited works to a layer manifest, deterministically.

Reads a resolution file (one record per cited work: key, doi, title, authors, year, type) and a directory of PDFs named
<key>.pdf (the key with '*' written as '_'). Each PDF that is a real PDF and not yet in the manifest is copied to
data/pdfs/refs/<manifest key>.pdf and appended to the manifest with its sha256, `cited_as` = the review's citation key, kind
and topic from the arguments. Metadata only: no text is read or stored. Idempotent.

Usage: scripts/add_manifest_sources.py --resolution data/pdfs/yanez-resolution.json --pdf-dir data/pdfs/refs-oa
       --manifest knowledge/dss/manifest.json --kind primary --topic presentation [--write]"""
import argparse, hashlib, json, re, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFS = ROOT / "data/pdfs/refs"


def manifest_key(cited_key):
    return "ref-" + re.sub(r"[^a-z0-9]", "", cited_key.lower())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--resolution", required=True); parser.add_argument("--pdf-dir", required=True)
    parser.add_argument("--manifest", required=True); parser.add_argument("--kind", default="primary", choices=["primary", "review", "report"])
    parser.add_argument("--topic", default="presentation", choices=["presentation", "methodology", "process"])
    parser.add_argument("--license", default="publisher copy obtained through institutional access; local use only")
    parser.add_argument("--refs-dir", default=str(REFS), help="where the corpus keeps its PDFs (default data/pdfs/refs)")
    parser.add_argument("--write", action="store_true", help="copy PDFs and write the manifest (default: dry run)")
    args = parser.parse_args(argv)
    records = {r["key"]: r for r in json.loads(Path(args.resolution).read_text())}
    manifest_path = Path(args.manifest); manifest = json.loads(manifest_path.read_text())
    sources = manifest["sources"] if isinstance(manifest, dict) else manifest
    have = {s["key"] for s in sources}
    added, skipped = [], []
    for pdf in sorted(Path(args.pdf_dir).glob("*.pdf")):
        cited = pdf.stem.replace("_", "*")
        rec = records.get(cited)
        if rec is None:
            skipped.append((pdf.name, "no resolution record")); continue
        key = manifest_key(cited)
        if key in have:
            skipped.append((pdf.name, "already in manifest")); continue
        data = pdf.read_bytes()
        if data[:5] != b"%PDF-":
            skipped.append((pdf.name, "not a PDF")); continue
        refs_dir = Path(args.refs_dir) if Path(args.refs_dir).is_absolute() else ROOT / args.refs_dir
        dest = refs_dir / f"{key}.pdf"
        entry = {"key": key, "title": (rec.get("title") or "")[:300], "kind": args.kind, "topic": args.topic, "doi": rec.get("doi"),
                 "uri": f"https://doi.org/{rec['doi']}" if rec.get("doi") else None, "license": args.license, "redistributable": False,
                 "pdf": str(dest.relative_to(ROOT)), "sha256": hashlib.sha256(data).hexdigest(), "cited_as": cited, "year": rec.get("year"),
                 "authors": rec.get("authors") or []}
        if rec.get("type"):
            entry["venue"] = rec["type"]
        if args.write:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.resolve() != pdf.resolve() and not dest.exists():
                shutil.copyfile(pdf.resolve(), dest)
            sources.append(entry); have.add(key)
        added.append(key)
    if args.write:
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(f"added {len(added)} sources{' (dry run)' if not args.write else ''}; skipped {len(skipped)}: " + ", ".join(sorted({r for _, r in skipped})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
