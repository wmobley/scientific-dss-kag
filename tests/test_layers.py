"""The shared knowledge layer: loading beside a domain, opt-in querying, hashes, and the layer rules. Offline; synthetic."""
import pytest
from scientific_dss_kag.domain import available_layers, builtin_layers, load_layer, layers_for_domain
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.retrieval import Retriever


def ask(retriever, query, **kw):
    return retriever.retrieve(RetrievalRequest(query=query, k=20, **kw))


def ids(result):
    return [r["evidence"]["id"] for r in result["results"]]


def test_builtin_dss_layer_is_discovered_and_loads_empty_by_default():
    assert "dss" in builtin_layers() and "dss" in available_layers()
    doc = load_layer("dss")
    assert doc["name"] == "dss" and doc["parts"][0]["location"] == "builtin"
    r = Retriever(domain="groundwater-subsidence")
    assert list(r.layers) == ["dss"] and set(r.layer_hashes) == {"dss"}
    assert r.corpus_hash == Retriever(domain="groundwater-subsidence", layers=()).corpus_hash  # the domain hash ignores layers


def test_user_local_part_extends_the_builtin_layer(dss_layer):
    dss_layer()
    doc = load_layer("dss")
    assert [p["location"] for p in doc["parts"]] == ["builtin", "user"] and len(doc["corpus"]["sources"]) == 4
    assert doc["title"] == "Generalized DSS knowledge: presentation, decision-analytic methodology, process"  # the built-in title wins
    r = Retriever(domain="groundwater-subsidence")
    unit = r.layers["dss"]
    assert len(unit.evidence) == 4 and len(unit.graph.entities) == 14 and all(e["layer"] == "dss" for e in unit.graph.entities.values())
    assert r.layer_of("ev-dk-review-1-001") == "dss" and r.layer_of("ev-gw-modflow") == "domain"


def test_domain_queries_are_unchanged_unless_the_layer_is_requested(dss_layer):
    dss_layer()
    with_layer = Retriever(domain="groundwater-subsidence")
    without = Retriever(domain="groundwater-subsidence", layers=())
    for mode in ("lexical", "hybrid"):
        a, b = ask(with_layer, "highlighting participants", mode=mode), ask(without, "highlighting participants", mode=mode)
        assert ids(a) == ids(b) and a["layers"] == ["domain"] and a["layer_hashes"] == {}
        assert all(r["layer"] == "domain" for r in a["results"])
    both = ask(with_layer, "highlighting participants", mode="hybrid", layers=["dss", "domain"])
    assert {"ev-dk-review-1-001", "ev-dk-primary-1-001"} <= set(ids(both)) and "ev-dk-moo-1-001" not in ids(both)  # candidate stays out
    assert both["layers"] == ["dss", "domain"] and set(both["layer_hashes"]) == {"dss"}
    by_id = {r["evidence"]["id"]: r for r in both["results"]}
    assert by_id["ev-dk-review-1-001"]["layer"] == "dss" and by_id["ev-dk-review-1-001"]["source"]["id"] == "dk-review-1"
    only_layer = ask(with_layer, "highlighting participants", mode="hybrid", layers=["dss"])
    assert set(ids(only_layer)) <= {"ev-dk-review-1-001", "ev-dk-primary-1-001", "ev-dk-usgs-dss-001"}


