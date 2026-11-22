"""Canonical RDF/SHACL checks; these do not test a live OpenSPG server."""
import json
from pathlib import Path

import pytest
from pyshacl import validate
from rdflib import Graph, Literal, Namespace, RDF, RDFS, OWL, URIRef

ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY = ROOT / "ontology"
DP = Namespace("https://example.org/scientific-dss/decision-pathways#")
CLASSES = {"DecisionProblem", "Stakeholder", "Objective", "Alternative", "Uncertainty", "InformationNeed", "ScientificMethod", "ComputationalModel", "Dataset", "Evidence", "ScientificClaim", "ScientificVariable", "Assumption", "ValidationActivity", "DecisionPathway",
           "Publication", "Finding", "Guidance", "ApplicabilityCondition", "Requirement", "Artifact"}


def conforms(graph):
    return validate(graph, shacl_graph=Graph().parse(ONTOLOGY / "shapes.ttl"), inference="none", do_owl_imports=False)[0]


def valid_graph():
    return Graph().parse(ONTOLOGY / "examples/valid.ttl")


def test_canonical_classes_and_mapping_coverage():
    graph = Graph().parse(ONTOLOGY / "decision-pathways.ttl")
    assert set(graph.subjects(RDF.type, OWL.Class)) == {DP[name] for name in CLASSES}
    assert not list(graph.triples((None, OWL.imports, None)))
    mapping = json.loads((ONTOLOGY / "mappings/openspg/mapping.json").read_text())
    assert set(mapping["classes"]) == {str(DP[name]) for name in CLASSES}
    assert mapping["status"] == "draft-unverified"
    schema = (ONTOLOGY / "mappings/openspg/decision-pathways.schema").read_text()
    for name in CLASSES:
        assert f"{name}({name}): EntityType" in schema
    for relation in mapping["relations"]:
        assert (DP[relation["rdf_property"].split("#")[-1]], RDF.type, OWL.ObjectProperty) in graph
        assert f'{relation["spg_relation"]}({relation["spg_relation"]}): {relation["target"]}' in schema


def test_shacl_examples():
    assert conforms(valid_graph())
    assert not conforms(Graph().parse(ONTOLOGY / "examples/invalid.ttl"))


@pytest.mark.parametrize("field", ["sourceId", "sourceHash", "passage", "start", "end", "reviewStatus"])
def test_each_evidence_field_required(field):
    graph = valid_graph()
    graph.remove((DP.exampleEvidence, DP[field], None))
    assert not conforms(graph)


@pytest.mark.parametrize("field", ["objective", "informationNeed", "alternative", "uncertainty"])
def test_each_pathway_field_required(field):
    graph = valid_graph()
    graph.remove((DP.examplePathway, DP[field], None))
    assert not conforms(graph)


@pytest.mark.parametrize("field,value", [
    ("sourceHash", Literal("not-a-sha256")),
    ("reviewStatus", Literal("approved-by-ai")),
    ("start", Literal(-1)),
    ("end", Literal(0)),
    ("start", Literal(1000)),
    ("passage", Literal("")),
    ("start", Literal("zero", datatype=URIRef("http://www.w3.org/2001/XMLSchema#string"))),
])
def test_invalid_provenance_constraints(field, value):
    graph = valid_graph()
    graph.set((DP.exampleEvidence, DP[field], value))
    assert not conforms(graph)


def test_duplicate_scalar_rejected():
    graph = valid_graph()
    graph.add((DP.exampleEvidence, DP.sourceId, Literal("another-source")))
    assert not conforms(graph)


def test_about_property_is_declared_and_accepts_an_iri_but_not_text():
    graph = Graph().parse(ONTOLOGY / "decision-pathways.ttl")
    assert (DP.about, RDF.type, OWL.ObjectProperty) in graph
    assert conforms(valid_graph())  # valid.ttl carries an about link to an IRI
    assert (DP.exampleEvidence, DP.about, URIRef("urn:example:model:modflow6")) in valid_graph()
    bad = valid_graph()
    bad.set((DP.exampleEvidence, DP.about, Literal("MODFLOW 6")))
    assert not conforms(bad)
    absent = valid_graph()
    absent.remove((DP.exampleEvidence, DP.about, None))
    assert conforms(absent)  # about is optional


def test_concepts_set_matches_the_ontology_classes():
    from scientific_dss_kag.retrieval import CONCEPTS
    graph = Graph().parse(ONTOLOGY / "decision-pathways.ttl")
    assert CONCEPTS == {str(c).rsplit("#", 1)[-1] for c in graph.subjects(RDF.type, OWL.Class)}


NEW_RELATIONS = {"cites": ("Publication", "Publication"), "reports": ("Publication", "Finding"), "findingSupports": ("Finding", "ScientificClaim"),
                 "contradicts": ("Finding", "ScientificClaim"), "justifies": ("ScientificClaim", "Guidance"),
                 "appliesUnder": ("Guidance", "ApplicabilityCondition"), "derivesRequirement": ("Guidance", "Requirement")}


def test_version_0_2_0_declares_the_evidence_to_guidance_chain():
    graph = Graph().parse(ONTOLOGY / "decision-pathways.ttl")
    assert next(graph.objects(None, OWL.versionInfo)) == Literal("0.2.0")
    for name, (domain, range_) in NEW_RELATIONS.items():
        assert (DP[name], RDF.type, OWL.ObjectProperty) in graph
        assert graph.value(DP[name], RDFS.domain) == DP[domain] and graph.value(DP[name], RDFS.range) == DP[range_]
    assert graph.value(DP.guides, RDFS.domain) == DP.Guidance and graph.value(DP.guides, RDFS.range) == OWL.Thing
    # the 0.1.0 relations are untouched
    assert graph.value(DP.supports, RDFS.domain) == DP.Evidence and graph.value(DP.supports, RDFS.range) == DP.ScientificClaim
    assert sum(1 for _ in graph.subjects(RDF.type, OWL.ObjectProperty)) == 22


def test_a_citation_must_be_an_iri_to_a_publication():
    assert (DP.exampleReview, DP.cites, DP.examplePrimary) in valid_graph()
    bad = valid_graph()
    bad.set((DP.exampleReview, DP.cites, Literal("Smith 2020")))
    assert not conforms(bad)
    not_a_publication = valid_graph()
    not_a_publication.set((DP.exampleReview, DP.cites, DP.exampleFinding))
    assert not conforms(not_a_publication)


def test_spg_projection_covers_guides_per_allowlisted_target():
    from scientific_dss_kag.entities import GUIDES_TARGETS
    mapping = json.loads((ONTOLOGY / "mappings/openspg/mapping.json").read_text())
    assert mapping["ontology_version"] == "0.2.0"
    guides = [r for r in mapping["relations"] if r["rdf_property"].endswith("#guides")]
    assert {r["target"] for r in guides} == set(GUIDES_TARGETS) and all(r["source"] == "Guidance" for r in guides)
    assert len({r["spg_relation"] for r in guides}) == len(guides)  # one SPG relation name per target type
