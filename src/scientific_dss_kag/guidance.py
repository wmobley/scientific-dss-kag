"""GET /guidance: which evidence-backed guidance applies in a decision-pathway phase, for given classes or a component.

Read-only and offline (no model call). Guidance entities live in the shared `dss` layer (or a domain); each may have
ApplicabilityCondition entities whose `attributes` (phase, classes, user_characteristics, component) are authored data.
Every returned item carries its requirements, what it guides, the reviewed passages linked to it, and the evidence chain
walked inbound: justifies <- ScientificClaim <- findingSupports / contradicts <- Finding <- reports <- Publication <- cites.
"""
from .domain import DOMAIN_LAYER
from .entities import CHAIN_RELATIONS, PHASES

CHAIN_DEPTH = 5
NOTE = ("Read-only, no model call. Applicability conditions and the chain are authored, reviewed data; a match says a person "
        "recorded that this guidance applies here, not that it is scientifically settled. Only reviewed links count.")


def validate_query(phase, klass, component, concepts):
    if phase is not None and phase not in PHASES:
        raise ValueError(f"phase must be one of {list(PHASES)}")
    if klass is not None and klass not in concepts:
        raise ValueError("class must be an ontology class name")
    if component is not None and (not component.strip() or len(component) > 200):
        raise ValueError("component must be a nonblank string of at most 200 characters")


def match_condition(condition, phase, klass, component):
    """None when the condition rules the query out; otherwise the number of query parameters it matched explicitly.
    An absent attribute matches anything; an omitted query parameter is not checked."""
    attributes = (condition or {}).get("attributes", {})
    explicit = 0
    if phase is not None and "phase" in attributes:
        if attributes["phase"] != phase:
            return None
        explicit += 1
    if klass is not None and "classes" in attributes:
        if klass not in attributes["classes"]:
            return None
        explicit += 1
    if component is not None and "component" in attributes:
        if component.strip().lower() not in attributes["component"].lower():
            return None
        explicit += 1
    return explicit


def guidance(retriever, phase=None, klass=None, component=None, k=10, layers=None):
    from .retrieval import CONCEPTS
    validate_query(phase, klass, component, CONCEPTS)
    if not 1 <= int(k) <= 50:
        raise ValueError("k must be between 1 and 50")
    layer_names = retriever.resolve_layers(layers or [DOMAIN_LAYER, *retriever.layers])
    graph = retriever.graph_for(layer_names)
    reviewed = {e.id: e for e in retriever.evidence_for(layer_names) if e.review_status == "reviewed"}
    outgoing = graph._out
    asked = sum(p is not None for p in (phase, klass, component))

    def targets(entity_id, relation):
        return [graph.entities[e["to"]] for e in outgoing.get(entity_id, []) if e["relation"] == relation]

    def view(entity):
        return {**graph.describe(entity["id"]), "attributes": entity.get("attributes", {})}

    items = []
    for entity in graph.entities.values():
        if entity["class"] != "Guidance":
            continue
        conditions = targets(entity["id"], "appliesUnder")
        if conditions:
            scores = [s for s in (match_condition(c, phase, klass, component) for c in conditions) if s is not None]
            if not scores:
                continue
            explicit = max(scores)
        elif asked:
            continue  # a guidance without any stated applicability matches only an unconstrained query
        else:
            explicit = 0
        chain = graph.walk([entity["id"]], CHAIN_RELATIONS, "in", CHAIN_DEPTH)
        requirements = targets(entity["id"], "derivesRequirement")
        guided = targets(entity["id"], "guides")
        linked_ids = {entity["id"], *chain, *(r["id"] for r in requirements)}
        passages = sorted(({"evidence_id": link.evidence_id, "entity": link.entity, "layer": retriever.layer_of(link.evidence_id),
                            "source_id": reviewed[link.evidence_id].source_id}
                           for link in graph.links if link.status == "reviewed" and link.entity in linked_ids and link.evidence_id in reviewed),
                          key=lambda p: (p["evidence_id"], p["entity"]))
        items.append({
            "guidance": view(entity),
            "matched_parameters": explicit,
            "conditions": [view(c) for c in conditions],
            "requirements": [graph.describe(r["id"]) for r in requirements],
            "guides": [graph.describe(g["id"]) for g in guided],
            "chain": [{**graph.describe(target), "path": [{key: edge[key] for key in ("from", "relation", "to")} for edge in path]}
                      for target, path in sorted(chain.items(), key=lambda kv: (len(kv[1]), kv[0]))],
            "passages": passages,
            "reviewed_links": len(passages),
        })
    items.sort(key=lambda i: (-i["matched_parameters"], -i["reviewed_links"], i["guidance"]["label"]))
    return {"domain": retriever.domain, "layers": layer_names, "query": {"phase": phase, "class": klass, "component": component, "k": k},
            "count": len(items), "items": items[:k], "note": NOTE}
