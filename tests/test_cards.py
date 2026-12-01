import importlib.util, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("draft_paper_cards", ROOT / "scripts" / "draft_paper_cards.py")
draft_cards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draft_cards)


class P:
    def __init__(self, i, text, start):
        self.id, self.passage, self.start = i, text, start


def test_select_passages_takes_opening_closing_and_section_headed_passages():
    passages = [P(f"ev-{i}", f"Body paragraph {i} about things.", i) for i in range(20)]
    passages[9] = P("ev-9", "Conclusions. The method worked.", 9)
    chosen = [p.id for p in draft_cards.select_passages(passages)]
    assert chosen[:6] == [f"ev-{i}" for i in range(6)] and "ev-9" in chosen and chosen[-6:] == [f"ev-{i}" for i in range(14, 20)]
    assert len(chosen) == 13
    assert len(draft_cards.select_passages(passages, max_chars=60)) == 2  # the character cap cuts the list


def test_parse_card_validates_against_shown_passages():
    shown = [P("ev-a", "x", 0), P("ev-b", "y", 1)]
    data = {"summary": "It studies  highlighting. It found gains.", "findings": [{"label": "Highlighting sped up novices.", "passages": [2, 7]}, {"label": "", "passages": [1]}, "junk"],
            "method_setting": "controlled experiment, 40 students, visualization", "keywords": ["highlighting", "novices", 3]}
    card = draft_cards.parse_card(data, shown)
    assert card["summary"] == "It studies highlighting. It found gains." and card["findings"] == [{"label": "Highlighting sped up novices.", "passage_ids": ["ev-b"]}]
    assert card["keywords"] == ["highlighting", "novices", "3"]
    assert draft_cards.parse_card({"summary": "s", "findings": []}, shown) is None and draft_cards.parse_card("no", shown) is None


def test_card_text_and_docs(tmp_path, monkeypatch):
    from scientific_dss_kag import cards
    monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path))
    layer_dir = tmp_path / "knowledge" / "dss"; layer_dir.mkdir(parents=True)
    (layer_dir / "cards.json").write_text(json.dumps({"layer": "dss", "cards": [
        {"source_id": "dk-p1", "title": "Paper one", "summary": "Studies  gaze.", "findings": [{"label": "Gaze predicts skill.", "passage_ids": ["ev-dk-p1-001"]}], "method_setting": "experiment", "keywords": ["gaze", "skill"], "review_status": "candidate"},
        {"source_id": "dk-p2", "title": "Rejected", "summary": "x", "findings": [], "keywords": [], "review_status": "rejected"}]}))
    loaded = cards.load_cards("dss")
    assert [c["source_id"] for c in loaded] == ["dk-p1"] and len(cards.load_cards("dss", include_rejected=True)) == 2
    docs = cards.card_docs(loaded)
    assert docs[0].id == "card-dk-p1" and docs[0].source_id == "dk-p1" and docs[0].passage == "Paper one Studies gaze. Gaze predicts skill. experiment gaze, skill"
    assert cards.load_cards("nope") == []


def test_findings_digest_is_labels_and_ids_only_in_the_given_order():
    from scientific_dss_kag.cards import findings_digest
    cards = [
        {"source_id": "p-a", "title": "Paper A", "summary": "SECRET SUMMARY", "findings": [{"label": f"finding {i}", "passage_ids": [f"ev-a-{i}"]} for i in range(8)]},
        {"source_id": "p-b", "title": "Paper B", "summary": "x", "findings": [{"label": "  only   one ", "passage_ids": ["ev-b-1"]}, {"label": ""}]},
        {"source_id": "p-c", "title": "Paper C", "findings": []},
    ]
    digest, index = findings_digest(cards, ["p-b", "p-missing", "p-a", "p-c"], per_paper=6)
    assert [d["paper"] for d in digest] == ["Paper B", "Paper A"]
    assert digest[0]["findings"] == [{"id": "p-b#f1", "finding": "only one"}] and len(digest[1]["findings"]) == 6
    assert "SECRET" not in str(digest) and index["p-a#f3"] == {"source_id": "p-a", "passage_ids": ["ev-a-2"]}
    assert len(findings_digest(cards, ["p-a", "p-b"], max_papers=1)[0]) == 1


