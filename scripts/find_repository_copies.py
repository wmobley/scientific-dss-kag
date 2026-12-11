#!/usr/bin/env python
"""Find another open copy for included wildfire-recovery papers that have no PDF yet, and download it.

A publisher often refuses an automated request (HTTP 403) or OpenAlex names no PDF link at all, while the same paper sits
openly in a repository (PubMed Central, arXiv, a university archive). For each included paper without a downloaded
PDF, this asks OpenAlex for every location it knows (50 papers per request), keeps the open ones with a PDF link the
first attempt did not already try, and tries them in order: repositories first, then other open hosts. The first
copy that is a real PDF wins.

Same rules as download_wildfire_pdfs.py: open-access copies only, never through a library proxy or a subscription
login, one request at a time with a pause between papers. Results go to <pdfs>/repository-downloads.json, kept apart
from downloads.json so this can run while that download is still going; `--merge` later copies the successes into
downloads.json, which the upload script reads. Prints counts only.

Usage:
  python scripts/find_repository_copies.py --screened A.json [B.json ...] [--pdfs data/pdfs/wildfire-recovery] \
      [--pause 2.0] [--limit N] [--merge]
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pull_references import TIMEOUT, UA, download_pdf  # noqa: E402

OPENALEX = "https://api.openalex.org"
BATCH = 50


def short_id(openalex_id):
    return (openalex_id or "").rstrip("/").rsplit("/", 1)[-1]


def missing(screened_files, downloads):
    """Included papers (deduplicated, in order) whose first download failed, or that never had a PDF link. A paper
    with a link but no download record is still waiting for download_wildfire_pdfs.py and is left to it."""
    out, seen = [], set()
    for path in screened_files:
        for paper in json.loads(Path(path).read_text())["candidates"]:
            key = short_id(paper["openalex_id"])
            if (paper.get("screen") or {}).get("decision") != "include" or key in seen:
                continue
            seen.add(key)
            record = downloads.get(key)
            failed = record is not None and not record.get("ok")
            no_link = not (paper.get("pdf_url") or "").startswith("https://")
            if failed or (record is None and no_link):
                out.append(paper)
    return out


def alternatives(work, tried):
    """Open PDF links for one OpenAlex work, repositories first, without the link already tried."""
    links = []
    for loc in work.get("locations") or []:
        url = loc.get("pdf_url") or ""
        if not loc.get("is_oa") or not url.startswith("https://") or url == tried or url in (u for _, u in links):
            continue
        kind = ((loc.get("source") or {}).get("type") or "")
        links.append((0 if kind == "repository" else 1, url))
    return [url for _, url in sorted(links, key=lambda pair: pair[0])]


def locations(client, keys, pause=0.2):
    """{key: OpenAlex work with its locations} for up to BATCH keys per request."""
    found = {}
    for i in range(0, len(keys), BATCH):
        batch = keys[i:i + BATCH]
        response = client.get(f"{OPENALEX}/works", params={
            "filter": "openalex_id:" + "|".join(batch), "select": "id,locations", "per-page": BATCH})
        response.raise_for_status()
        for work in response.json().get("results", []):
            found[short_id(work["id"])] = work
        time.sleep(pause)
    return found


def run(papers, pdfs, client, downloads, pause=2.0, limit=None, sleep=time.sleep, lookup=locations):
    record_path = pdfs / "repository-downloads.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    todo = [p for p in papers if not record.get(short_id(p["openalex_id"]), {}).get("ok")]
    if limit is not None:
        todo = todo[:limit]
    works = lookup(client, [short_id(p["openalex_id"]) for p in todo])
    counts = Counter()
    for paper in todo:
        key = short_id(paper["openalex_id"])
        tried = (downloads.get(key) or {}).get("url") or paper.get("pdf_url") or ""
        links = alternatives(works.get(key) or {}, tried)
        if not links:
            counts["no_other_copy"] += 1
            continue
        result = {"ok": False, "reason": "none_worked", "tried": []}
        for url in links:
            try:
                attempt = download_pdf(client, url, pdfs / f"{key}.pdf")
            except httpx.HTTPError as exc:
                attempt = {"ok": False, "reason": type(exc).__name__, "url": url}
            result["tried"].append({"url": url, "ok": attempt["ok"], "reason": attempt.get("reason", "")})
            sleep(pause)
            if attempt["ok"]:
                result = {**attempt, "tried": result["tried"], "source": "repository_retry"}
                break
        result.update({"openalex_id": paper["openalex_id"], "doi": paper.get("doi"), "title": paper.get("title"),
                       "year": paper.get("year")})
        record[key] = result
        counts["ok" if result["ok"] else "none_worked"] += 1
        record_path.write_text(json.dumps(record, indent=1))
    return dict(counts)


def merge(pdfs):
    """Copy successful repository downloads into downloads.json; returns how many were added."""
    record = json.loads((pdfs / "repository-downloads.json").read_text())
    downloads_path = pdfs / "downloads.json"
    downloads = json.loads(downloads_path.read_text())
    added = 0
    for key, rec in record.items():
        if rec.get("ok") and (pdfs / f"{key}.pdf").is_file() and not downloads.get(key, {}).get("ok"):
            downloads[key] = rec
            added += 1
    downloads_path.write_text(json.dumps(downloads, indent=1))
    return added


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--screened", type=Path, nargs="+", required=True)
    parser.add_argument("--pdfs", type=Path, default=ROOT / "data/pdfs/wildfire-recovery")
    parser.add_argument("--pause", type=float, default=2.0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--merge", action="store_true", help="only copy successes into downloads.json")
    args = parser.parse_args(argv)
    if args.merge:
        print(json.dumps({"merged": merge(args.pdfs)}))
        return 0
    downloads = json.loads((args.pdfs / "downloads.json").read_text())
    papers = missing(args.screened, downloads)
    with httpx.Client(timeout=TIMEOUT, follow_redirects=True, trust_env=False, headers={"User-Agent": UA}) as client:
        counts = run(papers, args.pdfs, client, downloads, pause=args.pause, limit=args.limit)
    print(json.dumps({"papers_without_pdf": len(papers), **counts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
