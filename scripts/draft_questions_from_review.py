"""Draft benchmark questions from the paragraphs of a review that cite papers held in the corpus.

For each reviewed passage of the review source that cites at least one corpus source (bracketed citation markers matched to
the manifest's `cited_as`), one chat call to the configured Vista job (the user's own FlexServ) writes a question the
paragraph answers, a two-sentence reference answer in the model's own words, and a capability label. The gold is the set
of cited sources held in the corpus (`expected_sources`), the review itself is excluded from retrieval, and the passage
text never enters the output: the draft holds question, reference answer, source ids and the passage id for provenance.
The model never sees the manifest or any benchmark. Output is a *draft* for human review.

Usage: scripts/draft_questions_from_review.py --review dk-yanez2025 --out experiments/benchmarks/<stem>.draft.json [--limit N]
Requires DSS_INFER_* in the environment (work/vista.env)."""
import argparse, json, re, sys, time, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.inference import InferenceClient  # noqa: E402
from scientific_dss_kag.models import CAPABILITIES  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.settings import InferenceSettings  # noqa: E402
from scientific_dss_kag.strategies import _json_object  # noqa: E402

CITATION = re.compile(r"\[([A-Za-z\*∗]{2,6}\d{2}[a-z]?(?:,\s*[A-Za-z\*∗]{2,6}\d{2}[a-z]?)*)\]")
NAME = r"[A-Z][A-Za-z\-À-ſ']+(?: [A-Z][A-Za-z\-À-ſ']+)?"
PARENTHETICAL = re.compile(rf"(?:e\.g\.,? |see |cf\. )?(?:van |de |von )?({NAME})(?: et al\.| and {NAME}|,? Jr\.)?,? ((?:19|20)\d{{2}}[a-z]?(?:,\s*(?:19|20)\d{{2}}[a-z]?)*)")
NARRATIVE = re.compile(rf"(?:van |de |von )?({NAME})(?: et al\.| and {NAME})? \(((?:19|20)\d{{2}}[a-z]?)\)")


def bracket_keys(passage):
    """Citation keys of a bracket-style review ([ABC19, DEF*20])."""
    return {k.strip().replace("∗", "*") for m in CITATION.findall(passage) for k in m.split(",")}


def author_year_keys(passage, references):
    """Citation keys (`<Surname><year><suffix>`, as the parsed reference list names them) for an author-year review:
    parenthetical groups such as (Smith et al., 2011; Lee and Kim, 2009a) and narrative forms such as Smith (2011).
    `references` maps (surname lowercased, year) -> [keys]."""
    found = set()
    passage = " ".join(passage.split())  # extracted text wraps citation groups across lines
    groups = re.findall(r"\(([^()]*\b(?:19|20)\d{2}[a-z]?\b[^()]*)\)", passage)
    cands = [(m.group(1), y) for g in groups for m in PARENTHETICAL.finditer(g) for y in re.findall(r"(?:19|20)\d{2}[a-z]?", m.group(2))]
    cands += [(m.group(1), m.group(2)) for m in NARRATIVE.finditer(passage)]
    for name, year in cands:
        surname = re.sub(r"[^a-z]", "", name.split()[0].lower())
        hits = references.get((surname, int(year[:4])), [])
        hits = [h for h in hits if year[4:] == "" or h.endswith(year[4:])] or hits
        if hits:
            found.add(hits[0])
    return found


def reference_index(path):
    """(surname, year) -> [keys] from a parsed reference list ({key, year, ...} records)."""
    index = {}
    for r in json.loads(Path(path).read_text()):
        m = re.match(r"(.+?)(?:19|20)\d{2}[a-z]?$", r["key"])
        if m:
            index.setdefault((re.sub(r"[^a-z]", "", m.group(1).lower()), int(r["year"])), []).append(r["key"])
    return index
