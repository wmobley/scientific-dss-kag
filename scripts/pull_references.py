#!/usr/bin/env python
"""Pull the publications a review cites.

Backbone: the review's resolved reference list in OpenAlex (`referenced_works`), fetched in batches with metadata and
open-access locations. The review PDF's own reference section is parsed only to attach the review's citation keys
(for example [CCH*14a]) to those works by DOI, or by a squashed-text title match when an entry carries no DOI (pypdf runs
words together on two-column pages, so titles are compared with all spaces removed). No fuzzy search service is used.

Network: GET only, to api.openalex.org and to the https open-access PDF URLs it reports. The client identifies itself
generically. Downloads land in a dedicated directory under data/ (git-ignored, untrusted input) and are kept only when they
are PDFs under the size cap. Works without an open copy are listed with their DOIs for the user to fetch through their own access.

Usage:
  python scripts/pull_references.py --pdf "data/pdfs/<review>.pdf" --doi 10.1111/cgf.15271 --out data/pdfs/refs
      [--no-download] [--layer-manifest knowledge/dss/manifest.json --review-key yanez2025]
"""
import argparse
import hashlib
import json
import re
import time
from pathlib import Path
import httpx

UA = "scientific-dss-kag-reference-puller/0.2 (research testbed; GET only)"
OPENALEX = "https://api.openalex.org"
MAX_PDF_BYTES = 30 * 1024 * 1024
KEY = re.compile(r"\[([A-Z][A-Za-z]{1,5}\*?\d{2}[a-z]?)\]")
DOI = re.compile(r"10\.\d{4,9}/[^\s\]\)]+")
SELECT = "id,doi,display_name,publication_year,type,authorships,primary_location,open_access,best_oa_location,locations"
TIMEOUT = 30


