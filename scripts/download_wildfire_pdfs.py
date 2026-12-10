#!/usr/bin/env python
"""Download the open-access PDFs of the screened wildfire-recovery papers (decision "include" with a pdf_url).

Only the open-access copy OpenAlex names is fetched: never through a library proxy or a subscription login (UT Libraries
warns that unauthorized automated downloading can suspend access for the whole university). One request at a time, with
a pause between papers; a file already downloaded is skipped, so a stopped run resumes. PDFs and the record stay under the
git-ignored data/ folder. Prints counts only.

Usage:
  python scripts/download_wildfire_pdfs.py [--screened data/candidates/wildfire-recovery/screened.json] \
      [--out data/pdfs/wildfire-recovery] [--pause 2.0] [--limit N]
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


def short_id(openalex_id):
    return (openalex_id or "").rsplit("/", 1)[-1]


def included(screened):
    for paper in screened["candidates"]:
        if (paper.get("screen") or {}).get("decision") == "include" and (paper.get("pdf_url") or "").startswith("https://"):
            yield paper


def run(screened, out, client, pause=2.0, limit=None, sleep=time.sleep):
    out.mkdir(parents=True, exist_ok=True)
    record_path = out / "downloads.json"
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    counts = Counter()
    for n, paper in enumerate(included(screened)):
        if limit is not None and n >= limit:
            break
        key = short_id(paper["openalex_id"])
        dest = out / f"{key}.pdf"
        if dest.exists() and record.get(key, {}).get("ok"):
            counts["already"] += 1
            continue
        try:
            result = download_pdf(client, paper["pdf_url"], dest)
        except httpx.HTTPError as exc:
            result = {"ok": False, "reason": type(exc).__name__, "url": paper["pdf_url"]}
        result.update({"openalex_id": paper["openalex_id"], "doi": paper.get("doi"), "title": paper.get("title"), "year": paper.get("year")})
        record[key] = result
        counts["ok" if result["ok"] else result["reason"]] += 1
        record_path.write_text(json.dumps(record, indent=1))
        sleep(pause)
    return dict(counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--screened", type=Path, default=ROOT / "data/candidates/wildfire-recovery/screened.json")
    parser.add_argument("--out", type=Path, default=ROOT / "data/pdfs/wildfire-recovery")
    parser.add_argument("--pause", type=float, default=2.0)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    screened = json.loads(args.screened.read_text())
    with httpx.Client(timeout=TIMEOUT, follow_redirects=True, trust_env=False, headers={"User-Agent": UA}) as client:
        counts = run(screened, args.out, client, pause=args.pause, limit=args.limit)
    print(json.dumps(counts))


if __name__ == "__main__":
    main()
