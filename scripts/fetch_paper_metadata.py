#!/usr/bin/env python
"""Add each paper's venue and author countries to a layer's cards, from OpenAlex by DOI (design spec
docs/design/2026-12-01-corpus-overview-and-quality-grades.md, section A1).

corpus.json `venue` mostly holds a document type ("article", "conference-paper"), and affiliation text is missing from the
opening of about a third of the papers, so both come from OpenAlex instead. Every source has a DOI. For each card this
writes `venue` (OpenAlex primary source name), `countries` (distinct institution country codes over all authors),
`first_author_country` and `metadata_origin`. Missing values stay empty and are counted. Near-duplicate venue names are
reported for a by-hand mapping.

Network: GET only, to api.openalex.org, up to 50 DOIs per request with a pause between requests; the client identifies
itself generically. Only DOIs are sent. Cards stay in the user-local layer directory (never committed).

Usage: scripts/fetch_paper_metadata.py --layer dss [--redo] [--dry-run]
"""
import argparse
import collections
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.cards import cards_path  # noqa: E402

OPENALEX = "https://api.openalex.org"
UA = "scientific-dss-kag-metadata/0.1 (research testbed; GET only)"
SELECT = "id,doi,primary_location,authorships"
BATCH = 50


def norm_doi(doi):
    doi = str(doi or "").strip().lower()
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi) or None


def work_metadata(work):
    """{"venue", "countries", "first_author_country", "work_id"} from one OpenAlex work record."""
    source = ((work.get("primary_location") or {}).get("source") or {})
    countries, first = [], None
    for authorship in work.get("authorships") or []:
        codes = [i.get("country_code") for i in authorship.get("institutions") or [] if i.get("country_code")]
        codes += [c for c in authorship.get("countries") or [] if c]
        codes = list(dict.fromkeys(str(c).upper() for c in codes))  # upper-case first, then drop repeats
        if authorship.get("author_position") == "first" and first is None and codes:
            first = codes[0]
        countries += [c for c in codes if c not in countries]
    return {"venue": " ".join(str(source.get("display_name") or "").split()) or None, "countries": countries,
            "first_author_country": first, "work_id": work.get("id")}


def venue_key(name):
    """Lower case, no punctuation, no years or ordinals: names that differ only by these are probably the same venue."""
    text = re.sub(r"\b(19|20)\d\d\b|\b\d+(st|nd|rd|th)\b", " ", str(name).lower())
    return " ".join(re.sub(r"[^a-z ]", " ", text).split())


def near_duplicate_venues(names):
    groups = collections.defaultdict(set)
    for name in names:
        if name:
            groups[venue_key(name)].add(name)
    return [sorted(g) for g in groups.values() if len(g) > 1]


def fetch(dois, client, pause=1.0):
    """{normalized doi: work record} for the given DOIs."""
    found = {}
    for i in range(0, len(dois), BATCH):
        chunk = dois[i:i + BATCH]
        response = client.get(f"{OPENALEX}/works", params={"filter": "doi:" + "|".join(chunk), "per-page": BATCH, "select": SELECT})
        response.raise_for_status()
        for work in response.json().get("results", []):
            if norm_doi(work.get("doi")):
                found[norm_doi(work["doi"])] = work
        time.sleep(pause)
    return found


def apply(cards, sources, works, fetched, redo=False):
    """Write metadata onto the cards in place; returns counts."""
    counts = collections.Counter()
    for card in cards:
        if card.get("metadata_origin") and not redo:
            counts["kept"] += 1
            continue
        doi = norm_doi((sources.get(card["source_id"]) or {}).get("doi"))
        work = works.get(doi) if doi else None
        if work is None:
            counts["not_found"] += 1
            continue
        meta = work_metadata(work)
        card.update({"venue": meta["venue"], "countries": meta["countries"], "first_author_country": meta["first_author_country"],
                     "metadata_origin": {"source": "openalex", "work_id": meta["work_id"], "fetched": fetched}})
        counts["written"] += 1
        counts["venue"] += bool(meta["venue"])
        counts["countries"] += bool(meta["countries"])
        counts["first_author_country"] += bool(meta["first_author_country"])
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--layer", required=True)
    parser.add_argument("--redo", action="store_true", help="refetch cards that already have metadata")
    parser.add_argument("--dry-run", action="store_true", help="fetch and report; do not write cards.json")
    args = parser.parse_args(argv)
    path = cards_path(args.layer)
    doc = json.loads(path.read_text())
    sources = {s["id"]: s for s in json.loads((path.parent / "corpus.json").read_text())["sources"]}
    todo = [c for c in doc["cards"] if args.redo or not c.get("metadata_origin")]
    dois = sorted({d for d in (norm_doi((sources.get(c["source_id"]) or {}).get("doi")) for c in todo) if d})
    print(f"layer {args.layer}: {len(doc['cards'])} cards, {len(todo)} to fetch, {len(dois)} DOIs", flush=True)
    with httpx.Client(timeout=60, follow_redirects=True, trust_env=False, headers={"User-Agent": UA, "Accept": "application/json"}) as client:
        works = fetch(dois, client)
    counts = apply(doc["cards"], sources, works, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), redo=args.redo)
    print(" ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    for group in near_duplicate_venues(c.get("venue") for c in doc["cards"]):
        print("near-duplicate venues:", " | ".join(group))
    if not args.dry_run:
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        print(f"written -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
