#!/usr/bin/env python
"""Add a study design and/or quality grades to a layer's existing cards with the Tejas answer model (design spec
docs/design/2026-12-01-corpus-overview-and-quality-grades.md, section A2).

One call per paper and field. The model reads passages chosen by cards.descriptor_passages (the title block, then method /
results / limitations passages, then passages spread over the rest of the paper) and returns JSON: `design` picks one value
from cards.DESIGNS; `quality` grades the five cards.QUALITY_ITEMS yes / partly / no / na, each citing 1-3 numbered passages.
Only the requested fields are added; summaries and findings are untouched. Each field records its own origin (model, prompt
hash, passages shown / total, whether passages were left out), which the spot-check's pass marks are tied to.

Replies are validated (value in the list, every item graded, passage numbers among those shown); an unusable reply is retried
up to twice, then counted as a failure. Calls run one at a time, well under the shared limit of 100 calls per minute.
Passages go only to Tejas (cost, not privacy, is the constraint there). Cards stay in the user-local layer directory.

Usage: uv run --env-file .env python scripts/draft_card_descriptors.py --layer dss --fields design [--limit 5] [--redo]
       [--sources dk-ref-a,dk-ref-b] [--rerun]   (--rerun drafts the fields again into `descriptors_rerun` on each card,
       leaving the drafted values untouched; the Review tab's spot-check compares the two runs)
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.cards import cards_path, descriptor_passages, parse_design, parse_quality  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.settings import OpenAISettings  # noqa: E402
from scientific_dss_kag.strategies import _json_object  # noqa: E402
from scientific_dss_kag.tejas_chat import TejasChat  # noqa: E402

DESIGN_PROMPT = """Below are numbered passages from one scientific paper and a one-line note on its method. Classify the paper's
main study design. Choose exactly one of:
- "controlled experiment": participants or cases assigned to conditions that are compared (lab or online user experiments, A/B tests).
- "observational or field study": data observed or logged without assigning conditions (field deployments, log analyses, monitoring).
- "survey or questionnaire": the main data is people's answers to a survey or questionnaire.
- "case study": one or a few real cases (a site, a project, an organisation) examined in depth.
- "qualitative study": interviews, focus groups, workshops or observation analysed qualitatively.
- "system or tool paper": the main contribution is a system, tool or technique, possibly with a small demonstration or evaluation.
- "modelling or simulation": the main contribution is a model, algorithm run, optimisation or simulation on data.
- "review": a narrative, systematic or mapping review of other work.
- "theory or position paper": a conceptual framework, argument or agenda without new data.
- "other": none of the above.
When a paper builds a system and then runs a controlled experiment that is its main evidence, choose "controlled experiment".
Return only JSON: {{"design": "<one of the values above>"}}

Title: {title}
Method note: {method}

Passages:
{passages}"""

QUALITY_PROMPT = """Below are numbered passages from one scientific paper. Grade how the paper REPORTS its work on five items, using
only these passages. Grade each "yes", "partly", "no" or "na" (not applicable to this kind of paper), and cite 1 to 3 passage
numbers that support the grade (none when the grade is "no" because nothing is reported).
- "aim": the question or aim is stated clearly.
- "method_fit": the design can answer the stated question (for example a causal claim tested by a comparison, not only a demonstration).
- "data": who or what was studied is described: sample size, participants, data sets, study area; for a review, the search and selection.
- "checked": results are tested against something: statistics, a baseline or comparison, validation data, a user evaluation; for a
  review, how studies were appraised or combined.
- "limitations": the paper says what its results do not show.
This grades reporting and fit, not whether the findings are true.
Return only JSON: {{"quality": {{"aim": {{"grade": "...", "passages": [n]}}, "method_fit": {{...}}, "data": {{...}}, "checked": {{...}},
"limitations": {{...}}}}}}

Title: {title}

