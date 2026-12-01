"""Attached-papers check for the research-question explorer (2026-12-01 spec): no generation calls.

For every part of saved `axis` plans (work/plans/<review>-<stamp>.jsonl, written by eval_plans.py), rank the layer's paper
summary cards against the part question exactly as the explorer will (strategies.rank_papers_by_cards: one embedding pass,
one rerank call per part) and report how often the attached papers include one of the review's cited papers, with 5 and 15
attached, against the expected rate for the same number of random papers. Embedding and rerank use the deployed
search-models pod (DSS_SEARCH_MODELS_URL / _SECRET).

Writes experiments/results/attach-<review>-<stamp>.json (ids and scores only, no plan or card text).

Usage: uv run --env-file .env --env-file work/.env.tapis python scripts/eval_attach.py --plans work/plans/walling-<stamp>.jsonl --review walling
"""
import argparse
import datetime
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
ATTACH = (5, 15)


def random_hit_rate(pool, gold, k):
    """Chance that k papers drawn at random from `pool` include at least one of `gold`."""
    if not gold or k <= 0:
        return 0.0
    k = min(k, pool)
    return 1 - math.comb(pool - gold, k) / math.comb(pool, k)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--plans", required=True, help="a work/plans/*.jsonl file from eval_plans.py")
    parser.add_argument("--review", choices=["walling", "yanez"], required=True)
    parser.add_argument("--variant", default="axis")
    args = parser.parse_args(argv)

    from scientific_dss_kag.cards import card_docs, load_cards
    from scientific_dss_kag.inference import VistaEmbeddings
    from scientific_dss_kag.search_models import search_models_from_env
    from scientific_dss_kag.strategies import rank_papers_by_cards

    draft = json.loads((ROOT / "experiments" / "benchmarks" / "review-questions.draft.json").read_text())
    roots = {q["id"]: q for q in draft["questions"] if q["review"] == args.review and not q["parent"]}
    plans = [json.loads(line) for line in open(args.plans) if json.loads(line)["variant"] == args.variant]
    models = search_models_from_env({**os.environ, "DSS_SEARCH_MODELS": "remote"})
    embedder = VistaEmbeddings(models)

    rows = []
    for plan in plans:
        root = roots.get(plan["question_id"])
        if root is None:
            continue
        pool = [c for c in load_cards(root["layer"]) if c["source_id"] not in set(root["exclude_sources"])]
        docs = card_docs(pool)
        gold = {s for s in root.get("expected_sources", [])} & {c["source_id"] for c in pool}
        for i, part in enumerate(plan["parts"]):
            picked = rank_papers_by_cards(part["question"], docs, embedder, models.rerank, max(ATTACH))
            row = {"question_id": root["id"], "part": i, "review_papers_with_cards": len(gold), "pool": len(docs),
                   "rerank_failed": picked["failure"]}
            for k in ATTACH:
                row[f"hit@{k}"] = bool(gold & set(picked["kept"][:k])) if gold else None
                row[f"random@{k}"] = round(random_hit_rate(len(docs), len(gold), k), 3) if gold else None
            rows.append(row)
            print(f"{root['id']:7} part {i}  gold={len(gold):2}  " + "  ".join(f"hit@{k}={row[f'hit@{k}']} random@{k}={row[f'random@{k}']}" for k in ATTACH), flush=True)

    scored = [r for r in rows if r["hit@5"] is not None]
    summary = {"parts": len(rows), "parts_scored": len(scored), "rerank_failed": sum(r["rerank_failed"] for r in rows)}
    for k in ATTACH:
        summary[f"hit@{k}"] = round(sum(r[f"hit@{k}"] for r in scored) / len(scored), 3) if scored else None
        summary[f"random@{k}"] = round(sum(r[f"random@{k}"] for r in scored) / len(scored), 3) if scored else None
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "experiments" / "results" / f"attach-{args.review}-{stamp}.json"
    out.write_text(json.dumps({"header": {"review": args.review, "plans": Path(args.plans).name, "variant": args.variant, "started": stamp},
                               "rows": rows, "summary": summary}, indent=1) + "\n")
    print(json.dumps({"results": str(out.relative_to(ROOT)), "summary": summary}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
