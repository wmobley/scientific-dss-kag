"""Load a gold review's research questions into a service domain for review in the interface.

Reads experiments/benchmarks/review-questions.draft.json (built by scripts/build_review_questions.py) and the benchmark
files of the linked paragraph and sentence questions, and writes one "research" question per review section, and one per
subsection under it (a sub-question with `parent`, e.g. the kinds of user data under "what information is collected"), into
the domain, origin "drafted", waiting for review. Each carries its section, gold papers, the number of cited works not in the
corpus, and its linked paragraph and sentence questions (ids and question text, our own wording). Questions that already
exist are left alone unless --replace. Prints ids and counts only. Uses DSS_DB_* (store.DatabaseSettings).

Usage:
  scripts/import_review_questions.py --review yanez --project gw-team --domain dss-viz [--replace]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "experiments" / "benchmarks"
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.store import DatabaseSettings, PostgresStore  # noqa: E402


def research_cases(review, draft=None, bench=BENCH):
    """[(question id, case)] for one review's research questions, with linked question text from the benchmark files."""
    draft = draft or json.loads((bench / "review-questions.draft.json").read_text())
    spec = json.loads((bench / "review-questions.spec.json").read_text())["reviews"][review]
    linked_text = {}
    for filename in spec["paragraph_sets"] + spec["sentence_sets"]:
        for case in json.loads((bench / filename).read_text())["cases"]:
            linked_text[case["id"]] = case["query"]
    out = []
    for q in draft["questions"]:
        if q["review"] != review:
            continue
        linked = {kind: [{"id": i, "query": linked_text.get(i, "")} for i in ids] for kind, ids in q["linked_questions"].items()}
        out.append((q["id"], {"id": q["id"], "query": q["query"], "rubric": "", "expected_sources": q["expected_sources"],
                              "context": ["Evidence"], "capability": "synthesis", "layers": [q["layer"]],
                              "exclude_sources": q["exclude_sources"], "section": q["section"], "review": review,
                              "cited_not_ingested": q["cited_not_ingested"], "linked_questions": linked,
                              "parent": q.get("parent"), "kind": q.get("kind"), "children": q.get("children", [])}))
    return out


def load(store, project_id, domain_id, cases, replace=False):
    """Write the cases; returns (written, skipped)."""
    written = skipped = 0
    for question_id, case in cases:
        if store.question(project_id, domain_id, question_id) is not None and not replace:
            skipped += 1
            continue
        store.put_question(project_id, domain_id, question_id, "research", "drafted", case)
        written += 1
    return written, skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--review", required=True, choices=["yanez", "walling"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--replace", action="store_true", help="overwrite research questions that already exist")
    args = parser.parse_args(argv)
    store = PostgresStore(DatabaseSettings.from_env())
    if store.domain(args.project, args.domain) is None:
        sys.exit(f"no domain {args.domain} in project {args.project}")
    cases = research_cases(args.review)
    written, skipped = load(store, args.project, args.domain, cases, args.replace)
    print(f"{args.domain}: {written} research questions written, {skipped} already present (use --replace to overwrite)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
