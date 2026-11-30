"""Give every source in the dss manifest a Publication entity, deterministically.

For each manifest source: a `urn:dss:publication:<key without ref->` entity (kept if already authored) with
`attributes.kind` and `attributes.source` (the corpus source id `dk-<key>`), aliases built from authors and year, and a `cites`
edge from the review to every primary it cites (the manifest's `cited_as` marker). Idempotent; no network; no text copied.
Usage: python scripts/publications_from_manifest.py [--write]  (dry run prints the diff)."""
import argparse, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST, ENTITIES = ROOT / "knowledge/dss/manifest.json", ROOT / "knowledge/dss/entities.json"
ORIGIN = "manifest_2026-11-18"


def entity_id(key):
    return "urn:dss:publication:" + re.sub(r"^ref-", "", key)


def aliases_for(source):
    authors = source.get("authors") or []
    year = re.search(r"((?:19|20)\d{2})", source["key"][-4:] if source["key"][-4:].isdigit() else "")
    year = year.group(1) if year else (re.search(r"\((?:19|20)\d{2}", source.get("title", "")) or [""])[0].strip("(")
    if not year or not authors:
        return []
    surnames = [a.split()[-1] for a in authors]
    out = []
    if len(surnames) == 1:
        out.append(f"{surnames[0]} {year}")
    elif len(surnames) == 2:
        out += [f"{surnames[0]} and {surnames[1]} {year}", f"{surnames[0]} & {surnames[1]} {year}"]
    else:
        out.append(f"{surnames[0]} et al. {year}")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--write", action="store_true", help="write knowledge/dss/entities.json (default: dry run)")
    args = parser.parse_args(argv)
    manifest = json.loads(MANIFEST.read_text())
    sources = manifest["sources"] if isinstance(manifest, dict) else manifest
    doc = json.loads(ENTITIES.read_text())
    by_id = {e["id"]: e for e in doc["entities"]}
    review = next((s for s in sources if s["kind"] == "review"), None)
    added, updated, edges_added = [], [], []
    for s in sources:
        eid, sid = entity_id(s["key"]), f"dk-{s['key']}"
        if eid in by_id:
            attrs = by_id[eid].setdefault("attributes", {})
            if attrs.get("source") != sid:
                attrs["source"] = sid
                updated.append(eid)
            continue
        label = f"{(s.get('authors') or ['Unknown'])[0].split()[-1]}" + (" et al." if len(s.get("authors") or []) > 2 else "") + f", {s['title'][:110]}"
        entity = {"id": eid, "class": "Publication", "label": label, "origin": ORIGIN, "aliases": aliases_for(s),
                  "attributes": {"kind": s["kind"], "source": sid}}
        doc["entities"].append(entity); by_id[eid] = entity; added.append(eid)
    existing = {(e["from"], e["relation"], e["to"]) for e in doc["edges"]}
    if review:
        for s in sources:
            if s["kind"] == "primary" and s.get("cited_as") and (entity_id(review["key"]), "cites", entity_id(s["key"])) not in existing:
                edge = {"from": entity_id(review["key"]), "relation": "cites", "to": entity_id(s["key"]), "origin": ORIGIN}
                doc["edges"].append(edge); edges_added.append(edge["to"])
    print(f"publications added {len(added)}, source attribute set on {len(updated)}, cites edges added {len(edges_added)}")
    if args.write:
        ENTITIES.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        print("written", ENTITIES.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
