#!/usr/bin/env python
"""Seed candidates for the wildfire-recovery domain from OpenAlex (spec: docs/design/2026-12-10-wildfire-recovery-
literature-domain.md, section 2).

For each query in experiments/wildfire/queries.json: the top N OpenAlex works by relevance, articles and reviews only,
with an abstract, in English. Results are deduplicated by OpenAlex id; each candidate keeps the queries that found it.

The Marshall Fire exclusion: a candidate whose title, abstract or keywords mention "Marshall Fire" together with
Colorado, Boulder, Superior, Louisville, 2021 or 2022 is excluded. One that mentions "Marshall Fire" without those
words is kept and flagged `marshall_borderline` for the user's spot check.

A later round (for example queries the iDSS agent drafted from one phase's information needs) passes its own query
file and output path, and `--known` candidate files from earlier rounds: papers already found there are dropped, so a
round holds only new papers.

GET only, to api.openalex.org, generic client name with no email address. Writes
data/candidates/wildfire-recovery/seeds.json by default (local; /data/ is not committed).

Usage: scripts/wildfire_seeds.py [--per-query 30] [--queries PATH] [--out PATH] [--known PATH ...]
"""
import argparse
import datetime
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ROOT / "experiments" / "wildfire" / "queries.json"
OUT = ROOT / "data" / "candidates" / "wildfire-recovery" / "seeds.json"
OPENALEX = "https://api.openalex.org"
UA = "scientific-dss-kag-seeds/0.1 (research testbed; GET only)"
SELECT = ("id,doi,title,publication_year,type,language,abstract_inverted_index,keywords,"
          "open_access,best_oa_location,primary_location,cited_by_count")
MARSHALL = re.compile(r"\bmarshall\s+fire\b", re.I)
MARSHALL_CONTEXT = re.compile(r"\b(colorado|boulder|superior|louisville|2021|2022)\b", re.I)


def short_id(value):
    """'https://openalex.org/W123' -> 'W123'; None stays None."""
    return str(value).rstrip("/").rsplit("/", 1)[-1] if value else None


def abstract_text(inverted):
    """Rebuild an abstract from OpenAlex's inverted index ({word: [positions]})."""
    if not inverted:
        return ""
    positions = [(pos, word) for word, places in inverted.items() for pos in places]
    return " ".join(word for _, word in sorted(positions))


def marshall_status(title, abstract, keywords):
    """'excluded', 'borderline' or None, from the paper's own title, abstract and keywords."""
    text = " ".join([title or "", abstract or "", " ".join(keywords or [])])
    if not MARSHALL.search(text):
        return None
    return "excluded" if MARSHALL_CONTEXT.search(text) else "borderline"


def pdf_url(work):
    """The best open-access PDF link OpenAlex knows, or None."""
    for location in (work.get("best_oa_location"), work.get("primary_location")):
        if location and location.get("pdf_url"):
            return location["pdf_url"]
    return None


def candidate(work):
    """The fields kept for screening and loading. Abstract text stays local, under /data/."""
    keywords = [k.get("display_name") for k in work.get("keywords") or [] if k.get("display_name")]
    abstract = abstract_text(work.get("abstract_inverted_index"))
    return {
        "openalex_id": short_id(work.get("id")),
        "doi": work.get("doi"),
        "title": work.get("title") or "",
        "year": work.get("publication_year"),
        "type": work.get("type"),
        "abstract": abstract,
        "keywords": keywords,
        "cited_by_count": work.get("cited_by_count"),
        "is_oa": bool((work.get("open_access") or {}).get("is_oa")),
        "pdf_url": pdf_url(work),
        "marshall": marshall_status(work.get("title"), abstract, keywords),
    }


def merge(results_by_query):
    """{query id: [work, ...]} -> candidates keyed by OpenAlex id, each with the queries (and ranks) that found it."""
    merged = {}
    for query_id, works in results_by_query.items():
        for rank, work in enumerate(works, 1):
            item = candidate(work)
            if not item["openalex_id"]:
                continue
            kept = merged.setdefault(item["openalex_id"], {**item, "found_by": []})
            kept["found_by"].append({"query": query_id, "rank": rank})
    return merged


def search(client, query, per_query, pause=0.2, tries=4):
    params = {"search": query, "per-page": per_query, "select": SELECT,
              "filter": "type:article|review,has_abstract:true,language:en"}
    for attempt in range(tries):
        response = client.get(f"{OPENALEX}/works", params=params)
        time.sleep(pause)
        if response.status_code == 429 or response.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        response.raise_for_status()
        return response.json().get("results", [])
    response.raise_for_status()
    raise RuntimeError(f"OpenAlex kept answering {response.status_code}")


def drop_known(merged, known_paths):
    """Remove candidates already found in earlier rounds' candidate files; returns how many were dropped."""
    known = set()
    for path in known_paths:
        known |= {c["openalex_id"] for c in json.loads(Path(path).read_text())["candidates"]}
    dropped = [key for key in merged if key in known]
    for key in dropped:
        del merged[key]
    return len(dropped)


def summary(merged, n_queries, already_known=0):
    items = list(merged.values())
    return {
        "queries": n_queries,
        "already_known": already_known,
        "candidates": len(items),
        "excluded_marshall": sum(i["marshall"] == "excluded" for i in items),
        "borderline_marshall": sum(i["marshall"] == "borderline" for i in items),
        "with_pdf_url": sum(bool(i["pdf_url"]) for i in items),
        "open_access": sum(i["is_oa"] for i in items),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--per-query", type=int, default=None, help="results per query (default: queries.json)")
    parser.add_argument("--queries", type=Path, default=QUERIES, help="query file (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=OUT, help="candidates file to write (default: %(default)s)")
    parser.add_argument("--known", type=Path, nargs="*", default=[], help="earlier rounds' candidate files to skip")
    args = parser.parse_args(argv)
    spec = json.loads(args.queries.read_text())
    per_query = args.per_query or spec.get("filters", {}).get("per_query", 30)
    results = {}
    with httpx.Client(timeout=60, follow_redirects=True, trust_env=False,
                      headers={"User-Agent": UA, "Accept": "application/json"}) as client:
        for q in spec["queries"]:
            results[q["id"]] = search(client, q["query"], per_query)
            print(f"{q['id']:28s} {len(results[q['id']]):3d}", flush=True)
    merged = merge(results)
    report = summary(merged, len(spec["queries"]), drop_known(merged, args.known))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "queries_version": spec.get("version"), "per_query": per_query, "summary": report,
        "candidates": sorted(merged.values(), key=lambda c: c["openalex_id"]),
    }, indent=1))
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
