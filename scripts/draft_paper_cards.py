"""Write one paper card per source of a knowledge layer with the configured Vista job's chat model (design spec
2026-11-18, section D.1).

For each source the model sees the paper's opening and closing passages (abstract, introduction and conclusion when the
text marks them, else the first and last 30 percent of passages, at most MAX_CHARS characters) and returns a summary, 3 to
6 findings each tied to the numbered passages that state it, a method/setting line and 10 keywords in the paper's own
words. Cards land in $DSS_DATA_DIR/knowledge/<layer>/cards.json (derived from copyrighted text: never committed) with
`review_status: candidate`; re-runs skip sources that already have a card unless --redo. Passages go only to the user's own
job. The card writer is the same model family as the question drafter and the answer generator; cards are retrieval aids
and candidate graph records, reviewed by a person before they count as knowledge.

Usage: scripts/draft_paper_cards.py --layer edss [--limit N] [--redo] [--sources dk-ref-a,dk-ref-b]
Requires DSS_INFER_* in the environment (work/vista.env)."""
import argparse, hashlib, json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.cards import cards_path  # noqa: E402
from scientific_dss_kag.inference import InferenceClient  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.settings import InferenceSettings  # noqa: E402
from scientific_dss_kag.strategies import _json_object  # noqa: E402

MAX_CHARS = 24000
SECTION = re.compile(r"^\s*(?:\d+\.?\s*)?(abstract|introduction|conclusions?|discussion|summary)\b", re.I)
PROMPT = """Below are numbered passages from one scientific paper (its opening and closing parts). Write a compact card for the
paper, as JSON with exactly these keys:
- "summary": two sentences saying what the paper studies and what it found or proposes.
- "findings": 3 to 6 items, each {{"label": one sentence stating one result, recommendation or conclusion the paper reports,
  "passages": [the numbers of the passages that state it, 1 to 3]}}. Only findings the passages actually state.
- "method_setting": one line: study type (e.g. controlled experiment, survey, system paper, review, case study), participants
  or system, and the application domain.
- "keywords": 10 short terms in the paper's own vocabulary that someone would search for to find this paper.
Do not include author names. Return only the JSON object.

Title: {title}

Passages:
{passages}"""


def select_passages(passages, max_chars=MAX_CHARS):
    """Opening and closing passages: those whose text starts with a section word (abstract, introduction, conclusion,
    discussion, summary) plus the first and last 30 percent by position, in order, cut to max_chars."""
    n = len(passages)
    head, tail = max(1, round(n * 0.3)), max(1, round(n * 0.3))
    wanted = set(range(head)) | set(range(max(0, n - tail), n)) | {i for i, p in enumerate(passages) if SECTION.match(p.passage)}
    chosen, used = [], 0
    for i in sorted(wanted):
        text = " ".join(passages[i].passage.split())
        if used + len(text) > max_chars:
            break
        chosen.append(passages[i]); used += len(text)
    return chosen


def parse_card(data, shown):
    """Validate the model's JSON against the passages shown; None when unusable."""
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str) or not isinstance(data.get("findings"), list):
        return None
    findings = []
    for f in data["findings"][:6]:
        if not isinstance(f, dict) or not isinstance(f.get("label"), str) or not f["label"].strip():
            continue
        nums = [k for k in (f.get("passages") or []) if isinstance(k, int) and 1 <= k <= len(shown)]
        findings.append({"label": " ".join(f["label"].split())[:400], "passage_ids": [shown[k - 1].id for k in nums][:3]})
    if not findings:
        return None
    keywords = [" ".join(str(k).split())[:60] for k in (data.get("keywords") or []) if str(k).strip()][:10]
    return {"summary": " ".join(data["summary"].split())[:700], "findings": findings,
            "method_setting": " ".join(str(data.get("method_setting", "")).split())[:300], "keywords": keywords}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--layer", required=True)
    parser.add_argument("--domain", default="groundwater-subsidence")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--redo", action="store_true")
    parser.add_argument("--sources", help="comma-separated source ids to (re)draft; default every source of the layer")
    args = parser.parse_args(argv)
    settings = InferenceSettings.from_env()
    client = InferenceClient(settings, attempt_budget=600)
    r = Retriever(domain=args.domain)
    pool = [e for e in r.evidence_for(r.resolve_layers([args.layer])) if e.review_status == "reviewed"]
    by_source = {}
    for e in pool:
        by_source.setdefault(e.source_id, []).append(e)
    titles = {sid: (src.get("title") if isinstance(src, dict) else getattr(src, "title", None)) or sid for sid, src in r._all_sources.items()}  # every loaded source, by id
    path = cards_path(args.layer)
    doc = json.loads(path.read_text()) if path.is_file() else {"layer": args.layer, "cards": []}
    have = {c["source_id"]: c for c in doc["cards"]}
    wanted = args.sources.split(",") if args.sources else sorted(by_source)
    todo = [sid for sid in wanted if sid in by_source and (args.redo or sid not in have)]
    if args.limit:
        todo = todo[:args.limit]
    print(f"layer {args.layer}: {len(by_source)} sources, {len(have)} cards already, {len(todo)} to draft with {settings.model}", flush=True)
    failures = 0
    for n, sid in enumerate(todo, 1):
        t0 = time.time()
        passages = sorted(by_source[sid], key=lambda e: e.start)
        shown = select_passages(passages)
        listing = "\n".join(f"[{k}] " + " ".join(p.passage.split()) for k, p in enumerate(shown, 1))
        title = titles.get(sid, sid)
        try:
            reply = client.chat([{"role": "user", "content": PROMPT.format(title=title, passages=listing)}], max_tokens=900, timeout=300)
            card = parse_card(_json_object(reply.content), shown)
        except Exception as exc:  # endpoint or budget failure: recorded, never raised mid-run
            card = None; print(f"{n:3d} {sid} failed {type(exc).__name__}", flush=True)
        if card is None:
            failures += 1; print(f"{n:3d} {sid} unusable reply", flush=True); continue
        record = {"source_id": sid, "title": title, **card, "passage_ids": [p.id for p in shown],
                  "source_hash": hashlib.sha256("".join(p.passage for p in shown).encode()).hexdigest(),
                  "origin": f"model_draft_{time.strftime('%Y-%m-%d', time.gmtime())}_{settings.model}", "review_status": "candidate",
                  "drafted": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        have[sid] = record
        doc["cards"] = [have[s] for s in sorted(have)]
        doc.update({"model": settings.model, "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest()[:16]})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        print(f"{n:3d} {sid:28s} findings={len(card['findings'])} keywords={len(card['keywords'])} shown={len(shown)} {time.time() - t0:5.1f}s", flush=True)
    print(f"done: {len(todo) - failures} cards written, {failures} failures -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
