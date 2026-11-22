"""Check, with the configured Vista job's chat model, whether each gold paper of a drafted paper-level question actually
answers the question.

For each undecided case of a *.draft.json and each paper in its `expected_sources`, the paper's best passages for the
question (cached embedding similarity blended with the review page's offline text match) go to the model together with
the question and the reference answer; the model returns a verdict (supported / partial / not_supported), the ids of the
passages that support the answer, and one line of reasoning. Verdicts are written into the draft's `provenance` under
`verification` (ids, verdicts and the model's one-line reason only; no passage text) so the review page can show them and
so re-runs skip pairs already checked. Passages go only to the user's own job. The verifier is the same model family that
drafted the questions; its verdict is a screening aid, not a human decision.

Usage: scripts/verify_gold_papers.py --draft experiments/benchmarks/<stem>.draft.json [--limit N] [--all] [--redo]
Requires DSS_INFER_* in the environment (work/vista.env)."""
import argparse, hashlib, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.inference import InferenceClient, VistaEmbeddings  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.review import _draft_layer, _matched_passages, _read_decisions  # noqa: E402
from scientific_dss_kag.settings import InferenceSettings  # noqa: E402
from scientific_dss_kag.strategies import _json_object  # noqa: E402

VERDICTS = ("supported", "partial", "not_supported")
PROMPT = """You are checking a question set built from a literature review. A question was written from a review paragraph that
cites a paper. Decide whether THIS PAPER answers the question, judging only from the numbered passages of the paper below.

Question: {question}
Reference answer (written from the review paragraph): {answer}

Passages of the paper:
{passages}

Return JSON with exactly these keys:
- "verdict": "supported" if the passages give the answer (or the core of it), "partial" if they support only part of it or
  the paper is clearly relevant but the passages shown do not state the answer, "not_supported" if the paper does not
  address the question or says something else.
- "supporting_passages": the numbers of the passages that support the answer, best first (empty if none).
- "reason": one sentence.

Return only the JSON object."""


def candidate_passages(case, source_id, evidence, embedder, per_paper):
    """The paper's passages most likely to answer the question: top by cached embedding similarity, merged with the offline
    text match (both best first), capped at per_paper."""
    rows = [e for e in evidence if e.source_id == source_id and e.review_status == "reviewed"]
    if not rows:
        return []
    order = []
    if embedder is not None:
        scores, _ = embedder.embedding_scores(case["query"], rows, "verify")
        order = sorted(scores, key=lambda i: -scores[i])
    offline = _matched_passages(case["query"], {e.id: {"id": e.id, "source_id": e.source_id, "review_status": e.review_status, "passage": e.passage} for e in rows},
                                [source_id], per_source=3)
    merged = []
    for pool in (offline[:1], order, offline):
        for i in pool:
            if i not in merged:
                merged.append(i)
    return merged[:per_paper]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--draft", required=True, help="the *.draft.json under experiments/benchmarks")
    parser.add_argument("--domain", default="groundwater-subsidence")
    parser.add_argument("--limit", type=int, default=0, help="check only the first N (case, paper) pairs")
    parser.add_argument("--per-paper", type=int, default=6, help="passages of each paper shown to the model")
    parser.add_argument("--all", action="store_true", help="also check cases that already have a human decision")
    parser.add_argument("--redo", action="store_true", help="re-check pairs that already carry a verdict")
    args = parser.parse_args(argv)
    path = Path(args.draft)
    if not path.name.endswith(".draft.json") or "benchmarks" not in path.parts:
        raise SystemExit("--draft must be a .draft.json under experiments/benchmarks")
    doc = json.loads(path.read_text())
    settings = InferenceSettings.from_env()
    client = InferenceClient(settings, attempt_budget=600)
    embedder = VistaEmbeddings(client) if settings.embedding_model else None
    r = Retriever(domain=args.domain)
    layer = _draft_layer(doc)
    evidence = [e for e in r.evidence_for(r.resolve_layers([layer])) if e.review_status == "reviewed"]
    by_id = {e.id: e for e in evidence}
    decisions = _read_decisions(path)
    provenance = doc.setdefault("provenance", {})
    pairs = []
    for case in doc.get("cases", []):
        if not args.all and decisions.get(case["id"], {}).get("decision") in ("accept", "reject"):
            continue
        done = provenance.setdefault(case["id"], {}).setdefault("verification", {})
        for sid in case.get("expected_sources", []):
            if args.redo or sid not in done:
                pairs.append((case, sid))
    if args.limit:
        pairs = pairs[:args.limit]
    print(f"{len(pairs)} (case, paper) pairs to check with {settings.model}", flush=True)
    counts = dict.fromkeys(VERDICTS, 0)
    failures = 0
    for n, (case, sid) in enumerate(pairs, 1):
        t0 = time.time()
        ids = candidate_passages(case, sid, evidence, embedder, args.per_paper)
        if not ids:
            provenance[case["id"]]["verification"][sid] = {"verdict": "no_passages", "supporting_passages": [], "reason": "paper has no reviewed passages in the layer"}
            continue
        listing = "\n".join(f"[{k}] {by_id[i].passage}" for k, i in enumerate(ids, 1))
        try:
            reply = client.chat([{"role": "user", "content": PROMPT.format(question=case["query"], answer=case.get("rubric", ""), passages=listing)}], max_tokens=300, timeout=180)
            data = _json_object(reply.content)
        except Exception as exc:  # endpoint or budget failure: recorded, never raised mid-run
            failures += 1; print(f"{n:3d} {case['id']} {sid} failed {type(exc).__name__}", flush=True); continue
        verdict = data.get("verdict") if isinstance(data, dict) else None
        if verdict not in VERDICTS:
            failures += 1; print(f"{n:3d} {case['id']} {sid} unparseable", flush=True); continue
        numbers = [k for k in (data.get("supporting_passages") or []) if isinstance(k, int) and 1 <= k <= len(ids)]
        record = {"verdict": verdict, "supporting_passages": [ids[k - 1] for k in numbers], "shown_passages": ids,
                  "reason": str(data.get("reason", ""))[:300], "model": settings.model, "checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        provenance[case["id"]]["verification"][sid] = record
        counts[verdict] += 1
        print(f"{n:3d} {case['id']} {sid:26s} {verdict:14s} {len(record['supporting_passages'])} passages {time.time() - t0:5.1f}s", flush=True)
        if n % 10 == 0:
            path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    doc["verification"] = {"model": settings.model, "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest()[:16],
                           "note": "Per gold paper: whether the paper's best passages answer the question, as judged by the drafting model family; a screening aid for the human review, not a decision."}
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print(f"done: {counts}, failures {failures} -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
