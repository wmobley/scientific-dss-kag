"""Write a one-sentence summary of each passage of a knowledge layer with the configured Vista job's chat model (option 2,
user-approved 2026-11-20).

Each summary says what its paragraph reports (its finding, method, setting, definition or claim) in the paper's own key
terms. Summaries are general on purpose, not written for any question set, because users will ask questions nobody has
seen. They are meant to be searched as a second entry beside each passage (the better of the two matches counts), never
pasted into the passage text: a shared prefix on every passage of a paper made those passages indistinguishable and cut
recall by a third (verification log, 2026-11-20).

The model sees the paper title and BATCH numbered passages per call; WORKERS calls run in parallel, which the server's
continuous batching serves together. Output: $DSS_DATA_DIR/knowledge/<layer>/passage-summaries.json, keyed by evidence id
with the passage's source hash (derived from copyrighted text: never committed). Headings, references and fragments get an
empty summary. Re-runs skip passages already summarized for the same text unless --redo. Passages go only to the user's own
job.

Usage: scripts/draft_passage_summaries.py --layer dss [--sources dk-ref-a,dk-ref-b | --sources-file ids.txt] [--limit N]
       [--batch 10] [--workers 6] [--redo]
Requires DSS_INFER_* in the environment (work/vista.env)."""
import argparse, hashlib, json, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.domain import user_layers_dir  # noqa: E402
from scientific_dss_kag.inference import InferenceClient  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.settings import InferenceSettings  # noqa: E402
from scientific_dss_kag.strategies import _json_object  # noqa: E402

PASSAGE_CHARS = 1800   # per passage in the prompt
SUMMARY_CHARS = 400    # per summary kept
PROMPT = """Below are numbered paragraphs from one scientific paper titled "{title}".
For each paragraph, write one sentence (at most 40 words) saying what it reports: the finding, method, setting, definition
or claim, using the paper's own key terms so that someone searching for that content would find it. Do not mention the
paper, its authors or citations. If a paragraph is only a heading, a reference list entry, a caption or a fragment with no
content, write an empty string for it.
Return only JSON: {{"summaries": ["...", "...", ...]}} with exactly {n} strings, in paragraph order.

Paragraphs:
{paragraphs}"""


def summaries_path(layer):
    return Path(user_layers_dir()) / layer / "passage-summaries.json"


def parse_summaries(data, n):
    """The list of n cleaned summaries, or None when the reply does not have exactly n strings."""
    items = data.get("summaries") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != n or not all(isinstance(s, str) for s in items):
        return None
    return [" ".join(s.split())[:SUMMARY_CHARS] for s in items]


def batches(passages, size):
    """Consecutive runs of at most `size` passages, kept within one source so each call has one title."""
    out, current = [], []
    for e in passages:
        if current and (len(current) == size or current[-1].source_id != e.source_id):
            out.append(current); current = []
        current.append(e)
    if current:
        out.append(current)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--layer", required=True)
    parser.add_argument("--domain", default="groundwater-subsidence")
    parser.add_argument("--sources", help="comma-separated source ids (default: every source of the layer)")
    parser.add_argument("--sources-file", help="file with one source id per line")
    parser.add_argument("--limit", type=int, default=0, help="at most N passages")
    parser.add_argument("--batch", type=int, default=10)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--redo", action="store_true")
    args = parser.parse_args(argv)
    settings = InferenceSettings.from_env()
    r = Retriever(domain=args.domain)
    pool = [e for e in r.evidence_for(r.resolve_layers([args.layer])) if e.review_status == "reviewed"]
    wanted = None
    if args.sources:
        wanted = set(args.sources.split(","))
    elif args.sources_file:
        wanted = {line.strip() for line in Path(args.sources_file).read_text().splitlines() if line.strip()}
    if wanted is not None:
        pool = [e for e in pool if e.source_id in wanted]
    titles = {sid: (src.get("title") if isinstance(src, dict) else getattr(src, "title", None)) or sid for sid, src in r._all_sources.items()}
    path = summaries_path(args.layer)
    doc = json.loads(path.read_text()) if path.is_file() else {"layer": args.layer, "summaries": {}}
    have = doc["summaries"]
    todo = [e for e in sorted(pool, key=lambda e: (e.source_id, e.start)) if args.redo or have.get(e.id, {}).get("source_hash") != e.source_hash]
    if args.limit:
        todo = todo[:args.limit]
    jobs = batches(todo, args.batch)
    print(f"layer {args.layer}: {len(pool)} passages in scope, {len(todo)} to summarize in {len(jobs)} calls, {args.workers} in parallel, model {settings.model}", flush=True)
    lock = threading.Lock()
    local = threading.local()
    stats = {"done": 0, "failed": 0, "empty": 0}
    started = time.time()

    def client():
        if not hasattr(local, "client"):
            local.client = InferenceClient(settings, attempt_budget=max(50, 3 * len(jobs) // max(1, args.workers) + 20))
        return local.client

    def run(batch):
        listing = "\n".join(f"[{k}] " + " ".join(e.passage.split())[:PASSAGE_CHARS] for k, e in enumerate(batch, 1))
        prompt = PROMPT.format(title=titles.get(batch[0].source_id, batch[0].source_id), n=len(batch), paragraphs=listing)
        try:
            reply = client().chat([{"role": "user", "content": prompt}], max_tokens=70 * len(batch) + 60, timeout=300)
            return batch, parse_summaries(_json_object(reply.content), len(batch)), None
        except Exception as exc:  # endpoint or budget failure: recorded, never raised mid-run
            return batch, None, type(exc).__name__

    def save():
        doc.update({"model": settings.model, "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest()[:16]})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False) + "\n")
        tmp.replace(path)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool_exec:
        futures = [pool_exec.submit(run, b) for b in jobs]
        for n, future in enumerate(as_completed(futures), 1):
            batch, summaries, error = future.result()
            with lock:
                if summaries is None:
                    stats["failed"] += len(batch)
                    print(f"{n:5d}/{len(jobs)} {batch[0].source_id} {len(batch)} passages failed ({error or 'unusable reply'})", flush=True)
                    continue
                stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                for e, s in zip(batch, summaries):
                    have[e.id] = {"source_hash": e.source_hash, "summary": s, "drafted": stamp}
                    stats["done"] += 1; stats["empty"] += not s
                if n % 10 == 0 or n == len(jobs):
                    save()
                    rate = stats["done"] / max(1.0, time.time() - started)
                    print(f"{n:5d}/{len(jobs)} calls, {stats['done']} summaries ({stats['empty']} empty), {stats['failed']} failed, {rate:.1f} passages/s", flush=True)
    save()
    print(f"done: {stats['done']} summaries ({stats['empty']} empty), {stats['failed']} failed -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