def test_ontology_mode_can_use_layer_entities_and_links(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    result = ask(r, "What does the review say about multi-objective optimization?", mode="ontology", expand="relations", expand_depth=2, layers=["dss", "domain"])
    assert [s["id"] for s in result["seeds"]] == ["urn:dss:method:moo"] and result["results"] == []  # the MOO passage is a candidate: nothing eligible
    result = ask(r, "optional highlighting", mode="ontology", context=["Guidance"], layers=["dss"])
    assert set(ids(result)) == {"ev-dk-review-1-001", "ev-dk-usgs-dss-001"}


def test_remote_backends_refuse_layers_and_unknown_layers_are_rejected(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    with pytest.raises(ValueError, match="layers_unsupported_for_backend"):
        ask(r, "x", mode="hybrid", backend="openai", layers=["dss", "domain"])
    with pytest.raises(ValueError, match="unknown knowledge layer"):
        ask(r, "x", layers=["nope"])
    with pytest.raises(ValueError):
        RetrievalRequest(query="x", layers=["Bad Name"])
    assert RetrievalRequest(query="x", layers=["dss", "dss", "domain"]).layers == ["dss", "domain"]


def test_layer_hash_changes_with_layer_content_while_the_domain_hash_does_not(dss_layer):
    dss_layer()
    before = Retriever(domain="groundwater-subsidence")
    def edit(files):
        files["corpus"]["sources"][2]["title"] = "renamed"
    dss_layer(edit)
    after = Retriever(domain="groundwater-subsidence")
    assert before.layer_hashes["dss"] != after.layer_hashes["dss"] and before.corpus_hash == after.corpus_hash


@pytest.mark.parametrize("mutate,message", [
    (lambda f: f["corpus"]["sources"].append({"id": "gw-modflow", "title": "x", "text": "x"}), "source IDs must start with 'dk-'"),
    (lambda f: f["corpus"]["evidence"][0].update(id="ev-gw-rogue"), "evidence IDs must start with 'ev-dk-'"),
    (lambda f: f["entities"]["entities"][0].update(id="urn:example:model:modflow6"), "entity IDs must start with 'urn:dss:'"),
    (lambda f: f["entities"]["edges"].append({"from": "urn:dss:guidance:limit-objectives", "relation": "guides", "to": "urn:example:model:modflow6"}), "unknown entity"),
    (lambda f: f["links"]["links"].append({"evidence_id": "ev-gw-modflow", "entity": "urn:dss:guidance:limit-objectives", "status": "candidate"}), "unknown evidence"),
    (lambda f: f["layer"].update(name="other"), "layer.json names"),
])
def test_layer_records_must_carry_prefixes_and_stay_inside_the_layer(dss_layer, mutate, message):
    dss_layer(mutate)
    with pytest.raises(ValueError, match=message):
        Retriever(domain="groundwater-subsidence")


def test_domain_json_may_declare_its_layers(pilot, dss_layer):
    dss_layer()
    import json
    from pathlib import Path
    import os
    name = pilot()
    assert layers_for_domain(name) == ("dss",)
    path = Path(os.environ["DSS_DATA_DIR"]) / "domains" / name / "domain.json"
    doc = json.loads(path.read_text()); doc["layers"] = []; path.write_text(json.dumps(doc))
    assert layers_for_domain(name) == () and Retriever(domain=name).layers == {}
    doc["layers"] = ["nope"]; path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="Unknown knowledge layer"):
        Retriever(domain=name)


def test_existing_benchmark_and_evaluation_are_unchanged_with_the_layer_loaded(dss_layer):
    from scientific_dss_kag.evaluation import evaluate
    dss_layer()
    a = evaluate(Retriever(domain="groundwater-subsidence"), 3)
    b = evaluate(Retriever(domain="groundwater-subsidence", layers=()), 3)
    assert a["summary"] == b["summary"] and [r["retrieved_ids"] for r in a["rows"]] == [r["retrieved_ids"] for r in b["rows"]]


def test_api_exposes_layers_in_health_corpus_and_entities(dss_layer):
    from fastapi.testclient import TestClient
    from scientific_dss_kag.api import create_app
    dss_layer()
    client = TestClient(create_app(domain="groundwater-subsidence"), base_url="http://127.0.0.1")
    health = client.get("/health").json()
    assert health["layers"] == ["dss"] and set(health["layer_hashes"]) == {"dss"}
    corpus = client.get("/corpus").json()
    assert corpus["layer"] == "domain" and corpus["layers"][0]["name"] == "dss" and corpus["layers"][0]["sources"][0]["layer"] == "dss"
    entities = client.get("/entities").json()
    assert entities["layers"] == ["domain"] and all(e["layer"] == "domain" for e in entities["entities"])
    both = client.get("/entities", params={"layers": "domain,dss"}).json()
    assert {e["layer"] for e in both["entities"]} == {"domain", "dss"}
    assert client.get("/entities", params={"layers": "nope"}).status_code == 422
    retrieved = client.post("/retrieve", json={"query": "highlighting participants", "mode": "hybrid", "layers": ["dss", "domain"], "k": 5}).json()
    assert "ev-dk-review-1-001" in [r["evidence"]["id"] for r in retrieved["results"]]


def test_layer_balance_guarantees_each_layer_a_slot_only_when_asked(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    q = "highlighting participants distracting study"  # layer text dominates; the domain passages share almost no words
    plain = r.retrieve(RetrievalRequest(query=q, mode="hybrid", layers=["dss", "domain"], k=2))
    assert all(res["layer"] == "dss" for res in plain["results"]) and "layer_balance" not in plain
    balanced = r.retrieve(RetrievalRequest(query=q, mode="hybrid", layers=["dss", "domain"], k=2, layer_balance=True))
    layers_seen = [res["layer"] for res in balanced["results"]]
    assert sorted(layers_seen) == ["domain", "dss"] and balanced["method"].endswith("+layer-balance")
    assert balanced["results"][0]["evidence"]["id"] == plain["results"][0]["evidence"]["id"]  # the top passage keeps its place
    with pytest.raises(ValueError, match="layer_balance"):
        r.retrieve(RetrievalRequest(query=q, mode="hybrid", layers=["domain"], k=2, layer_balance=True))


def test_exclude_sources_removes_a_source_from_the_pool_and_unknown_sources_are_refused(dss_layer):
    # A question drawn from a review must be answered from the primaries it cites: the review itself can be left out of the
    # pool per request. The exclusion is echoed in the response, and a source with no reviewed passage is an error, never a no-op.
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    with_review = ids(ask(r, "highlighting", layers=["dss"]))
    assert "ev-dk-review-1-001" in with_review and "ev-dk-primary-1-001" in with_review
    res = ask(r, "highlighting", layers=["dss"], exclude_sources=["dk-review-1"])
    assert "ev-dk-review-1-001" not in ids(res) and "ev-dk-primary-1-001" in ids(res)
    assert res["exclude_sources"] == ["dk-review-1"]
    assert ask(r, "highlighting", layers=["dss"])["exclude_sources"] == []
    with pytest.raises(ValueError, match="exclude_sources"):
        ask(r, "highlighting", layers=["dss"], exclude_sources=["dk-moo-1"])  # only a candidate passage: nothing reviewed to exclude
    with pytest.raises(ValueError, match="exclude_sources"):
        ask(r, "highlighting", layers=["domain"], exclude_sources=["dk-review-1"])  # not in the searched layers


def test_a_publication_with_a_source_bridges_the_graph_to_the_whole_paper(dss_layer):
    # The primary's Publication entity carries its corpus source; only one of its passages has a (candidate) link.
    def mutate(files):
        pub = next(e for e in files["entities"]["entities"] if e["id"] == "urn:dss:publication:primary-1")
        pub["attributes"]["source"] = "dk-primary-1"
        pub["aliases"] = ["the highlighting experiment"]
    dss_layer(mutate)
    r = Retriever(domain="groundwater-subsidence")
    result = ask(r, "What did the highlighting experiment find?", mode="ontology", expand="relations", expand_depth=1, rank_links=True, layers=["dss"])
    primary = [x for x in result["results"] if x["evidence"]["source_id"] == "dk-primary-1"]
    assert primary and all(any(v["kind"] == "publication-source" and v["entity"] == "urn:dss:publication:primary-1" for v in x["via"]) for x in primary)
    reviewed_primary = [e for e in r.evidence_for(r.resolve_layers(["dss"])) if e.source_id == "dk-primary-1" and e.review_status == "reviewed"]
    assert {x["evidence"]["id"] for x in primary} == {e.id for e in reviewed_primary}  # every reviewed passage of the paper, not just the linked one
    # a passage directly linked to a seed entity still outranks a bridged one
    result = ask(r, "the highlighting experiment and highlighting distracts", mode="ontology", expand="relations", expand_depth=1, rank_links=True, layers=["dss"])
    kinds = [tuple(sorted({v["kind"] for v in x["via"]})) for x in result["results"]]
    assert any("entity-link" in k for k in kinds)


def test_publication_source_attribute_is_validated(dss_layer):
    def mutate(files):
        next(e for e in files["entities"]["entities"] if e["id"] == "urn:dss:publication:primary-1")["attributes"]["source"] = "Not A Source Id"
    dss_layer(mutate)
    with pytest.raises(ValueError, match="source must be a source id"):
        Retriever(domain="groundwater-subsidence").graph_for(["dss"])
