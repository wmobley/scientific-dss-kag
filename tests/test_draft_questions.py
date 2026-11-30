"""Citation parsing of scripts/draft_questions_from_review.py (no model calls)."""
import importlib.util, json, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("draft_questions", Path(__file__).resolve().parents[1] / "scripts/draft_questions_from_review.py")
draft = importlib.util.module_from_spec(spec); sys.modules["draft_questions"] = draft; spec.loader.exec_module(draft)


def test_bracket_keys_split_groups_and_normalize_the_star():
    assert draft.bracket_keys("as shown [ABC19, DEF∗20] and later [GHI21a].") == {"ABC19", "DEF*20", "GHI21a"}


def test_author_year_keys_resolve_parenthetical_and_narrative_forms(tmp_path):
    refs = [{"key": "McIntosh2011", "year": 2011}, {"key": "Lee2009a", "year": 2009}, {"key": "Lee2009b", "year": 2009},
            {"key": "Delden2011", "year": 2011}, {"key": "Smith2020", "year": 2020}]
    path = tmp_path / "refs.json"; path.write_text(json.dumps(refs))
    index = draft.reference_index(str(path))
    text = ("Uptake is low (e.g. McIntosh et al., 2011; Lee and Kim, 2009b; van Delden et al., 2011) and Smith (2020) agrees, "
            "while funding ended in 2016 (CRDPJ/509167-2017).")
    assert draft.author_year_keys(text, index) == {"McIntosh2011", "Lee2009b", "Delden2011", "Smith2020"}
    assert draft.author_year_keys("Lee et al., 2009 report it", index) == set()  # no parentheses: not a citation group


def test_citing_groups_split_held_papers_by_sentence():
    held = {"ABC19": "dk-ref-abc19", "DEF20": "dk-ref-def20", "GHI21": "dk-ref-ghi21"}
    passage = ("Adaptive highlighting helps novices [ABC19, XYZ18]. It can also distract experts [DEF20]. "
               "Both results were replicated [ABC19, GHI21].")
    groups = draft.citing_groups(passage, held)
    assert [(g[0][:20], g[1]) for g in groups] == [("Adaptive highlightin", ["dk-ref-abc19"]), ("It can also distract", ["dk-ref-def20"]), ("Both results were re", ["dk-ref-ghi21"])]


def test_citing_groups_author_year():
    refs = {("mcintosh", 2011): ["McIntosh2011"], ("poch", 2017): ["Poch2017"]}
    held = {"McIntosh2011": "dk-ref-mcintosh2011", "Poch2017": "dk-ref-poch2017"}
    passage = "Many EDSSs never reach users (McIntosh et al., 2011; Poch et al., 2017). Funding is one cause (Smith, 2001)."
    assert draft.citing_groups(passage, held, refs) == [("Many EDSSs never reach users (McIntosh et al., 2011; Poch et al., 2017).", ["dk-ref-mcintosh2011", "dk-ref-poch2017"])]


def test_skipped_passages_keep_accepted_unflagged_only(tmp_path):
    v1 = tmp_path / "x.draft.json"
    v1.write_text(json.dumps({"cases": [{"id": "a", "expected_sources": ["dk-p"]}, {"id": "b", "expected_sources": ["dk-p"]}, {"id": "c", "expected_sources": ["dk-p"]}],
                              "provenance": {"a": {"passage": "ev-1"}, "b": {"passage": "ev-2", "verification": {"dk-p": {"verdict": "not_supported"}}}, "c": {"passage": "ev-3"}}}))
    (tmp_path / "x.decisions.json").write_text(json.dumps({"decisions": {"a": {"decision": "accept"}, "b": {"decision": "accept"}, "c": {"decision": "reject"}}}))
    assert draft.skipped_passages(v1) == {"ev-1"}  # b is accepted but flagged, c rejected
