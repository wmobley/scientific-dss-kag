"""scripts/build_review_questions.py: citation parsing, the Walling Table 1 reader, and the committed spec/draft (ids only)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_review_questions", ROOT / "scripts" / "build_review_questions.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def test_bracket_keys_one_citation_each():
    keys = build.cited_keys("Users differ [XOW*20, LC19] and adapt [CCH*14a].", "keys")
    assert keys == {frozenset(["XOW*20"]), frozenset(["LC19"]), frozenset(["CCH*14a"])}


def test_author_year_groups_and_multi_word_surnames():
    keys = build.cited_keys("Stakeholders matter (McIntosh et al., 2011; Abelein and Paech, 2015; De Kort and Booij, 2007).", "author-year")
    assert frozenset(["McIntosh2011"]) in keys and frozenset(["Abelein2015"]) in keys
    assert frozenset(["DeKort2007", "De2007"]) in keys   # one citation, two possible spellings
    assert build.norm("Garrido-Baserba2016") == "garrido-baserba2016"


def test_walling_table_rows():
    text = ("Challenge type Description Stakeholder- oriented 1. Identifying stakeholders (Arnott and Pervan, 2005) "
            "2. Prioritizing stakeholder influence (Abelein and Paech, 2015) Model-oriented 1. Understanding the type of decision "
            "(Sojda et al., 2012) System-oriented 1. Providing pertinent queries and results (Liu et al., 2008)")
    rows = build.walling_table([text])
    assert set(rows) == {("Stakeholder", 1), ("Stakeholder", 2), ("Model", 1), ("System", 1)}
    assert "Sojda" in rows[("Model", 1)]


def test_case_ids_carry_their_review_passage():
    assert build.case_passage("y2-015-1") == 15 and build.case_passage("w-003") == 3 and build.case_passage("x") is None


def test_committed_draft_holds_ids_and_our_questions_only():
    draft = json.loads((ROOT / "experiments" / "benchmarks" / "review-questions.draft.json").read_text())
    spec_qs = {q["id"]: q["query"] for q in json.loads((ROOT / "experiments" / "benchmarks" / "review-questions.spec.json").read_text())["questions"]}
    assert len(draft["questions"]) == 20 and {q["id"] for q in draft["questions"]} == set(spec_qs)
    for q in draft["questions"]:
        assert q["query"] == spec_qs[q["id"]]
        assert set(q) == {"id", "review", "section", "query", "layer", "exclude_sources", "review_passages", "expected_sources",
                          "cited_not_ingested", "linked_questions"}
        assert all(p.startswith("ev-dk-") for p in q["review_passages"]) and all(s.startswith("dk-ref-") for s in q["expected_sources"])
