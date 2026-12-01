"""scripts/fetch_paper_metadata.py: OpenAlex work records -> venue and countries on the cards (no network)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fetch_paper_metadata", ROOT / "scripts" / "fetch_paper_metadata.py")
meta = importlib.util.module_from_spec(spec)
spec.loader.exec_module(meta)

WORK = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1145/ABC.1",
        "primary_location": {"source": {"display_name": "Proceedings of the  CHI Conference"}},
        "authorships": [
            {"author_position": "middle", "institutions": [{"country_code": "us"}], "countries": ["US"]},
            {"author_position": "first", "institutions": [{"country_code": None}, {"country_code": "CA"}], "countries": ["CA"]},
            {"author_position": "last", "institutions": [], "countries": []}]}


def test_work_metadata_reads_venue_and_countries():
    out = meta.work_metadata(WORK)
    assert out == {"venue": "Proceedings of the CHI Conference", "countries": ["US", "CA"], "first_author_country": "CA",
                   "work_id": "https://openalex.org/W1"}
    assert meta.work_metadata({"authorships": []}) == {"venue": None, "countries": [], "first_author_country": None, "work_id": None}


def test_apply_matches_by_normalized_doi_and_keeps_existing_metadata():
    cards = [{"source_id": "a"}, {"source_id": "b"}, {"source_id": "c", "metadata_origin": {"source": "openalex"}, "venue": "Kept"}]
    sources = {"a": {"doi": "10.1145/abc.1"}, "b": {"doi": "10.1/missing"}, "c": {"doi": "10.1145/abc.1"}}
    counts = meta.apply(cards, sources, {meta.norm_doi(WORK["doi"]): WORK}, "now")
    assert cards[0]["venue"] == "Proceedings of the CHI Conference" and cards[0]["metadata_origin"]["work_id"] == "https://openalex.org/W1"
    assert "venue" not in cards[1] and cards[2]["venue"] == "Kept"
    assert counts["written"] == 1 and counts["not_found"] == 1 and counts["kept"] == 1


def test_near_duplicate_venues():
    groups = meta.near_duplicate_venues(["CHI 2019", "CHI 2020", "IEEE VIS", "Proceedings of IUI", None])
    assert groups == [["CHI 2019", "CHI 2020"]]
    assert meta.norm_doi("https://dx.doi.org/10.1/X") == "10.1/x" and meta.norm_doi("doi:10.2/Y") == "10.2/y" and meta.norm_doi("") is None