PROMPT = """You are helping build a question set from a literature review. Below is one paragraph of the review. The paragraph
cites other papers with bracketed keys such as [ABC19]; those papers are the evidence behind what the paragraph says.

Write, as JSON with exactly these keys:
- "question": one question a researcher could ask whose answer is what this paragraph reports. It must be answerable from the
  cited papers themselves, must not name the review, must not name authors or citation keys, and must not quote the paragraph.
- "reference_answer": the paragraph's answer in your own words, two sentences, no quotation, no author names.
- "capability": one of {capabilities}. Use "contradiction" when the paragraph contrasts disagreeing results, "applicability"
  when it says under which conditions or for which users something holds, "requirement_translation" when it gives design
  guidance, "provenance" when the point is which study established something, "citation_tracing" when the answer is a
  specific result that one cited study reported, otherwise "factual".
- "answerable_without_citations": true if the paragraph is only framing or the cited papers are not needed to answer, else false.

Paragraph:
\"\"\"{paragraph}\"\"\"

Return only the JSON object."""

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[])")


def citing_groups(passage, held, references=None):
    """Group the held papers a paragraph cites by the sentence that cites them: [(sentence, [source ids])], one entry per
    distinct set of held papers, in paragraph order. A key cited in several sentences is attributed to the first."""
    sentences = SENTENCE_SPLIT.split(" ".join(passage.split()))
    seen, groups = set(), []
    for sentence in sentences:
        keys = author_year_keys(sentence, references) if references else bracket_keys(sentence)
        ids = sorted({held[k] for k in keys if k in held} - seen)
        if ids:
            seen |= set(ids)
            groups.append((sentence, ids))
    return groups


