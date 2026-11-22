"""GET /guidance and the CLI: matching, ranking, chain assembly. Offline; synthetic."""
import json
import pytest
from scientific_dss_kag.guidance import guidance, match_condition
from scientific_dss_kag.retrieval import Retriever

OPT, ENGAGE, LIMIT = "urn:dss:guidance:optional-highlighting", "urn:dss:guidance:engage-stakeholders", "urn:dss:guidance:limit-objectives"


def labels(result):
    return [i["guidance"]["id"] for i in result["items"]]


def test_match_semantics_absent_attribute_matches_and_omitted_parameter_is_not_checked():
    cond = {"attributes": {"phase": "EvaluationChoice", "classes": ["Alternative"], "component": "Trade-off plot"}}
    assert match_condition(cond, "EvaluationChoice", "Alternative", "trade-off") == 3
    assert match_condition(cond, None, "Alternative", None) == 1
    assert match_condition(cond, "Identification", None, None) is None
    assert match_condition(cond, None, "Dataset", None) is None
    assert match_condition(cond, None, None, "legend") is None
    assert match_condition({"attributes": {}}, "Identification", "Dataset", "legend") == 0
    assert match_condition(None, None, None, None) == 0


def test_phase_and_class_queries_return_the_applicable_guidance_ranked(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    evaluation = guidance(r, phase="EvaluationChoice", klass="Alternative")
    assert labels(evaluation) == [OPT, LIMIT]  # OPT matches phase and class explicitly (2), LIMIT only the phase (1)
    assert [i["matched_parameters"] for i in evaluation["items"]] == [2, 1]
    identification = guidance(r, phase="Identification")
    assert labels(identification) == [ENGAGE]
    everything = guidance(r)
    assert set(labels(everything)) == {OPT, ENGAGE, LIMIT} and everything["count"] == 3
    assert everything["layers"] == ["domain", "dss"] and everything["query"]["phase"] is None
    component = guidance(r, component="TRADE-OFF")
    assert labels(component)[0] == OPT and [i["matched_parameters"] for i in component["items"]] == [1, 0, 0]  # absent attribute matches anything
    assert labels(guidance(r, phase="Development")) == []


def test_chain_requirements_targets_and_passages_are_assembled(dss_layer):
    dss_layer()
    item = guidance(Retriever(domain="groundwater-subsidence"), phase="EvaluationChoice", klass="Alternative")["items"][0]
    assert item["guidance"]["attributes"] == {"topic": "presentation"} and item["guidance"]["layer"] == "dss"
    assert [c["attributes"]["phase"] for c in item["conditions"]] == ["EvaluationChoice"]
    assert [q["id"] for q in item["requirements"]] == ["urn:dss:requirement:highlight-toggle"]
    assert [g["id"] for g in item["guides"]] == ["urn:dss:artifact:trade-off-plot"]
    chain = {c["id"]: [e["relation"] for e in c["path"]] for c in item["chain"]}
    assert chain == {"urn:dss:claim:highlighting-helps": ["justifies"],
                     "urn:dss:finding:highlighting-distracts": ["justifies", "contradicts"],
                     "urn:dss:publication:primary-1": ["justifies", "contradicts", "reports"],
                     "urn:dss:publication:review-1": ["justifies", "contradicts", "reports", "cites"]}
    # reviewed links on the guidance and its chain; the candidate link to the primary publication is ignored
    assert [(p["evidence_id"], p["entity"]) for p in item["passages"]] == [
        ("ev-dk-primary-1-001", "urn:dss:finding:highlighting-distracts"),
        ("ev-dk-review-1-001", OPT), ("ev-dk-review-1-001", "urn:dss:publication:review-1")]
    assert item["reviewed_links"] == 3 and all(p["layer"] == "dss" for p in item["passages"])


def test_candidate_passages_do_not_count_and_the_same_guidance_shows_under_both_domains(dss_layer):
    dss_layer()
    for domain in ("groundwater-subsidence", "vector-borne-disease"):
        item = next(i for i in guidance(Retriever(domain=domain), phase="EvaluationChoice")["items"] if i["guidance"]["id"] == LIMIT)
        assert item["passages"] == [] and item["reviewed_links"] == 0  # its only passage is a candidate


def test_bad_parameters_are_rejected_and_k_caps(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    with pytest.raises(ValueError, match="phase must be"):
        guidance(r, phase="Deployment")
    with pytest.raises(ValueError, match="class must be"):
        guidance(r, klass="Spaceship")
    with pytest.raises(ValueError, match="component"):
        guidance(r, component="  ")
    with pytest.raises(ValueError, match="unknown knowledge layer"):
        guidance(r, layers=["nope"])
    assert len(guidance(r, k=1)["items"]) == 1 and guidance(r, k=1)["count"] == 3


def test_route_and_cli(dss_layer, monkeypatch, capsys):
    import sys
    from fastapi.testclient import TestClient
    from scientific_dss_kag import cli
    from scientific_dss_kag.api import create_app
    dss_layer()
    client = TestClient(create_app(domain="groundwater-subsidence"), base_url="http://127.0.0.1")
    body = client.get("/guidance", params={"phase": "EvaluationChoice", "class": "Alternative", "k": 5}).json()
    assert labels(body) == [OPT, LIMIT] and body["query"]["class"] == "Alternative"
    assert client.get("/guidance", params={"phase": "Deployment"}).status_code == 422
    assert client.get("/guidance", params={"class": "Spaceship"}).status_code == 422
    assert client.get("/guidance", params={"layers": "dss"}).json()["layers"] == ["dss"]
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "guidance", "--domain", "groundwater-subsidence", "--phase", "Identification"])
    cli.main()
    out = json.loads(capsys.readouterr().out)
    assert labels(out) == [ENGAGE]
