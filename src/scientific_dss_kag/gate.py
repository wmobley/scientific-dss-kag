"""Two-person question review, the domain scorecard, and the publish gate (docs/design/2026-11-22-domain-evidence-service.md,
"Domain lifecycle" steps 5 to 7 and the team review's "trust signal" changes).

- A question enters the benchmark only when DSS_REQUIRED_REVIEWERS different reviewers (default 2; 1 while a project has a
  single reviewer) accepted it (an edit counts as acceptance of the edited version; two different edits are a disagreement).
  Any rejection keeps it out. Fewer reviews than required is "pending".
- The scorecard never collapses to one number: it reports each question set separately (single-paper sentences, review
  paragraphs, human-written), with no answer counted as 0, paper recall, the passage recall where passage marks exist, the
  known ceiling of each set, and "N of M cited papers ingested".
- Publishing needs a benchmark run on the current corpus version, enough accepted questions, and enough of the cited papers.
"""
import os

CEILINGS = {
    "sentences": "drafted from the review's single-paper sentences; agreement reached 0.84 to 0.90 when the right passage was found",
    "paragraphs": "references are the review's own synthesis across papers; agreement has topped out near 0.7",
    "human": "written by people from scratch; the best predictor of real use",
    "research": "one per section of a gold review; scored against that section's paragraph questions, not a reference answer",
}
VERDICT_SCORE = {"agrees": 1.0, "partially_agrees": 0.5}
EDITABLE_FIELDS = ("query", "rubric", "expected_sources")  # a reviewer's edit can change only these; exclusions and layers stay
SETTLED_PREFIX = "settled@@"  # reviewer name of the project admin's tie-break decision (no real username contains "@@")
NOT_JUDGED = {"judge_failed"}


def _int_env(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float_env(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def required_reviewers():
    """How many different reviewers must accept a question (DSS_REQUIRED_REVIEWERS, default 2, at least 1)."""
    return max(1, _int_env("DSS_REQUIRED_REVIEWERS", 2))


def merge_reviews(questions, reviews, required=None):
    """questions: store rows; reviews: store rows. Returns {"accepted": [case...], "pending": [ids], "rejected": [ids],
    "disagreements": [{"id", "decisions"}]}. Accepted cases carry the agreed (possibly edited) case with its id and set."""
    required = required_reviewers() if required is None else required
    by_question, settled = {}, {}
    for r in reviews:
        if r["reviewer"].startswith(SETTLED_PREFIX):
            settled[r["question_id"]] = r
        else:
            by_question.setdefault(r["question_id"], {})[r["reviewer"]] = r
    out = {"accepted": [], "pending": [], "rejected": [], "disagreements": []}
    for q in questions:
        if q["id"] in settled:  # the admin's tie-break decides
            r = settled[q["id"]]
            if r["decision"] == "reject":
                out["rejected"].append(q["id"])
            else:
                case = {**q["case"], **_editable(r["edited_case"])} if r["decision"] == "edit" else dict(q["case"])
                out["accepted"].append({**case, "id": q["id"], "question_set": q["question_set"]})
            continue
        decisions = by_question.get(q["id"], {})
        kinds = [d["decision"] for d in decisions.values()]
        if "reject" in kinds:
            if any(k != "reject" for k in kinds):
                out["disagreements"].append({"id": q["id"], "decisions": {u: d["decision"] for u, d in decisions.items()}})
            else:
                out["rejected"].append(q["id"])
            continue
        if len(decisions) < required:
            out["pending"].append(q["id"])
            continue
        edits = [_editable(d["edited_case"]) for d in decisions.values() if d["decision"] == "edit"]
        if len({repr(sorted(e.items())) for e in edits}) > 1:
            out["disagreements"].append({"id": q["id"], "decisions": {u: d["decision"] for u, d in decisions.items()}})
            continue
        case = {**q["case"], **edits[0]} if edits else dict(q["case"])  # an edit changes only the fields it gives
        case.update({"id": q["id"], "question_set": q["question_set"]})
        out["accepted"].append(case)
    return out


def _editable(edited):
    return {k: v for k, v in (edited or {}).items() if k in EDITABLE_FIELDS}


def _agreement(verdicts):
    scored = [v for v in verdicts if v not in NOT_JUDGED]
    return round(sum(VERDICT_SCORE.get(v, 0.0) for v in scored) / len(scored), 3) if scored else None


def scorecard(run, questions, coverage=None):
    """Per-set scores for one benchmark run. `run`: a store benchmark_runs row whose rows carry case_id, verdict,
    source_recall and optionally fact_passage_given. `questions`: store rows (for the set of each case)."""
    set_of = {q["id"]: q["question_set"] for q in questions}
    sets = {}
    for row in (run or {}).get("rows", []):
        name = set_of.get(row.get("case_id"))
        if name is None:
            continue
        sets.setdefault(name, []).append(row)
    out = {"run_id": (run or {}).get("id"), "corpus_version": (run or {}).get("corpus_version"), "sets": {}, "coverage": coverage}
    for name, rows in sorted(sets.items()):
        recalls = [r["source_recall"] for r in rows if isinstance(r.get("source_recall"), (int, float))]
        facts = [r["fact_passage_given"] for r in rows if isinstance(r.get("fact_passage_given"), bool)]
        out["sets"][name] = {
            "questions": len(rows),
            "agreement_no_answer_as_zero": _agreement([r.get("verdict") for r in rows]),
            "no_answer": sum(1 for r in rows if r.get("verdict") in ("abstained", "no_answer")),
            "paper_recall": round(sum(recalls) / len(recalls), 3) if recalls else None,
            "fact_passage_recall": round(sum(facts) / len(facts), 3) if facts else None,
            "ceiling": CEILINGS.get(name),
        }
    return out


def publish_check(domain, runs, merged, coverage):
    """(ok, reasons) for publishing. `coverage`: {"ingested", "cited"} or None."""
    reasons = []
    min_accepted = _int_env("DSS_PUBLISH_MIN_QUESTIONS", 20)
    min_coverage = _float_env("DSS_PUBLISH_MIN_COVERAGE", 0.6)
    current = [r for r in runs if r.get("corpus_version") == domain["corpus_version"]]
    if not current:
        reasons.append("no benchmark run on the current papers; run the benchmark after the last change")
    if len(merged["accepted"]) < min_accepted:
        reviewers = required_reviewers()
        by = "one reviewer" if reviewers == 1 else f"{reviewers} reviewers"
        reasons.append(f"{len(merged['accepted'])} questions accepted by {by}; at least {min_accepted} are needed")
    if merged["disagreements"]:
        reasons.append(f"{len(merged['disagreements'])} reviewer disagreements to settle")
    if not coverage or not coverage.get("cited"):
        reasons.append("the review's reference list has not been matched to the uploaded papers")
    elif coverage["ingested"] / coverage["cited"] < min_coverage:
        reasons.append(f"{coverage['ingested']} of {coverage['cited']} cited papers ingested; at least {min_coverage:.0%} are needed")
    return not reasons, reasons
