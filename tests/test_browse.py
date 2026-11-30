"""Read-only corpus and ontology views. Offline; they read only bundled files."""
import pytest
from fastapi.testclient import TestClient
from scientific_dss_kag.api import create_app
from scientific_dss_kag.domain import available_domains
from scientific_dss_kag.settings import OpenAISettings


def client(domain):
    return TestClient(create_app(OpenAISettings(enabled=False, api_key=""), domain=domain, store=None))


@pytest.mark.parametrize("domain", available_domains())
def test_library_lists_every_passage_and_marks_candidates_as_not_in_retrieval(domain):
    body = client(domain).get("/corpus").json()
    passages = [p for s in body["sources"] for p in s["passages"]]
    assert body["domain"] == domain and body["synthetic"] is True and len(body["corpus_hash"]) == 64
    assert {p["review_status"] for p in passages} == {"reviewed", "candidate"}
    assert all(p["in_retrieval"] == (p["review_status"] == "reviewed") for p in passages)
    assert all(s["reviewed"] + s["candidate"] == len(s["passages"]) for s in body["sources"])
    assert "excluded from retrieval" in body["note"]


def test_source_detail_returns_stored_text_and_unknown_id_is_404():
    api = client("groundwater-subsidence")
    detail = api.get("/corpus/gw-drawdown").json()
    assert detail["title"].startswith("Drawdown") and "preconsolidation" in detail["text"] and detail["passages"]
    assert api.get("/corpus/nope").json()["detail"]["code"] == "source_not_found"
    for bad in ("..%2F..%2Fetc%2Fpasswd", "x" * 300):  # a source ID is only ever compared to stored IDs, never used as a path
        assert api.get(f"/corpus/{bad}").status_code == 404


def test_ontology_view_has_classes_and_relations_from_the_bundled_file():
    body = client("groundwater-subsidence").get("/ontology").json()
    classes = {c["id"] for c in body["classes"]}
    assert {"DecisionProblem", "ScientificVariable", "Evidence"} <= classes and body["version"] == "0.2.0"
    requires = next(r for r in body["relations"] if r["id"] == "requiresVariable")
    assert (requires["domain"], requires["range"]) == ("ComputationalModel", "ScientificVariable")
