"""Seed a service domain's passage-vector cache from an existing vector cache file (e.g. one written by the Vista runs).

The query service embeds any passage missing from DSS_DATA_DIR/vectors/domains/<domain id>/ on that domain's first
question. For a full corpus (~15,000 passages) that takes far longer than a request may, so vectors computed earlier with
the same embedding model are copied in instead. Only rows for the domain's own passages (its corpus and layers, matched by
id and source hash) are written, so one project's cache never holds another's. Cache files hold ids, hashes and numbers
only. Prints counts only. Uses DSS_DB_* (store.DatabaseSettings).

Usage:
  scripts/seed_domain_vectors.py --project gw-team --domain gw --source data/vectors/vista-Qwen-Qwen3-Embedding-0.6B.json \
      [--data-dir /data]   # default: DSS_DATA_DIR, else ./data
"""
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.domain import use_repository  # noqa: E402
from scientific_dss_kag.repository import StoreRepository  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.store import DatabaseSettings, PostgresStore  # noqa: E402


def domain_keys(store, project_id, domain_id):
    """(id, source_hash) of every passage the domain's retriever can return: its corpus and all its layers."""
    with use_repository(StoreRepository(store, project_id)):
        retriever = Retriever(domain=domain_id)
        evidence = retriever.evidence_for(sorted(retriever.layers) + ["domain"])
    return {(e.id, e.source_hash) for e in evidence}


def seed(source, keys, out_dir):
    """Write the rows of `source` whose (id, source_hash) is in `keys` to out_dir, named as VistaEmbeddings expects."""
    data = json.loads(Path(source).read_text())
    model = data["embedding_model"]
    rows = [r for r in data["rows"] if (r["id"], r["source_hash"]) in keys]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"vista-{re.sub(r'[^A-Za-z0-9_.-]+', '-', model)}.json"
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=".vista-", suffix=".json")
    with os.fdopen(fd, "w") as handle:
        json.dump({"embedding_model": model, "dimension": data["dimension"], "rows": rows}, handle)
    os.replace(tmp, target)
    return model, len(rows), target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--source", required=True, help="a vector cache file: {embedding_model, dimension, rows: [{id, source_hash, vector}]}")
    parser.add_argument("--data-dir", default=os.environ.get("DSS_DATA_DIR") or "data")
    args = parser.parse_args(argv)
    store = PostgresStore(DatabaseSettings.from_env())
    keys = domain_keys(store, args.project, args.domain)
    model, written, target = seed(args.source, keys, Path(args.data_dir) / "vectors" / "domains" / args.domain)
    print(f"{args.domain}: {written} of {len(keys)} passages seeded ({model}); {len(keys) - written} will be embedded on first use")
    print(f"written to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