# ---- paper descriptors (docs/design/2026-12-01-corpus-overview-and-quality-grades.md) ----

def test_descriptor_passages_reach_the_middle_of_a_long_paper():
    from scientific_dss_kag.cards import descriptor_passages
    passages = [P(f"ev-{i}", f"Body paragraph {i} " + "x" * 80, i) for i in range(60)]
    passages[30] = P("ev-30", "3. Methods. We recruited 40 participants.", 30)
    passages[35] = P("ev-35", "4.2 Results of the user study.", 35)
    chosen, cut = descriptor_passages(passages, max_chars=1500)
    ids = [p.id for p in chosen]
    assert ids[:3] == ["ev-0", "ev-1", "ev-2"] and "ev-30" in ids and "ev-35" in ids and cut is True
    assert ids == sorted(ids, key=lambda s: int(s.split("-")[1]))  # paper order
    middle = [int(s.split("-")[1]) for s in ids if s not in ("ev-30", "ev-35")][3:]
    assert min(middle) < 20 and max(middle) > 40  # the leftover room is spread over the paper, not only its start
    assert descriptor_passages(passages[:5])[1] is False  # a short paper is shown whole


def test_parse_design_and_quality_validate_the_reply():
    from scientific_dss_kag.cards import parse_design, parse_quality, QUALITY_ITEMS
    assert parse_design({"design": " Controlled   Experiment "}) == "controlled experiment"
    assert parse_design({"design": "randomized trial"}) is None and parse_design("junk") is None
    shown = [P("ev-a", "x", 0), P("ev-b", "y", 1)]
    good = {"quality": {k: {"grade": "yes", "passages": [2, 9, 2, True]} for k in QUALITY_ITEMS}}
    out = parse_quality(good, shown)
    assert set(out) == set(QUALITY_ITEMS) and out["aim"] == {"grade": "yes", "passages": ["ev-b"]}
    missing = {"quality": {k: {"grade": "yes"} for k in list(QUALITY_ITEMS)[:4]}}
    assert parse_quality(missing, shown) is None
    assert parse_quality({"quality": {**good["quality"], "aim": {"grade": "maybe"}}}, shown) is None


def test_descriptor_view_shows_drafted_fields_only_after_a_matching_check():
    from scientific_dss_kag.cards import descriptor_view, card_text
    origin = {"design": {"model": "Qwen3-32B", "prompt_sha256": "abc"}, "quality": {"model": "Qwen3-32B", "prompt_sha256": "q1"}}
    card = {"source_id": "p", "title": "T", "summary": "S", "venue": "IEEE TVCG", "countries": ["CA", "US"], "first_author_country": "CA",
            "design": "controlled experiment", "descriptors_origin": origin,
            "quality": {"aim": {"grade": "yes", "passages": ["ev-1", "ev-gone"]}, "bogus": {"grade": "yes"}}}
    base = {"venue": "IEEE TVCG", "countries": ["CA", "US"], "first_author_country": "CA"}
    assert descriptor_view(card, {}, {}) == base  # nothing checked: drafted fields left out
    checks = {"design": {"passed": True, "model": "Qwen3-32B", "prompt_sha256": "abc"},
              "quality": {"passed": True, "model": "Qwen3-32B", "prompt_sha256": "q1"}}
    view = descriptor_view(card, {}, checks, known_passages={"ev-1"})
    assert view["design"] == "controlled experiment" and view["quality"] == {"aim": {"grade": "yes", "passages": ["ev-1"]}}
    stale = {**checks, "design": {"passed": True, "model": "Qwen3-32B", "prompt_sha256": "older"}}
    assert "design" not in descriptor_view(card, {}, stale)  # re-drafted with a new prompt: hidden until re-checked
    assert "design" not in descriptor_view(card, {}, {**checks, "design": {**checks["design"], "passed": False}})
    assert descriptor_view({"source_id": "p"}, {"venue": "conference-paper"}, {})["venue"] is None  # a document type is not a venue
    assert descriptor_view({"source_id": "p"}, {"venue": "CHI"}, {})["venue"] == "CHI"
    plain = {k: card[k] for k in ("source_id", "title", "summary")}
    assert card_text(card) == card_text(plain)  # descriptors never change what the re-scorer reads