Passages:
{passages}"""

FIELDS = {"design": (DESIGN_PROMPT, 12000, 400), "quality": (QUALITY_PROMPT, 24000, 1200)}  # prompt, passage characters, reply tokens
RETRIES = 2


def prompt_hash(field):
    return hashlib.sha256(FIELDS[field][0].encode()).hexdigest()[:16]


def draft_one(chat, field, title, method, passages, max_tokens_extra=1800):
    """(value, origin details) or (None, None) after retries. Qwen3 may think before answering, so the reply budget includes
    room for that."""
    prompt, max_chars, reply_tokens = FIELDS[field]
    shown, cut = descriptor_passages(passages, max_chars=max_chars)
    listing = "\n".join(f"[{k}] " + " ".join(p.passage.split()) for k, p in enumerate(shown, 1))
    text = prompt.format(title=title, method=method or "(none)", passages=listing)
    for _ in range(RETRIES + 1):
        try:
            reply = chat([{"role": "user", "content": text}], max_tokens=reply_tokens + max_tokens_extra, timeout=300)
        except Exception as exc:  # endpoint failure: recorded, never raised mid-run
            print(f"    call failed {type(exc).__name__}: {exc}", flush=True)
            time.sleep(5)
            continue
        data = _json_object(reply.content)
        value = parse_design(data) if field == "design" else parse_quality(data, shown)
        if value is not None:
            return value, {"passages_shown": len(shown), "passages_total": len(passages), "cut": cut}
    return None, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--layer", required=True)
    parser.add_argument("--fields", default="design", help="comma-separated: design, quality")
    parser.add_argument("--domain", default="groundwater-subsidence")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--redo", action="store_true")
    parser.add_argument("--sources", help="comma-separated source ids; default every card of the layer")
    parser.add_argument("--rerun", action="store_true", help="draft again into descriptors_rerun (only for cards drafted with the current prompt)")
    args = parser.parse_args(argv)
    fields = [f for f in args.fields.split(",") if f]
    if not fields or set(fields) - set(FIELDS):
        sys.exit(f"--fields takes {', '.join(FIELDS)}")
    model = os.environ.get("DSS_ANSWER_MODEL", "").strip() or "Qwen3-32B"
    chat = TejasChat(OpenAISettings.from_env(), model)
    r = Retriever(domain=args.domain)
    by_source = {}
    for e in r.evidence_for(r.resolve_layers([args.layer])):
        if e.review_status == "reviewed":
            by_source.setdefault(e.source_id, []).append(e)
    path = cards_path(args.layer)
    doc = json.loads(path.read_text())
    cards = {c["source_id"]: c for c in doc["cards"]}
    wanted = args.sources.split(",") if args.sources else sorted(cards)
    if args.rerun:  # a second run only means something for drafts made with the same model and prompt
        todo = [sid for sid in wanted if sid in cards and sid in by_source and all(
            ((cards[sid].get("descriptors_origin") or {}).get(f) or {}).get("prompt_sha256") == prompt_hash(f)
            and (args.redo or f not in (cards[sid].get("descriptors_rerun") or {})) for f in fields)]
    else:
        todo = [sid for sid in wanted if sid in cards and sid in by_source and (args.redo or any(f not in cards[sid] for f in fields))]
    if args.limit:
        todo = todo[:args.limit]
    print(f"layer {args.layer}: {len(cards)} cards, {len(todo)} to draft ({', '.join(fields)}) with {model}", flush=True)
    failures = 0
    for n, sid in enumerate(todo, 1):
        card, t0 = cards[sid], time.time()
        passages = sorted(by_source[sid], key=lambda e: e.start)
        notes = []
        for field in fields:
            if not (args.redo or args.rerun) and field in card:
                continue
            value, details = draft_one(chat, field, card.get("title") or sid, card.get("method_setting"), passages)
            if value is None:
                failures += 1; notes.append(f"{field}=FAILED"); continue
            origin = {"model": model, "prompt_sha256": prompt_hash(field), "drafted": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **details}
            if args.rerun:
                card.setdefault("descriptors_rerun", {})[field] = value
            else:
                card[field] = value
                card.setdefault("descriptors_origin", {})[field] = origin
            notes.append(f"{field}={value if field == 'design' else '/'.join(v['grade'][0] for v in value.values())}"
                         + (" cut" if details["cut"] else ""))
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        print(f"{n:3d} {sid:28s} {' '.join(notes)} {time.time() - t0:5.1f}s", flush=True)
    print(f"done: {len(todo)} papers, {failures} failed fields -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
