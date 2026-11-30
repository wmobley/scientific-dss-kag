"""Build the research-question level of the review benchmarks from the gold review papers' own structure.

Reads experiments/benchmarks/review-questions.spec.json (one research question per review section) and the user-local
layer corpora ($DSS_DATA_DIR/knowledge/<layer>/corpus.json, which hold the review text and never leave this machine), and
writes experiments/benchmarks/review-questions.draft.json with, for each research question:
  - the review passages of its section (ids only),
  - its gold papers: the ingested papers the review cites in that section (and, for Walling, in its Table 1 row),
    plus how many cited works are not in the corpus,
  - the existing paragraph and sentence questions whose source passage lies in the section (a case id carries its review
    passage number, e.g. y2-015-1 -> passage 015).
Output holds ids, counts and the spec's own questions only, never review or paper text. Prints a summary.

Usage: uv run python scripts/build_review_questions.py [--data-dir data]
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "experiments" / "benchmarks"
KEY_CITE = re.compile(r"\[([A-Z][A-Za-z0-9*+]*\d{2}[a-z]?(?:\s*,\s*[A-Z][A-Za-z0-9*+]*\d{2}[a-z]?)*)\]")
AUTHOR_YEAR = re.compile(r"([A-Z][A-Za-z'\-]+(?:\s+(?:de|De|van|Van|von)\s+[A-Z][A-Za-z'\-]+)*(?:\s+[A-Z][A-Za-z'\-]+)?)"
                         r"(?:\s+et al\.?|\s+and\s+[A-Z][A-Za-z'\-]+)?,?\s+((?:19|20)\d{2})[a-z]?")


def norm(key):
    return re.sub(r"[\s.]", "", key).lower()


def cited_keys(text, style):
    """The citations in `text`, each as a frozenset of its possible keys: bracket keys ([XOW*20, LC19]) or author-year
    groups ((Smith et al., 2011; Lee, 2015)), where a multi-word surname gives two spellings of one citation."""
    text = re.sub(r"\s+", " ", text)
    if style == "keys":
        return {frozenset([k.strip()]) for m in KEY_CITE.finditer(text) for k in m.group(1).split(",")}
    keys = set()
    for group in re.findall(r"\(([^()]*\d{4}[^()]*)\)", text):
        for part in group.split(";"):
            m = AUTHOR_YEAR.search(part.strip())
            if m:  # both spellings of a multi-word surname ("De Kort" -> DeKort2007; "Vitorino de Souza" -> Vitorino2017)
                surname, year = m.group(1), m.group(2)
                keys.add(frozenset({surname.replace(" ", "") + year, surname.split()[0] + year}))
    return keys


def walling_table(passages):
    """{(type, n): text of that Table 1 row} from the table passages (type is Stakeholder, Model or System)."""
    text = re.sub(r"\s+", " ", " ".join(passages))
    rows, kind = {}, None
    for m in re.finditer(r"(Stakeholder- ?oriented|Model-oriented|System-oriented)|(?:(?<=\) )|(?<=oriented ))(\d{1,2})\. ([^()]+\([^()]*\))", text):
        if m.group(1):
            kind = m.group(1).split("-")[0].strip()
        elif kind:
            rows[(kind, int(m.group(2)))] = m.group(3)
    return rows


def case_passage(case_id):
    m = re.search(r"-(\d{3})(?:-|$)", case_id)
    return int(m.group(1)) if m else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", default=os.environ.get("DSS_DATA_DIR") or str(ROOT / "data"))
    args = parser.parse_args(argv)
    spec = json.loads((BENCH / "review-questions.spec.json").read_text())
    out = {"note": spec["note"].replace("review-questions.draft.json", "this file") + " Generated; edit the spec, not this file.",
           "status": "draft: research questions not yet reviewed by two people", "reviews": {}, "questions": []}
    for name, review in spec["reviews"].items():
        corpus = json.loads((Path(args.data_dir) / "knowledge" / review["layer"] / "corpus.json").read_text())
        key_to_source = {norm(s["cited_as"]): s["id"] for s in corpus["sources"] if s.get("cited_as")}
        passages = sorted((e for e in corpus["evidence"] if e["source_id"] == review["source_id"]), key=lambda e: e["start"])
        order = [e["id"] for e in passages]
        by_id = {e["id"]: e for e in passages}
        table = walling_table([by_id[p]["passage"] for p in review.get("table_passages", [])]) if review.get("table_passages") else {}
        questions = [q for q in spec["questions"] if q["review"] == name]
        starts = [order.index(q["start"]) for q in questions] + [order.index(review["end"])]
        if starts != sorted(starts):
            sys.exit(f"{name}: section starts are not in reading order")
        cases = {}
        for kind in ("paragraph_sets", "sentence_sets"):
            for filename in review[kind]:
                for case in json.loads((BENCH / filename).read_text())["cases"]:
                    cases[case["id"]] = (kind.split("_")[0], case_passage(case["id"]))
        def node(section, extra=""):
            """Gold papers, uncounted citations and linked questions for a run of review passages."""
            numbers = {int(p.rsplit("-", 1)[1]) for p in section}
            keys = set().union(set(), *(cited_keys(by_id[p]["passage"], review["citation_style"]) for p in section))
            keys |= cited_keys(extra, review["citation_style"]) if extra else set()
            matched = {cite: next((key_to_source[norm(k)] for k in cite if norm(k) in key_to_source), None) for cite in keys}
            return {"review_passages": section,
                    "expected_sources": sorted({source for source in matched.values() if source} - {review["source_id"]}),
                    "cited_not_ingested": len({min(map(norm, cite)) for cite, source in matched.items() if source is None}),
                    "linked_questions": {kind: sorted(c for c, (k, n) in cases.items() if k == kind and n in numbers)
                                         for kind in ("paragraph", "sentence")}}

        common = {"layer": review["layer"], "exclude_sources": [review["source_id"]]}
        for q, lo, hi in zip(questions, starts, starts[1:]):
            section = order[lo:hi]
            table_row = table.get(tuple(q["table_item"]), "") if q.get("table_item") else ""
            parent = {**{k: q[k] for k in ("id", "review", "section", "query")}, **common, **node(section, table_row), "parent": None, "kind": None}
            kids = q.get("children", [])
            if kids:
                bounds = [order.index(c["start"]) for c in kids] + [hi]
                if bounds != sorted(bounds) or bounds[0] < lo:
                    sys.exit(f"{q['id']}: sub-question starts are not in reading order inside the section")
                parent["linked_questions"] = node(order[lo:bounds[0]])["linked_questions"]  # questions on the intro passages only
                parent["children"] = [c["id"] for c in kids]
                out["questions"].append(parent)
                for c, clo, chi in zip(kids, bounds, bounds[1:]):
                    out["questions"].append({"id": c["id"], "review": name, "section": f'{q["section"]} › {c["kind"]}', "query": c["query"],
                                             **common, **node(order[clo:chi]), "parent": q["id"], "kind": c["kind"], "children": []})
            else:
                parent["children"] = []
                out["questions"].append(parent)
        out["reviews"][name] = {"source_id": review["source_id"], "layer": review["layer"], "questions": len(questions),
                                "sub_questions": sum(len(q.get("children", [])) for q in questions),
                                "table_rows_found": len(table) if review.get("table_passages") else None}
    (BENCH / "review-questions.draft.json").write_text(json.dumps(out, indent=1) + "\n")
    for q in out["questions"]:
        print(f'{"  " if q["parent"] else ""}{q["id"]:9} {len(q["review_passages"]):3} passages  {len(q["expected_sources"]):3} gold papers  '
              f'(+{q["cited_not_ingested"]} cited, not ingested)  linked: {len(q["linked_questions"]["paragraph"])} paragraph, '
              f'{len(q["linked_questions"]["sentence"])} sentence  | {q["section"]}')
    print("reviews:", out["reviews"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
