"""Wildfire seeds: abstract rebuilding, the Marshall Fire exclusion, merging across queries, the query file."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("wildfire_seeds", ROOT / "scripts" / "wildfire_seeds.py")
seeds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seeds)


def work(wid, title, abstract_words=(), keywords=(), pdf=None):
    inverted = {}
    for pos, word in enumerate(abstract_words):
        inverted.setdefault(word, []).append(pos)
    return {"id": f"https://openalex.org/{wid}", "title": title, "publication_year": 2020, "type": "article",
            "abstract_inverted_index": inverted, "keywords": [{"display_name": k} for k in keywords],
            "open_access": {"is_oa": bool(pdf)}, "best_oa_location": {"pdf_url": pdf} if pdf else None}


def test_abstract_is_rebuilt_in_word_order():
    assert seeds.abstract_text({"fire": [1], "the": [0, 2], "end": [3]}) == "the fire the end"
    assert seeds.abstract_text(None) == ""


def test_a_paper_about_the_marshall_fire_is_excluded():
    assert seeds.marshall_status("Smoke after the Marshall Fire in Boulder County", "", []) == "excluded"
    assert seeds.marshall_status("Homes lost", "The 2021 Marshall fire destroyed homes", []) == "excluded"


def test_another_marshall_fire_is_only_flagged_and_other_papers_pass():
    assert seeds.marshall_status("The Marshall Fire of 1890 in Texas", "", []) == "borderline"
    assert seeds.marshall_status("Debris removal after the Camp Fire", "Butte County, 2018", []) is None
    assert seeds.marshall_status("Fire Marshall inspections", "", []) is None  # not "Marshall Fire"


def test_merge_deduplicates_and_keeps_every_query_that_found_a_paper():
    a = work("W1", "Debris removal costs", ["debris", "removal"], pdf="https://x/1.pdf")
    b = work("W2", "Insurance after wildfire", ["insurance"])
    merged = seeds.merge({"debris": [a, b], "insurance": [b]})
    assert set(merged) == {"W1", "W2"}
    assert merged["W2"]["found_by"] == [{"query": "debris", "rank": 2}, {"query": "insurance", "rank": 1}]
    assert merged["W1"]["pdf_url"] == "https://x/1.pdf" and merged["W1"]["is_oa"]
    report = seeds.summary(merged, 2)
    assert report["candidates"] == 2 and report["with_pdf_url"] == 1


def test_the_query_file_names_each_theme_once_and_starts_from_wildfire_terms():
    data = json.loads((ROOT / "experiments" / "wildfire" / "queries.json").read_text())
    ids = [q["id"] for q in data["queries"]]
    assert len(ids) == len(set(ids)) and 20 <= len(ids) <= 30
    for q in data["queries"]:
        assert q["query"].strip() and q["from"].strip() and q["phases"]


def test_papers_from_earlier_rounds_are_dropped_and_counted(tmp_path):
    earlier = tmp_path / "round1.json"
    earlier.write_text(json.dumps({"candidates": [{"openalex_id": "W1"}]}))
    merged = {"W1": {"openalex_id": "W1"}, "W2": {"openalex_id": "W2"}}
    assert seeds.drop_known(merged, [earlier]) == 1
    assert list(merged) == ["W2"]
    assert seeds.drop_known(merged, []) == 0
