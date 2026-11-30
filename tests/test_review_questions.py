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
    spec_qs.update({c["id"]: c["query"] for q in json.loads((ROOT / "experiments" / "benchmarks" / "review-questions.spec.json").read_text())["questions"]
                    for c in q.get("children", [])})
    assert len(draft["questions"]) == 20 + 29 and {q["id"] for q in draft["questions"]} == set(spec_qs)
    for q in draft["questions"]:
        assert q["query"] == spec_qs[q["id"]]
        assert set(q) == {"id", "review", "section", "query", "layer", "exclude_sources", "review_passages", "expected_sources",
                          "cited_not_ingested", "linked_questions", "parent", "kind", "children"}
        assert all(p.startswith("ev-dk-") for p in q["review_passages"]) and all(s.startswith("dk-ref-") for s in q["expected_sources"])


# ---- one reviewer, research questions in the service (2026-11-30) ----
from scientific_dss_kag import gate  # noqa: E402
from scientific_dss_kag.store import MemoryStore  # noqa: E402

imp_spec = importlib.util.spec_from_file_location("import_review_questions", ROOT / "scripts" / "import_review_questions.py")
importer = importlib.util.module_from_spec(imp_spec)
imp_spec.loader.exec_module(importer)


def test_required_reviewers_setting(monkeypatch):
    q = [{"id": "q1", "question_set": "research", "case": {"query": "x"}}]
    one = [{"question_id": "q1", "reviewer": "alice", "decision": "accept", "edited_case": None}]
    monkeypatch.delenv("DSS_REQUIRED_REVIEWERS", raising=False)
    assert gate.required_reviewers() == 2 and gate.merge_reviews(q, one)["pending"] == ["q1"]
    monkeypatch.setenv("DSS_REQUIRED_REVIEWERS", "1")
    assert gate.required_reviewers() == 1 and [c["id"] for c in gate.merge_reviews(q, one)["accepted"]] == ["q1"]
    monkeypatch.setenv("DSS_REQUIRED_REVIEWERS", "0")
    assert gate.required_reviewers() == 1   # never zero


def test_importer_builds_research_cases_with_linked_question_text():
    cases = dict(importer.research_cases("yanez"))
    assert [i for i in cases if "." not in i] == [f"rq-y{n}" for n in range(1, 8)] and len(cases) == 7 + 29
    case = cases["rq-y1"]
    assert case["rubric"] == "" and case["section"] == "5 Input" and case["layers"] == ["dss"] and case["exclude_sources"] == ["dk-yanez2025"]
    assert case["parent"] is None and case["children"][:2] == ["rq-y1.1", "rq-y1.2"]
    child = cases["rq-y1.2"]
    assert child["parent"] == "rq-y1" and child["kind"] == "Biometric data" and child["linked_questions"]["paragraph"]
    assert all(x["query"] for x in child["linked_questions"]["paragraph"])
    assert len(importer.research_cases("walling")) == 13   # challenges have no subsections


def test_importer_loads_once_and_replaces_on_request():
    store = MemoryStore()
    store.create_project("p", "P", "alice")
    store.create_domain("p", "viz", "Viz", "alice")
    cases = importer.research_cases("yanez")
    assert importer.load(store, "p", "viz", cases) == (36, 0)
    assert importer.load(store, "p", "viz", cases) == (0, 36)
    assert importer.load(store, "p", "viz", cases, replace=True) == (36, 0)
    assert {q["question_set"] for q in store.domain_questions("p", "viz")} == {"research"}