HELD_PAPERS_PROMPT = """You are helping build a question set that tests whether a search system can find the right papers. Below is one
sentence from a literature review (with the paragraph it comes from, for context) and the papers that sentence cites, each
with its title and a few of its passages.

Write, as JSON with exactly these keys:
- "question": one specific question that the cited papers listed below answer, and whose answer is what the sentence
  attributes to them. It must be answerable from those papers' own text, must not ask whether literature or a review exists,
  must not name the review, authors or citation keys, and must not quote the sentence.
- "reference_answer": the answer in your own words, two sentences, drawn from the sentence and the papers' passages, no
  author names.
- "capability": one of {capabilities} (same meanings as before: "contradiction" for disagreeing results, "applicability" for
  conditions or user groups, "requirement_translation" for design guidance, "provenance" for which study established
  something, "citation_tracing" for a specific reported result, otherwise "factual").
- "grounded": true if the passages shown contain the answer, false if the sentence attributes something the passages do not show.

Sentence: \"\"\"{sentence}\"\"\"

Paragraph (context only): \"\"\"{paragraph}\"\"\"

Cited papers:
{papers}

Return only the JSON object."""



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--review", required=True, help="source id of the review (e.g. dk-yanez2025)")
    parser.add_argument("--out", required=True, help="draft benchmark path under experiments/benchmarks")
    parser.add_argument("--domain", default="groundwater-subsidence")
    parser.add_argument("--limit", type=int, default=0, help="draft only the first N eligible paragraphs")
    parser.add_argument("--min-chars", type=int, default=300, help="skip passages shorter than this")
    parser.add_argument("--citations", choices=["bracket", "author-year"], default="bracket", help="citation style of the review")
    parser.add_argument("--references", help="author-year: the parsed reference list ({key, year, ...} records) the keys resolve against")
    parser.add_argument("--manifest", default=str(ROOT / "knowledge/dss/manifest.json"), help="manifest whose cited_as keys name the held papers")
    parser.add_argument("--mode", choices=["paragraph", "held-papers"], default="paragraph",
                        help="paragraph: one question per citing paragraph (v1); held-papers: one question per citing sentence, written from the held papers' titles and passages")
    parser.add_argument("--skip-accepted", help="held-papers: a v1 draft whose accepted cases (per its decisions file) mark paragraphs to skip, unless the gold-paper check flagged them")
    parser.add_argument("--passages-per-paper", type=int, default=3)
    args = parser.parse_args(argv)
    out = Path(args.out)
    if out.suffix != ".json" or "benchmarks" not in out.parts or not out.name.endswith(".draft.json"):
        raise SystemExit("--out must be a .draft.json under experiments/benchmarks")
    settings = InferenceSettings.from_env()
    client = InferenceClient(settings, attempt_budget=600)
    r = Retriever(domain=args.domain)
    manifest = json.loads(Path(args.manifest).read_text())
    sources = manifest["sources"] if isinstance(manifest, dict) else manifest
    layer = manifest.get("layer", "dss") if isinstance(manifest, dict) else "dss"
    held = {s["cited_as"].strip("[]").replace("\u2217", "*"): f"dk-{s['key']}" for s in sources if s.get("cited_as")}
    if args.citations == "author-year" and not args.references:
        raise SystemExit("--citations author-year needs --references")
    references = reference_index(args.references) if args.citations == "author-year" else None
    layer_pool = [e for e in r.evidence_for(r.resolve_layers([layer])) if e.review_status == "reviewed"]
    present = {e.source_id for e in layer_pool}
    held = {k: v for k, v in held.items() if v in present}  # a manifest source skipped at build time (e.g. a PDF too long) is not held
    pool = [e for e in layer_pool if e.source_id == args.review]
    eligible = []
    for e in pool:
        keys = author_year_keys(e.passage, references) if references else bracket_keys(e.passage)
        cited_held = sorted({held[k] for k in keys if k in held})
        if cited_held and len(e.passage) >= args.min_chars:
            eligible.append((e, sorted(keys), cited_held))
    if args.limit:
        eligible = eligible[:args.limit]
    print(f"review passages {len(pool)}, eligible {len(eligible)}", flush=True)
    cases, provenance, failures = [], {}, []
    if args.mode == "held-papers":
        return draft_from_held_papers(args, client, settings, layer, layer_pool, held, eligible, references, out)
    for n, (e, keys, cited_held) in enumerate(eligible, 1):
        t0 = time.time()
        try:
            reply = client.chat([{"role": "user", "content": PROMPT.format(capabilities=", ".join(CAPABILITIES), paragraph=e.passage)}], max_tokens=700, timeout=240)
            data = _json_object(reply.content)
        except Exception as exc:  # endpoint or budget failure: recorded, never raised mid-run
            failures.append({"passage": e.id, "error": type(exc).__name__}); print(f"{n:3d} {e.id} failed {type(exc).__name__}", flush=True); continue
        if not data or not isinstance(data.get("question"), str) or not isinstance(data.get("reference_answer"), str):
            failures.append({"passage": e.id, "error": "unparseable"}); print(f"{n:3d} {e.id} unparseable", flush=True); continue
        capability = data.get("capability") if data.get("capability") in CAPABILITIES else "factual"
        cid = f"{args.review.removeprefix('dk-')[:1] or 'q'}-" + e.id.rsplit("-", 1)[-1]
        cases.append({"id": cid, "query": data["question"].strip()[:2000], "context": ["Evidence"], "expected_sources": cited_held,
                      "capability": capability, "layers": [layer, "domain"], "exclude_sources": [args.review],
                      "rubric": data["reference_answer"].strip()[:500]})
        provenance[cid] = {"passage": e.id, "cited_keys": keys, "cited_held": cited_held, "cited_not_held": [k for k in keys if k not in held],
                           "answerable_without_citations": bool(data.get("answerable_without_citations")), "latency_s": round(time.time() - t0, 1)}
        print(f"{n:3d} {cid} {capability:22s} {provenance[cid]['latency_s']:5.1f}s sources={len(cited_held)}", flush=True)
    doc = {"note": "DRAFT written by scripts/draft_questions_from_review.py; questions and reference answers are model-drafted and await human review. "
                   "Gold is source-level (expected_sources). The review is excluded from retrieval. No passage text is stored here.",
           "review": args.review, "drafting_model": settings.model, "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest()[:16],
           "drafted": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": cases, "provenance": provenance, "failures": failures}
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(cases)} cases, {len(failures)} failures -> {out}")
    return 0


def skipped_passages(v1_path):
    """Passage ids of a v1 draft's accepted cases that the gold-paper check did not flag (nothing to redraft there)."""
    v1 = json.loads(Path(v1_path).read_text())
    decisions_path = Path(v1_path).with_name(Path(v1_path).name[:-len(".draft.json")] + ".decisions.json")
    decisions = json.loads(decisions_path.read_text()).get("decisions", {}) if decisions_path.is_file() else {}
    skip = set()
    for case in v1.get("cases", []):
        prov = v1.get("provenance", {}).get(case["id"], {})
        verdicts = [prov.get("verification", {}).get(s, {}).get("verdict") for s in case.get("expected_sources", [])]
        flagged = bool(verdicts) and all(v == "not_supported" for v in verdicts)
        if decisions.get(case["id"], {}).get("decision") == "accept" and not flagged and prov.get("passage"):
            skip.add(prov["passage"])
    return skip


