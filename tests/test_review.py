"""Per-item review of layer links and drafted questions. Offline; works in a temporary data dir and working dir."""
import hashlib
import json
import pytest
from fastapi.testclient import TestClient
from scientific_dss_kag.api import create_app
from scientific_dss_kag.settings import OpenAISettings

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PASSAGE = "Adaptive systems change the visualization to fit the user, which can improve accuracy for low-skill users in some tasks."


@pytest.fixture
def client(tmp_path, monkeypatch):
    data = tmp_path / "data"
    layer = data / "knowledge" / "dss"
    layer.mkdir(parents=True)
    (layer / "layer.json").write_text(json.dumps({"name": "dss", "title": "dss"}))
    (layer / "corpus.json").write_text(json.dumps({"synthetic": False, "sources": [
        {"id": "dk-t1", "title": "Test review", "text": PASSAGE, "origin": "t", "license": "t", "redistributable": False, "kind": "review"}], "evidence": [
        {"id": "ev-dk-t1-001", "source_id": "dk-t1", "source_hash": hashlib.sha256(PASSAGE.encode()).hexdigest(), "passage": PASSAGE, "start": 0, "end": len(PASSAGE),
         "concepts": ["Evidence", "Publication"], "review_status": "reviewed", "origin": "pdf_extract"}]}))
    (layer / "entities.json").write_text(json.dumps({"entities": [
        {"id": "urn:dss:publication:t1", "class": "Publication", "label": "Test review", "origin": "t", "attributes": {"kind": "review", "source": "dk-t1"}}]}))
    (layer / "links.json").write_text(json.dumps({"links": [
        {"evidence_id": "ev-dk-t1-001", "entity": "urn:dss:publication:t1", "status": "candidate"}]}))
    bench = tmp_path / "experiments" / "benchmarks"
    bench.mkdir(parents=True)
    (bench / "t.draft.json").write_text(json.dumps({"review": "dk-t1", "cases": [
        {"id": "y-1", "query": "Who benefits?", "rubric": "Low-skill users.", "expected_sources": ["dk-t1"], "capability": "factual"},
        {"id": "y-2", "query": "Other?", "rubric": "None.", "expected_sources": ["dk-t1"]}],
        "provenance": {"y-1": {"passage": "ev-dk-t1-001", "cited_not_held": ["X1"]}}}))
    monkeypatch.setenv("DSS_DATA_DIR", str(data))
    monkeypatch.chdir(tmp_path)
    return TestClient(create_app(OpenAISettings(enabled=False, api_key=""), domain="groundwater-subsidence", admin_token=TOKEN), base_url="http://127.0.0.1:8091")


def decide(client, decision, reviewer="tester"):
    return client.post("/review/links", headers=AUTH, json={"evidence_id": "ev-dk-t1-001", "entity": "urn:dss:publication:t1", "decision": decision, "reviewer": reviewer})


def test_review_is_local_only_and_needs_no_token(client):
    assert client.get("/review/links").status_code == 200  # loopback, no Authorization header
    assert client.get("/review/questions").status_code == 200
    remote = TestClient(create_app(OpenAISettings(enabled=False, api_key=""), domain="groundwater-subsidence", admin_token=TOKEN), base_url="http://example.org")
    assert remote.get("/review/links").status_code == 403 and remote.get("/review").status_code == 403


def test_pages_served(client):
    assert "Review links" in client.get("/review").text
    assert client.get("/review.js").status_code == 200


def test_links_listed_with_passage(client):
    data = client.get("/review/links", headers=AUTH).json()
    assert data["counts"] == {"reviewed": 0, "candidate": 1}
    item = data["items"][0]
    assert item["passage"] == PASSAGE and item["links"][0]["label"] == "Test review"


def test_accept_then_reset_link(client, tmp_path):
    assert decide(client, "accept").status_code == 200
    link = json.loads((tmp_path / "data/knowledge/dss/links.json").read_text())["links"][0]
    assert link["status"] == "reviewed" and link["reviewer"] == "tester"
    decide(client, "reset")
    assert json.loads((tmp_path / "data/knowledge/dss/links.json").read_text())["links"][0]["status"] == "candidate"


def test_reject_removes_and_logs(client, tmp_path):
    assert decide(client, "reject").status_code == 200
    assert json.loads((tmp_path / "data/knowledge/dss/links.json").read_text())["links"] == []
    log = json.loads((tmp_path / "data/knowledge/dss/links.rejected.json").read_text())["rejected"]
    assert log[0]["entity"] == "urn:dss:publication:t1" and log[0]["reviewer"] == "tester"


def test_accept_needs_valid_reviewer(client):
    assert decide(client, "accept", reviewer="").status_code == 422
    assert decide(client, "accept", reviewer="Will Mobley!").status_code == 422
    assert client.post("/review/links", headers=AUTH, json={"evidence_id": "nope", "entity": "x", "decision": "reset"}).status_code == 404


