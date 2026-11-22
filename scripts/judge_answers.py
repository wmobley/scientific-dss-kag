"""Judge generated answers against the reviewed reference answers with the configured Tejas model (a different model
family from the Vista generator).

Input: an answer-eval results file under experiments/results and its raw replies under work/answer-eval/<stem>.raw.jsonl
(claim text; git-ignored). For every generated answer the judge sees the question, the benchmark's reference answer and the
model's claims joined into one answer, and returns one of agrees / partially_agrees / disagrees with one sentence of
reasoning. Passages never go to the judge: a claim that repeats eight or more consecutive words of any corpus passage is
dropped from the judged answer (counted in the output). Abstentions are recorded as `abstained` without a call. Output:
experiments/results/judge-<results stem>-<stamp>.json with ids, verdicts, reasons and per-configuration rates; no passage
text and no raw answers.

Usage: scripts/judge_answers.py --results experiments/results/<file>.json [--limit N] [--dry-run]
Requires OPENAI_API_KEY (and optionally OPENAI_BASE_URL / OPENAI_RESPONSE_MODEL) in the environment (.env)."""
import argparse, datetime, hashlib, json, sys, time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.evaluation import _grams  # noqa: E402
from scientific_dss_kag.openai_provider import OpenAIProvider, ProviderError  # noqa: E402
from scientific_dss_kag.retrieval import Retriever  # noqa: E402
from scientific_dss_kag.settings import OpenAISettings  # noqa: E402

VERDICTS = ("agrees", "partially_agrees", "disagrees")
VERBATIM_N = 8
CALLS_PER_PROVIDER = 50  # the provider's per-instance budget is 60; a batch script rotates instances
PROMPT = """You are grading an answer from a question-answering system against a reference answer written by a human reviewer.

Question: {question}

Reference answer: {reference}

System answer: {answer}

Judge whether the system answer agrees with the reference answer on the substance of the question. Ignore wording, extra
detail that does not contradict the reference, and missing citations. Return JSON with exactly these keys:
- "verdict": "agrees" (same conclusion, possibly more or less detail), "partially_agrees" (part of the reference is covered
  or the answer is broader and only touches it), or "disagrees" (contradicts the reference or answers a different question).
- "reason": one sentence."""
SCHEMA = {"name": "answer_judgement", "strict": True, "schema": {"type": "object", "additionalProperties": False, "required": ["verdict", "reason"],
          "properties": {"verdict": {"type": "string", "enum": list(VERDICTS)}, "reason": {"type": "string", "maxLength": 400}}}}


def load_cases(benchmark):
    """Reference answers by case id: the exported (reviewed) benchmark if it exists, else the draft."""
    for name in (f"{benchmark}.json", f"{benchmark}.draft.json"):
        path = ROOT / "experiments" / "benchmarks" / name
        if path.is_file():
            return {c["id"]: c for c in json.loads(path.read_text())["cases"]}, name
    raise SystemExit(f"no benchmark file for {benchmark} under experiments/benchmarks")


def answer_text(record, corpus_grams):
    """The model's claims joined into one answer, minus claims that repeat passage text verbatim. Returns (text, dropped)."""
    kept, dropped = [], 0
    for claim in record.get("claims", []):
        text = claim.get("text", "")
        if _grams(text, VERBATIM_N) & corpus_grams:
            dropped += 1
            continue
        kept.append(text.strip())
    return " ".join(kept), dropped


def judge_with_provider(settings):
    """Returns judge(question, reference, answer) -> {"verdict", "reason"} over Tejas, rotating provider instances."""
    state = {"provider": None, "calls": 0}

    def judge(question, reference, answer):
        if state["provider"] is None or state["calls"] >= CALLS_PER_PROVIDER:
            state["provider"], state["calls"] = OpenAIProvider(settings), 0
        state["calls"] += 1
        body = {"model": settings.response_model, "max_tokens": 600,
                "messages": [{"role": "user", "content": PROMPT.format(question=question, reference=reference, answer=answer)}],
                "response_format": {"type": "json_schema", "json_schema": SCHEMA}}
        data = state["provider"]._post("chat/completions", body)
        text = OpenAIProvider._chat_texts(data)[0]
        parsed = json.loads(text)
        if parsed.get("verdict") not in VERDICTS:
            raise ValueError("verdict")
        return {"verdict": parsed["verdict"], "reason": str(parsed.get("reason", ""))[:400], "judge_model": data.get("model", settings.response_model)}
    return judge