def draft_from_held_papers(args, client, settings, layer, layer_pool, held, eligible, references, out):
    """v2 drafting: one question per citing sentence, written from the cited held papers' titles and passages."""
    sys.path.insert(0, str(ROOT / "src"))
    from scientific_dss_kag.review import _matched_passages
    titles = {}
    for e in layer_pool:
        titles.setdefault(e.source_id, getattr(e, "source_title", None))
    evidence = {e.id: {"id": e.id, "source_id": e.source_id, "review_status": e.review_status, "passage": e.passage} for e in layer_pool}
    by_id = {e.id: e for e in layer_pool}
    manifest_titles = {f"dk-{s['key']}": s.get("title", "") for s in (json.loads(Path(args.manifest).read_text()).get("sources", []))}
    skip = skipped_passages(args.skip_accepted) if args.skip_accepted else set()
    jobs = []
    for e, keys, cited_held in eligible:
        if e.id in skip:
            continue
        for sentence, ids in citing_groups(e.passage, held, references):
            jobs.append((e, sentence, ids))
    print(f"held-papers mode: {len(jobs)} citing sentences to draft ({len(skip)} accepted paragraphs skipped)", flush=True)
    cases, provenance, failures = [], {}, []
    prefix = args.review.removeprefix("dk-")[:1] or "q"
    for n, (e, sentence, ids) in enumerate(jobs, 1):
        t0 = time.time()
        papers = []
        for sid in ids:
            shown = _matched_passages(sentence, evidence, [sid], per_source=args.passages_per_paper)
            body = "\n".join(f"    - {by_id[i].passage[:900]}" for i in shown)
            papers.append(f"- Paper {len(papers) + 1}: {manifest_titles.get(sid) or sid}\n{body}")
        prompt = HELD_PAPERS_PROMPT.format(capabilities=", ".join(CAPABILITIES), sentence=sentence, paragraph=e.passage[:2500], papers="\n".join(papers))
        try:
            reply = client.chat([{"role": "user", "content": prompt}], max_tokens=700, timeout=240)
            data = _json_object(reply.content)
        except Exception as exc:
            failures.append({"passage": e.id, "sentence_index": n, "error": type(exc).__name__}); print(f"{n:3d} {e.id} failed {type(exc).__name__}", flush=True); continue
        if not data or not isinstance(data.get("question"), str) or not isinstance(data.get("reference_answer"), str):
            failures.append({"passage": e.id, "sentence_index": n, "error": "unparseable"}); print(f"{n:3d} {e.id} unparseable", flush=True); continue
        capability = data.get("capability") if data.get("capability") in CAPABILITIES else "factual"
        cid = f"{prefix}2-{e.id.rsplit('-', 1)[-1]}-{len([c for c in cases if c['id'].startswith(f'{prefix}2-' + e.id.rsplit('-', 1)[-1])]) + 1}"
        cases.append({"id": cid, "query": data["question"].strip()[:2000], "context": ["Evidence"], "expected_sources": ids,
                      "capability": capability, "layers": [layer, "domain"], "exclude_sources": [args.review], "rubric": data["reference_answer"].strip()[:500]})
        provenance[cid] = {"passage": e.id, "cited_held": ids, "grounded": bool(data.get("grounded")), "latency_s": round(time.time() - t0, 1), "mode": "held-papers"}
        print(f"{n:3d} {cid} {capability:22s} {provenance[cid]['latency_s']:5.1f}s sources={len(ids)} grounded={provenance[cid]['grounded']}", flush=True)
    doc = {"note": "DRAFT (v2, held-papers mode) written by scripts/draft_questions_from_review.py: one question per citing sentence, written from the cited papers' titles and passages; "
                   "model-drafted, awaits human review. Gold is source-level (expected_sources). The review is excluded from retrieval. No passage text is stored here.",
           "review": args.review, "drafting_model": settings.model, "prompt_sha256": hashlib.sha256(HELD_PAPERS_PROMPT.encode()).hexdigest()[:16],
           "drafted": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": cases, "provenance": provenance, "failures": failures}
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(cases)} cases, {len(failures)} failures -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
