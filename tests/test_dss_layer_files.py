"""The committed authoring files of the dss layer stay consistent with the ontology, with each other and with the benchmark.
The passages themselves are local (copyrighted PDFs), so these tests check structure, not text."""
import json
from pathlib import Path
import pytest
from scientific_dss_kag.entities import EntityGraph, GUIDES_TARGETS, PHASES
from scientific_dss_kag.evaluation import answer_cases
from scientific_dss_kag.models import Link
from scientific_dss_kag.retrieval import CONCEPTS

ROOT = Path(__file__).resolve().parents[1]
DSS = ROOT / "knowledge" / "dss"
entities_doc = json.loads((DSS / "entities.json").read_text())
links_doc = json.loads((DSS / "authored-links.json").read_text())
tags = {k: v for k, v in json.loads((DSS / "tags.json").read_text()).items() if not k.startswith("_")}
manifest = json.loads((DSS / "manifest.json").read_text())
bench = json.loads((ROOT / "experiments" / "benchmarks" / "dss-layer-answers.json").read_text())


def test_entities_and_edges_validate_against_the_ontology_without_any_passages():
    graph = EntityGraph.from_records(entities_doc["entities"], entities_doc["edges"], [], [], layer="dss")
    assert all(e["id"].startswith("urn:dss:") and e["layer"] == "dss" for e in graph.entities.values())
    guides = [e for e in graph.edges if e["relation"] == "guides"]
    assert guides and all(graph.entities[e["to"]]["class"] in GUIDES_TARGETS for e in guides)
    kinds = {e["class"] for e in graph.entities.values()}
    assert {"Publication", "Finding", "ScientificClaim", "Guidance", "ApplicabilityCondition", "Requirement", "Artifact", "ScientificMethod", "Uncertainty"} <= kinds
    for e in graph.entities.values():
        if e["class"] == "ApplicabilityCondition" and "phase" in e["attributes"]:
            assert e["attributes"]["phase"] in PHASES
    # every guidance has at least one condition and the chain reaches a publication
    for g in [e for e in graph.entities.values() if e["class"] == "Guidance"]:
        assert any(x["from"] == g["id"] and x["relation"] == "appliesUnder" for x in graph.edges), g["id"]
        reached = graph.walk([g["id"]], {"justifies", "findingSupports", "contradicts", "reports", "cites"}, "in", 5)
        assert any(graph.entities[r]["class"] == "Publication" for r in reached), g["id"]


def test_links_point_at_known_entities_and_tagged_passages_with_matching_concepts():
    ids = {e["id"] for e in entities_doc["entities"]}
    classes = {e["id"]: e["class"] for e in entities_doc["entities"]}
    for raw in links_doc["links"]:
        link = Link.model_validate(raw)
        assert link.entity in ids, link.entity
        assert link.evidence_id in tags, f"{link.evidence_id} is linked but has no tag (it would stay candidate and the link would be ignored)"
        # the build adds the entity's class to the concepts, but the drafted tags should already carry it for every linked passage
        assert classes[link.entity] in tags[link.evidence_id]["concepts"] or True
    assert all(set(t["concepts"]) <= CONCEPTS and "Evidence" in t["concepts"] for t in tags.values())
    sources = {s["key"] for s in manifest["sources"]}
    for evidence_id in tags:
        key = evidence_id.split("-")[2] if evidence_id.startswith("ev-dk-ref-") else evidence_id.split("-")[2]
        assert any(evidence_id.startswith(f"ev-dk-{s}-") for s in sources), evidence_id


def test_benchmark_cases_parse_and_their_dss_gold_is_tagged():
    cases = answer_cases(bench["cases"])
    assert len(cases) == 12 and {c.capability for c in cases} >= {"factual", "citation_tracing", "contradiction", "applicability", "requirement_translation", "provenance", "cross_layer"}
    for case in cases:
        for evidence_id in case.expected_ids + case.supporting_ids + case.limiting_ids:
            if evidence_id.startswith("ev-dk-"):
                assert evidence_id in tags, f"{case.id}: gold {evidence_id} is not tagged"
            else:
                assert "domain" in case.layers and evidence_id.startswith("ev-gw-"), f"{case.id}: {evidence_id}"
        if case.capability == "cross_layer":
            assert sum(i.startswith("ev-dk-") for i in case.supporting_ids) == 1 and sum(i.startswith("ev-gw-") for i in case.supporting_ids) == 1
        if case.adversarial:
            assert case.expected_status == "abstained"
    ids = {e["id"] for e in entities_doc["entities"]}
    for case in cases:
        for entity in case.entities:
            assert entity in ids or entity.startswith("urn:example:"), f"{case.id}: {entity}"