def judge_results(results_path, raw_path, cases, corpus_grams, judge, limit=0, pause=1.5, on_row=print):
    header = json.loads(results_path.read_text())["header"]
    rows, dropped_total, failures = [], 0, 0
    records = [json.loads(line) for line in raw_path.read_text().splitlines() if line.strip()]
    status_by_key = {(r["case_id"], r["configuration"], r.get("repetition", 1)): r["status"] for r in json.loads(results_path.read_text())["rows"]}
    if limit:
        records = records[:limit]
    for rec in records:
        case = cases.get(rec["case_id"])
        if case is None or not case.get("rubric"):
            rows.append({**_key(rec), "verdict": "no_reference", "reason": "case has no reference answer"}); continue
        status = status_by_key.get((rec["case_id"], rec["configuration"], rec.get("repetition", 1)))
        text, dropped = answer_text(rec, corpus_grams)
        dropped_total += dropped
        if status == "abstained" or not text:
            rows.append({**_key(rec), "verdict": "abstained" if status == "abstained" else "no_answer", "reason": "", "claims_dropped_verbatim": dropped}); continue
        try:
            verdict = judge(case["query"], case["rubric"], text)
        except (ProviderError, ValueError, KeyError, IndexError, TypeError) as exc:
            failures += 1
            rows.append({**_key(rec), "verdict": "judge_failed", "reason": type(exc).__name__, "claims_dropped_verbatim": dropped}); continue
        rows.append({**_key(rec), **verdict, "capability": case.get("capability"), "claims_dropped_verbatim": dropped})
        on_row(f"  {rec['configuration'][:40]:40s} {rec['case_id']:12s} {verdict['verdict']}")
        time.sleep(pause)
    return {"header": {"judged_results": results_path.name, "benchmark": header.get("benchmark"), "generator_model": header.get("model"),
                       "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest()[:16], "verbatim_claims_dropped": dropped_total, "judge_failures": failures,
                       "limitations": "Agreement with a human-reviewed two-sentence reference answer, judged by a model; not a check of scientific truth. "
                                      "Claims repeating passage text verbatim were withheld from the judge, so some answers were judged incomplete."},
            "rows": rows, "summary": summarize(rows)}


def _key(rec):
    return {"case_id": rec["case_id"], "configuration": rec["configuration"], "repetition": rec.get("repetition", 1)}


def summarize(rows):
    out = {}
    by_conf = defaultdict(list)
    for r in rows:
        by_conf[r["configuration"]].append(r)
    for conf, items in by_conf.items():
        counts = Counter(r["verdict"] for r in items)
        judged = sum(counts[v] for v in VERDICTS)
        out[conf] = {"counts": dict(counts), "judged": judged,
                     "agreement_rate": round((counts["agrees"] + 0.5 * counts["partially_agrees"]) / judged, 4) if judged else None,
                     "by_capability": {cap: dict(Counter(r["verdict"] for r in items if r.get("capability") == cap)) for cap in sorted({r.get("capability") for r in items if r.get("capability")})}}
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--results", required=True, help="answer-eval results file under experiments/results")
    parser.add_argument("--domain", default="groundwater-subsidence")
    parser.add_argument("--benchmark", help="benchmark stem to take the reference answers from (default: the results header's benchmark; use when the draft was renamed)")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--pause", type=float, default=1.5, help="seconds between judge calls (shared rate limit)")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; no judge call")
    args = parser.parse_args(argv)
    results_path = Path(args.results).resolve()
    if "results" not in results_path.parts or results_path.suffix != ".json":
        raise SystemExit("--results must be a .json under experiments/results")
    raw_path = ROOT / "work" / "answer-eval" / (results_path.name[:-5] + ".raw.jsonl")
    if not raw_path.is_file():
        raise SystemExit(f"raw replies not found: {raw_path} (run answer-eval with --keep-raw)")
    header = json.loads(results_path.read_text())["header"]
    cases, bench_name = load_cases(args.benchmark or header["benchmark"])
    records = sum(1 for line in raw_path.read_text().splitlines() if line.strip())
    plan = {"results": results_path.name, "benchmark_file": bench_name, "answers": records if not args.limit else min(records, args.limit), "cases_with_reference": sum(1 for c in cases.values() if c.get("rubric"))}
    if args.dry_run:
        print(json.dumps({**plan, "dry_run": True, "note": "no judge call was made"}, indent=2)); return 0
    settings = OpenAISettings.from_env()
    if not settings.enabled or not settings.api_key:
        raise SystemExit("OPENAI_API_KEY is not configured")
    print(json.dumps({**plan, "judge_model": settings.response_model}), flush=True)
    r = Retriever(domain=args.domain)
    corpus_grams = set()
    for e in r.evidence_for(r.resolve_layers(["dss", "edss", "domain"])):
        corpus_grams |= _grams(e.passage, VERBATIM_N)
    result = judge_results(results_path, raw_path, cases, corpus_grams, judge_with_provider(settings), limit=args.limit, pause=args.pause)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = results_path.parent / f"judge-{results_path.name[:-5]}-{stamp}.json"
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({"results": str(out), "summary": result["summary"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