def test_questions_show_source_passage(client):
    cases = client.get("/review/questions/t.draft.json", headers=AUTH).json()["cases"]
    assert cases[0]["passages"][0]["text"] == PASSAGE and cases[0]["passages"][0]["role"] == "drafted from" and cases[0]["cited_not_held"] == ["X1"]
    # no provenance for y-2, so no "drafted from" passage; its gold paper's best-matching passage is shown instead (2026-11-18)
    assert [p["role"] for p in cases[1]["passages"]] == ["best match in a gold paper"] and cases[1]["passages"][0]["source_title"] == "Test review"
    assert cases[1]["decision"] is None


def test_questions_without_provenance_show_gold_evidence(client, tmp_path):
    (tmp_path / "experiments/benchmarks/g.draft.json").write_text(json.dumps({"cases": [
        {"id": "g-1", "query": "q", "rubric": "r", "expected_ids": ["ev-dk-t1-001"], "limiting_ids": ["ev-dk-missing"]}]}))
    passages = client.get("/review/questions/g.draft.json", headers=AUTH).json()["cases"][0]["passages"]
    assert [(p["id"], p["role"]) for p in passages] == [("ev-dk-t1-001", "expected evidence"), ("ev-dk-missing", "limiting")]
    assert passages[0]["text"] == PASSAGE and passages[1]["text"] == ""


def test_question_decisions_edit_and_export(client, tmp_path):
    url = "/review/questions/t.draft.json"
    assert client.post(url, headers=AUTH, json={"id": "y-1", "decision": "accept", "reviewer": "tester", "query": "Who gains accuracy?", "rubric": "Low-skill users."}).status_code == 200
    assert client.post(url, headers=AUTH, json={"id": "y-2", "decision": "reject", "reviewer": "tester"}).status_code == 200
    draft_before = (tmp_path / "experiments/benchmarks/t.draft.json").read_text()
    out = client.post(url + "/export", headers=AUTH).json()
    assert out == {"exported": "t.json", "accepted": 1, "rejected": 1, "held": 0, "undecided": 0}
    exported = json.loads((tmp_path / "experiments/benchmarks/t.json").read_text())["cases"]
    assert [c["id"] for c in exported] == ["y-1"] and exported[0]["query"] == "Who gains accuracy?" and exported[0]["rubric"] == "Low-skill users."
    # hold: kept out of the exported cases but listed with its reason, so results files can show the exclusion
    assert client.post(url, headers=AUTH, json={"id": "y-2", "decision": "hold", "reviewer": "tester", "reason": "gold not supported by held text"}).status_code == 200
    out = client.post(url + "/export", headers=AUTH).json()
    assert out["held"] == 1 and out["rejected"] == 0
    doc = json.loads((tmp_path / "experiments/benchmarks/t.json").read_text())
    assert [c["id"] for c in doc["cases"]] == ["y-1"] and doc["held_out"][0]["id"] == "y-2" and doc["held_out"][0]["reason"] == "gold not supported by held text"
    assert client.post(url, headers=AUTH, json={"id": "y-2", "decision": "park", "reviewer": "tester"}).status_code == 422
    assert (tmp_path / "experiments/benchmarks/t.draft.json").read_text() == draft_before


def test_export_needs_an_accepted_question(client):
    assert client.post("/review/questions/t.draft.json/export", headers=AUTH).status_code == 422


def test_draft_name_cannot_escape(client):
    assert client.get("/review/questions/..%2Fsecret.draft.json", headers=AUTH).status_code in (404, 422)
    assert client.get("/review/questions/passwd", headers=AUTH).status_code == 422


def test_paper_level_questions_show_best_matching_passages_with_titles(client, tmp_path):
    # a second paper with two passages: the one about distraction should be the best match for a question about distraction
    layer = tmp_path / "data" / "knowledge" / "dss"
    corpus = json.loads((layer / "corpus.json").read_text())
    a, b = "The study found that highlighting distracted half of the participants from their task.", "Participants were recruited from an undergraduate course and paid ten dollars."
    corpus["sources"].append({"id": "dk-p1", "title": "Highlighting experiment", "text": a + "\n\n" + b, "origin": "t", "license": "t", "redistributable": False, "kind": "primary"})
    for n, text in enumerate((a, b), 1):
        corpus["evidence"].append({"id": f"ev-dk-p1-00{n}", "source_id": "dk-p1", "source_hash": hashlib.sha256((a + "\n\n" + b).encode()).hexdigest(), "passage": text,
                                   "start": 0, "end": len(text), "concepts": ["Evidence"], "review_status": "reviewed", "origin": "pdf_extract"})
    (layer / "corpus.json").write_text(json.dumps(corpus))
    draft = {"review": "dk-t1", "cases": [{"id": "s1", "query": "Did highlighting distract participants?", "context": ["Finding"], "expected_sources": ["dk-p1"], "layers": ["dss"]}],
             "provenance": {"s1": {"passage": "ev-dk-t1-001", "cited_keys": [], "cited_held": ["dk-p1"], "cited_not_held": ["X99"]}}}
    (tmp_path / "experiments" / "benchmarks" / "s.draft.json").write_text(json.dumps(draft))
    data = client.get("/review/questions/s.draft.json").json()
    assert data["review"] == "dk-t1" and data["review_title"] == "Test review"
    passages = data["cases"][0]["passages"]
    assert passages[0]["role"] == "drafted from" and passages[0]["source_title"] == "Test review"
    matched = [p for p in passages if p["role"] == "best match in a gold paper"]
    assert [p["id"] for p in matched] == ["ev-dk-p1-001", "ev-dk-p1-002"] and all(p["source_title"] == "Highlighting experiment" for p in matched)
    assert data["cases"][0]["cited_not_held"] == ["X99"]