def letters(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def reference_entries(pdf_path):
    """{citation key: entry text} parsed from the review's reference section. Entries can be degraded on two-column pages."""
    from pypdf import PdfReader
    reader = PdfReader(str(pdf_path))
    texts = [page.extract_text() or "" for page in reader.pages]
    start_page = next((i for i, t in enumerate(texts) if re.search(r"\n\s*References\s*\n", "\n" + t)), None)
    if start_page is None:
        raise SystemExit("no References heading found")
    refs = "\n".join(texts[start_page:])
    refs = refs[refs.find("References"):]
    parts = KEY.split(refs)
    entries = {}
    for i in range(1, len(parts) - 1, 2):
        entries.setdefault(parts[i], re.sub(r"-\s+(?=[a-z])", "", " ".join(parts[i + 1].split())))
    return entries


def slug(key):
    return "ref-" + re.sub(r"[^a-z0-9]", "", key.lower())


def clean_doi(value):
    return (value or "").rstrip(".,;").replace("https://doi.org/", "").strip().lower() or None


class OpenAlex:
    def __init__(self, sleep=0.15):
        self.client = httpx.Client(timeout=TIMEOUT, follow_redirects=True, trust_env=False, headers={"User-Agent": UA, "Accept": "application/json"})
        self.sleep = sleep

    def get(self, url, params=None):
        time.sleep(self.sleep)
        response = self.client.get(url, params=params)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def work_by_doi(self, doi):
        return self.get(f"{OPENALEX}/works/https://doi.org/{doi}", params={"select": SELECT + ",referenced_works"})

    def works_by_ids(self, ids):
        out = []
        for start in range(0, len(ids), 50):
            chunk = "|".join(i.rsplit("/", 1)[-1] for i in ids[start:start + 50])
            page = self.get(f"{OPENALEX}/works", params={"filter": f"ids.openalex:{chunk}", "per-page": 50, "select": SELECT})
            out.extend((page or {}).get("results", []))
        return out

    def close(self):
        self.client.close()


def oa_pdf_urls(work):
    urls = []
    for location in [work.get("best_oa_location")] + (work.get("locations") or []):
        url = (location or {}).get("pdf_url")
        if url and url.startswith("https://") and url not in urls:
            urls.append(url)
    return urls


def summarize(work):
    source = (work.get("primary_location") or {}).get("source") or {}
    authors = [a.get("author", {}).get("display_name") for a in (work.get("authorships") or [])[:6]]
    oa = work.get("open_access") or {}
    return {"openalex_id": work.get("id"), "doi": clean_doi(work.get("doi")), "title": work.get("display_name"), "year": work.get("publication_year"),
            "type": work.get("type"), "authors": [a for a in authors if a], "venue": source.get("display_name"), "is_oa": oa.get("is_oa"),
            "oa_status": oa.get("oa_status"), "oa_pdf_urls": oa_pdf_urls(work), "oa_landing_url": (work.get("best_oa_location") or {}).get("landing_page_url"),
            "license": (work.get("best_oa_location") or {}).get("license")}


def download_pdf(client, url, dest):
    time.sleep(0.3)
    with client.stream("GET", url, headers={"Accept": "application/pdf,*/*"}) as response:
        if response.status_code != 200:
            return {"ok": False, "reason": f"http_{response.status_code}", "url": url}
        chunks, size = [], 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > MAX_PDF_BYTES:
                return {"ok": False, "reason": "too_large", "url": url}
            chunks.append(chunk)
        data = b"".join(chunks)
    if not data.startswith(b"%PDF-"):
        return {"ok": False, "reason": "not_pdf", "url": url, "content_type": response.headers.get("content-type", "")[:60]}
    dest.write_bytes(data)
    return {"ok": True, "url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pdf", required=True, help="the review PDF (its reference section supplies the citation keys)")
    parser.add_argument("--doi", required=True, help="the review's DOI (its OpenAlex record supplies the resolved reference list)")
    parser.add_argument("--out", default="data/pdfs/refs")
    parser.add_argument("--no-download", action="store_true")
    parser.add_argument("--layer-manifest", help="knowledge-layer manifest to append downloaded papers to")
    parser.add_argument("--review-key", default="yanez2025")
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    entries = reference_entries(Path(args.pdf))
    api = OpenAlex()
    try:
        review = api.work_by_doi(args.doi)
        if not review:
            raise SystemExit("the review's DOI is not in OpenAlex")
        works = {w["id"]: summarize(w) for w in api.works_by_ids(review.get("referenced_works", []))}
        print(f"review: {review.get('display_name')} | OpenAlex referenced works: {len(review.get('referenced_works', []))} fetched: {len(works)} | parsed entries: {len(entries)}", flush=True)
        # attach citation keys: by DOI first, then by squashed-title substring
        by_doi = {w["doi"]: wid for wid, w in works.items() if w["doi"]}
        key_of, unmatched_keys = {}, []
        for key, entry in entries.items():
            match = DOI.search(entry)
            wid = by_doi.get(clean_doi(match.group(0))) if match else None
            if wid is None:
                squashed = letters(entry)
                candidates = [wid for wid, w in works.items() if wid not in key_of and len(letters(w["title"])) >= 20 and letters(w["title"]) in squashed]
                wid = candidates[0] if len(candidates) == 1 else None
            if wid is None or wid in key_of:
                unmatched_keys.append(key)
            else:
                key_of[wid] = key
        results, counts = {}, {}
        for n, (wid, work) in enumerate(sorted(works.items(), key=lambda kv: (key_of.get(kv[0]) or "~", kv[1]["year"] or 0)), 1):
            key = key_of.get(wid)
            record = {**work, "key": key, "entry": entries.get(key) if key else None}
            status = "paywalled"
            if work["oa_pdf_urls"] and not args.no_download:
                dest = out / f"{slug(key) if key else 'ref-' + wid.rsplit('/', 1)[-1].lower()}.pdf"
                attempts = []
                for url in work["oa_pdf_urls"][:3]:
                    try:
                        got = download_pdf(api.client, url, dest)
                    except httpx.HTTPError as exc:
                        got = {"ok": False, "reason": exc.__class__.__name__, "url": url}
                    attempts.append(got)
                    if got["ok"]:
                        break
                record["download_attempts"] = attempts
                if attempts[-1]["ok"]:
                    status, record["pdf"], record["sha256"] = "downloaded", str(dest), attempts[-1]["sha256"]
                else:
                    status = "oa_download_failed"
            elif work["oa_pdf_urls"]:
                status = "oa_available"
            record["status"] = status
            counts[status] = counts.get(status, 0) + 1
            results[wid] = record
            print(f"{n:3d}/{len(works)} {key or '-':9s} {status:18s} {(work['title'] or '')[:72]}", flush=True)
    finally:
        api.close()
    manifest = {"review_pdf": str(args.pdf), "review_doi": args.doi, "pulled_on": time.strftime("%Y-%m-%d"), "counts": counts,
                "parsed_entries": len(entries), "keys_without_openalex_match": unmatched_keys, "entries_without_match": {k: entries[k][:200] for k in unmatched_keys},
                "works": results,
                "note": "Downloaded PDFs are open-access copies named by the review's citation key (or OpenAlex ID). Paywalled works list DOIs for manual retrieval. Local, git-ignored data."}
    (out / "references.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    to_fetch = [r for r in results.values() if r["status"] in ("paywalled", "oa_download_failed")]
    (out / "to-fetch.tsv").write_text("key\tyear\tdoi\tvenue\ttitle\n" + "\n".join(
        f"{r['key'] or '-'}\t{r['year'] or ''}\thttps://doi.org/{r['doi'] if r['doi'] else ''}\t{r['venue'] or ''}\t{r['title'] or ''}" for r in to_fetch) + "\n")
    if args.layer_manifest:
        path = Path(args.layer_manifest)
        layer = json.loads(path.read_text())
        existing = {s["key"] for s in layer["sources"]}
        for record in results.values():
            if record["status"] != "downloaded":
                continue
            key = slug(record["key"]) if record["key"] else "ref-" + record["openalex_id"].rsplit("/", 1)[-1].lower()
            if key in existing:
                continue
            layer["sources"].append({"key": key, "title": record["title"], "kind": "primary", "topic": "presentation", "doi": record["doi"],
                                     "uri": f"https://doi.org/{record['doi']}" if record["doi"] else record["openalex_id"],
                                     "license": f"open-access copy ({record.get('license') or 'license unstated'}); local use only", "redistributable": False,
                                     "pdf": record["pdf"], "sha256": None, "cited_as": record["key"], "year": record["year"], "venue": record["venue"]})
        for source in layer["sources"]:
            if source["key"] == args.review_key:
                source["pdf"] = str(args.pdf)
        path.write_text(json.dumps(layer, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"counts": counts, "keys_without_openalex_match": len(unmatched_keys)}, indent=2))
    print(f"\n{len(to_fetch)} works to fetch through your own access: {out / 'to-fetch.tsv'}")


if __name__ == "__main__":
    main()
