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