def test_draft_layer_is_the_one_the_cases_search():
    from scientific_dss_kag.review import _draft_layer
    assert _draft_layer({"cases": [{"layers": ["edss", "domain"]}]}) == "edss"
    assert _draft_layer({"cases": [{"layers": ["domain"]}]}) == "dss"
    assert _draft_layer({}) == "dss"


def test_model_check_verdicts_shown_and_flag_filter_data(client, tmp_path):
    draft = {"review": "dk-t1", "cases": [{"id": "v1", "query": "Did highlighting distract participants?", "context": ["Finding"], "expected_sources": ["dk-t1"], "layers": ["dss"]}],
             "provenance": {"v1": {"passage": "ev-dk-t1-001", "cited_keys": [], "cited_held": ["dk-t1"], "cited_not_held": [],
                                   "verification": {"dk-t1": {"verdict": "not_supported", "supporting_passages": [], "reason": "The paper is about something else."}}}},
             "verification": {"model": "test-model"}}
    (tmp_path / "experiments" / "benchmarks" / "v.draft.json").write_text(json.dumps(draft))
    data = client.get("/review/questions/v.draft.json").json()
    case = data["cases"][0]
    assert case["expected_sources"][0]["verdict"] == "not_supported" and case["expected_sources"][0]["reason"].startswith("The paper")
    assert case["flag"] == "no gold paper supported" and data["verification"]["model"] == "test-model"
    draft["provenance"]["v1"]["verification"]["dk-t1"] = {"verdict": "supported", "supporting_passages": ["ev-dk-t1-001"], "reason": "States it."}
    del draft["provenance"]["v1"]["passage"]  # otherwise the same passage is already shown as "drafted from"
    (tmp_path / "experiments" / "benchmarks" / "v.draft.json").write_text(json.dumps(draft))
    case = client.get("/review/questions/v.draft.json").json()["cases"][0]
    assert case["flag"] is None and case["passages"][0]["role"] == "supports the answer (model check)" and case["passages"][0]["id"] == "ev-dk-t1-001"


def test_citation_marks_resolve_keys_against_the_manifest_and_flag_gold():
    from scientific_dss_kag.review import citation_marks
    index = {"SLC*20": {"source_id": "dk-ref-slc20", "title": "Time series"}, "OYC15": {"source_id": "dk-ref-oyc15", "title": "Locus of control"},
             "Arnott2005": {"source_id": "dk-arnott2005", "title": "DSS review"}}
    text = ("Ottley et al. [OYC15] found a correlation. Sheidin et al. [SLC∗20] found more [ZZZ99, OYC15]. "
            "Earlier work (Arnott, 2005; Lee and Kim, 2009) and Arnott (2005) agree; Arnott 20051 is not a year.")
    marks = citation_marks(text, index, gold={"dk-ref-slc20"})
    got = [(text[m["start"]:m["end"]], m["key"], m["source_id"], m["gold"]) for m in marks]
    assert got == [("OYC15", "OYC15", "dk-ref-oyc15", False), ("SLC∗20", "SLC*20", "dk-ref-slc20", True), ("ZZZ99", "ZZZ99", None, False),
                   ("OYC15", "OYC15", "dk-ref-oyc15", False), ("Arnott, 2005", "Arnott2005", "dk-arnott2005", False), ("Arnott (2005", "Arnott2005", "dk-arnott2005", False)]
    assert all(a["end"] <= b["start"] for a, b in zip(marks, marks[1:]))  # non-overlapping, in order


def test_questions_carry_citation_marks_and_gold_keys(client, tmp_path):
    layer = tmp_path / "data" / "knowledge" / "dss"
    (layer / "manifest.json").write_text(json.dumps({"sources": [{"key": "t1", "cited_as": "[TR24]", "title": "Test review"}]}))
    corpus = json.loads((layer / "corpus.json").read_text())
    text = PASSAGE + " As shown in [TR24, NH01]."
    corpus["sources"][0]["text"] = text
    corpus["evidence"][0].update(passage=text, end=len(text), source_hash=hashlib.sha256(text.encode()).hexdigest())
    (layer / "corpus.json").write_text(json.dumps(corpus))
    case = client.get("/review/questions/t.draft.json", headers=AUTH).json()["cases"][0]
    assert case["expected_sources"][0]["cited_as"] == "TR24"
    marks = case["passages"][0]["citations"]
    assert [(m["key"], m["source_id"], m["gold"]) for m in marks] == [("TR24", "dk-t1", True), ("NH01", None, False)]
    assert text[marks[0]["start"]:marks[0]["end"]] == "TR24"
