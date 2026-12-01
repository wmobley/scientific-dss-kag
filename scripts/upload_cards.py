#!/usr/bin/env python
"""Upload a layer's local cards.json to the service database (layer_documents), whole: every card field and the top-level
keys, including `descriptors_checked` (design spec docs/design/2026-12-01-corpus-overview-and-quality-grades.md).

A live database write, run by the user. Cards are derived from copyrighted text: they go only to the service's own database
and are never committed. Without --write it only compares the local file with what is deployed and prints counts (no card
text). Uses DSS_DB_* (store.DatabaseSettings), e.g. from work/.env.tapis.

Usage: uv run --env-file work/.env.tapis python scripts/upload_cards.py --layer dss [--write]
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.cards import CHECKED_FIELDS, cards_path  # noqa: E402
from scientific_dss_kag.store import DatabaseSettings, PostgresStore  # noqa: E402


def summary(doc):
    """Counts only: cards, how many carry each descriptor, and the spot-check outcomes."""
    cards = (doc or {}).get("cards", [])
    have = Counter(field for c in cards for field in ("venue", "countries", "design", "quality") if c.get(field))
    checks = {f: (doc or {}).get("descriptors_checked", {}).get(f, {}).get("passed") for f in CHECKED_FIELDS}
    return {"cards": len(cards), **{f"with_{k}": v for k, v in sorted(have.items())}, "checked": checks}


def upload(store, layer, doc, write=False):
    if store.layer(layer) is None:
        raise SystemExit(f"no layer {layer} in the database")
    before = summary(store.layer_document(layer, "cards.json"))
    after = summary(doc)
    if write:
        store.put_layer_document(layer, "cards.json", doc)
    return before, after


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--layer", required=True)
    parser.add_argument("--write", action="store_true", help="write to the database (default: compare only)")
    args = parser.parse_args(argv)
    doc = json.loads(cards_path(args.layer).read_text())
    before, after = upload(PostgresStore(DatabaseSettings.from_env()), args.layer, doc, args.write)
    print(f"deployed: {before}\nlocal:    {after}")
    print("written" if args.write else "compare only; add --write to upload")
    return 0


if __name__ == "__main__":
    sys.exit(main())
