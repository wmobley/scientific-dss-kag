"""Read-only views of what is stored: the corpus (sources and passages) and the ontology.

Both come from trusted local files (package data, never a request path) and nothing here writes.
"""
from functools import lru_cache
from rdflib import Graph, Namespace, RDF, RDFS, OWL
from .resources import resource

DP = Namespace("https://example.org/scientific-dss/decision-pathways#")
CANDIDATE_NOTE = "Candidate passages are not yet reviewed and are excluded from retrieval, KAG and pgvector."


def _passage(evidence):
    return {"id": evidence["id"], "source_id": evidence["source_id"], "passage": evidence["passage"], "start": evidence["start"],
            "end": evidence["end"], "concepts": evidence["concepts"], "review_status": evidence["review_status"],
            "in_retrieval": evidence["review_status"] == "reviewed", "origin": evidence["origin"]}


def corpus_listing(corpus, domain, corpus_hash, layer="domain"):
    """Every source with counts, and all of its passages (reviewed and candidate), for the Library tab. `layer` names the
    knowledge layer the corpus belongs to ("domain" or a shared layer such as "dss")."""
    passages = {}
    for evidence in corpus["evidence"]:
        passages.setdefault(evidence["source_id"], []).append(_passage(evidence))
    sources = []
    for source in corpus["sources"]:
        mine = passages.get(source["id"], [])
        sources.append({"id": source["id"], "title": source["title"], "origin": source.get("origin"), "license": source.get("license"),
                        "uri": source.get("uri"), "layer": layer, "reviewed": sum(p["in_retrieval"] for p in mine), "candidate": sum(not p["in_retrieval"] for p in mine),
                        "passages": mine})
    return {"domain": domain, "layer": layer, "corpus_hash": corpus_hash, "synthetic": bool(corpus.get("synthetic")), "note": CANDIDATE_NOTE, "sources": sources}


def source_detail(corpus, source_id):
    """One source with its full stored text and passages, or None."""
    source = next((s for s in corpus["sources"] if s["id"] == source_id), None)
    if source is None:
        return None
    return {**source, "passages": [_passage(e) for e in corpus["evidence"] if e["source_id"] == source_id]}


@lru_cache(maxsize=1)
def ontology():
    """Classes and relations of the decision-pathways ontology, parsed from the bundled Turtle file."""
    graph = Graph().parse(data=resource("ontology/decision-pathways.ttl").read_text(encoding="utf-8"), format="turtle")
    local = lambda node: str(node).rsplit("#", 1)[-1]
    classes = [{"id": local(c), "label": str(graph.value(c, RDFS.label) or local(c)), "comment": str(graph.value(c, RDFS.comment) or "")}
               for c in sorted(graph.subjects(RDF.type, OWL.Class), key=str)]
    relations = [{"id": local(r), "label": str(graph.value(r, RDFS.label) or local(r)), "domain": local(graph.value(r, RDFS.domain) or ""),
                  "range": local(graph.value(r, RDFS.range) or "")} for r in sorted(graph.subjects(RDF.type, OWL.ObjectProperty), key=str)]
    version = next((str(v) for v in graph.objects(None, OWL.versionInfo)), "")
    return {"version": version, "note": "Synthetic research ontology; no external reasoning implied.", "classes": classes, "relations": relations}
