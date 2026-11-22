"""Instance layer: the entities the ontology classes describe, the edges between them, and the links from evidence to
entities. Used for one decision domain and for the shared generalized-DSS knowledge layer alike.

Sources, all optional except the domain catalog fixture:
- catalog.json (domains only): models (ComputationalModel) and variables (ScientificVariable); a model's `requires` list is a
  requiresVariable edge. Fixture records are synthetic teaching data, not a validated claim about a real model.
- entities.json: `{"entities": [{id, class, label, aliases?, attributes?}], "edges": [{from, relation, to}]}`.
- links.json: `{"links": [{evidence_id, entity, status}]}`. Kept apart from corpus.json on purpose: the corpus hash
  covers corpus.json, so a link edit there would invalidate stored vectors, and a link is reviewed separately from a passage.

Everything is validated against the ontology (relation domain and range; `guides` against an allowlist of target classes)
and the corpus (evidence IDs, and that a link's entity class appears in the evidence record's concept tags). Every entity,
edge and link carries the knowledge layer it came from; edges and links never cross layers. Only reviewed links are used
by retrieval.
"""
from collections import deque
import re
from .browse import ontology
from .domain import load, load_optional
from .models import Link

# Relations followed by query expansion: forward only. See docs/design/2026-11-10-evidence-links-expansion-inference.md.
# The 0.2.0 chain relations are deliberately absent: from a method or model seed the useful direction is inbound
# (guidance -> claim -> finding -> publication), which `walk(..., direction="in")` serves for GET /guidance.
EXPANSION_RELATIONS = frozenset({"requiresVariable", "requiresDataset", "hasAssumption", "implementedBy", "addressedBy", "evaluatedBy"})
# Relations walked inbound from a Guidance to assemble its evidence chain.
CHAIN_RELATIONS = frozenset({"justifies", "findingSupports", "contradicts", "reports", "cites"})
# The 0.2.0 evidence-chain relations query expansion walks in both directions (2026-11-18), so a seed on a claim reaches its
# findings and their publications, and a seed on an artifact reaches the guidance and claim behind it.
CHAIN_EXPANSION_RELATIONS = CHAIN_RELATIONS | frozenset({"appliesUnder", "derivesRequirement", "guides"})
CATALOG_CLASSES = {"models": "ComputationalModel", "variables": "ScientificVariable"}
# The only relation whose RDF range is owl:Thing that may be used as an edge; its targets are allowlisted here. `about` also
# has range owl:Thing but is a link relation, never an edge.
ANY_RANGE = frozenset({"guides"})
GUIDES_TARGETS = frozenset({"Artifact", "ScientificMethod", "ComputationalModel", "Dataset"})
# Application-layer attribute vocabularies (validated here; invisible to SHACL and the SPG mapping).
PHASES = ("Identification", "Development", "EvaluationChoice")  # the Decision Pathways phases; shared with the advisor
PUBLICATION_KINDS = ("review", "primary", "report")
GUIDANCE_TOPICS = ("presentation", "methodology", "process")
DEFAULT_LAYER = "domain"


def words(text):
    return re.findall(r"[a-z0-9]+", str(text).lower())


def contains_phrase(haystack, phrase):
    """True when `phrase` (a word list) occurs as a contiguous run in `haystack` (a word list)."""
    n = len(phrase)
    return n > 0 and any(haystack[i:i + n] == phrase for i in range(len(haystack) - n + 1))


def _string_list(value, where, name):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f"{where}: attribute {name!r} must be a list of nonblank strings")
    return [v.strip() for v in value]


def validate_attributes(klass, attributes, where, classes):
    """Normalize and check an entity's `attributes` against the vocabulary its class allows. Unknown keys are rejected."""
    if attributes is None:
        return {}
    if not isinstance(attributes, dict):
        raise ValueError(f"{where}: attributes must be an object")
    allowed = {"Publication": {"kind", "source"}, "Guidance": {"topic"},
               "ApplicabilityCondition": {"phase", "classes", "user_characteristics", "component"}}.get(klass, set())
    unknown = set(attributes) - allowed
    if unknown:
        raise ValueError(f"{where}: attributes {sorted(unknown)} are not allowed on class {klass}")
    out = {}
    for key, value in attributes.items():
        if key == "kind":
            if value not in PUBLICATION_KINDS:
                raise ValueError(f"{where}: kind must be one of {PUBLICATION_KINDS}")
            out[key] = value
        elif key == "source":
            # The corpus source whose passages this publication is (2026-11-18): lets retrieval reach a whole paper from the graph.
            if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", value):
                raise ValueError(f"{where}: source must be a source id")
            out[key] = value
        elif key == "topic":
            if value not in GUIDANCE_TOPICS:
                raise ValueError(f"{where}: topic must be one of {GUIDANCE_TOPICS}")
            out[key] = value
        elif key == "phase":
            if value not in PHASES:
                raise ValueError(f"{where}: phase must be one of {PHASES}")
            out[key] = value
        elif key == "classes":
            names = _string_list(value, where, key)
            bad = [n for n in names if n not in classes]
            if bad:
                raise ValueError(f"{where}: classes {bad} are not ontology classes")
            out[key] = names
        elif key == "user_characteristics":
            out[key] = _string_list(value, where, key)
        elif key == "component":
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{where}: component must be a nonblank string")
            out[key] = value.strip()
    return out


class EntityGraph:
    def __init__(self, entities=None, edges=None, links=None):
        self.entities = entities or {}
        self.edges = edges or []
        self.links = links or []
        self._out, self._in = {}, {}
        for edge in self.edges:
            self._out.setdefault(edge["from"], []).append(edge)
            self._in.setdefault(edge["to"], []).append(edge)

    @classmethod
    def for_domain(cls, domain, evidence):
        """Build and validate one domain's graph from catalog.json, entities.json and links.json. Raises ValueError on any inconsistency."""
        catalog = load(domain, "catalog.json")
        extra = load_optional(domain, "entities.json") or {}
        links = (load_optional(domain, "links.json") or {}).get("links", [])
        return cls.from_records(extra.get("entities", []), extra.get("edges", []), links, evidence, layer=DEFAULT_LAYER, catalog=catalog)

    @classmethod
    def from_records(cls, entity_records, edge_records, link_records, evidence, layer=DEFAULT_LAYER, catalog=None):
        """Build and validate a graph from parsed records. `catalog` is the domain fixture (models, variables) or None for a
        knowledge layer. `evidence` is the list of Evidence models the links may point at. Every entity, edge and link is
        stamped with `layer`; edges are not, since an edge can only join entities built in the same call."""
        entities, edges = {}, []
        onto = ontology()
        classes = {c["id"] for c in onto["classes"]}
        relations = {r["id"]: r for r in onto["relations"]}

        def add(entity_id, klass, label, aliases, origin, attributes=None):
            if not isinstance(entity_id, str) or not entity_id or entity_id in entities:
                raise ValueError(f"duplicate or invalid entity ID: {entity_id!r}")
            if klass not in classes:
                raise ValueError(f"entity {entity_id}: unknown class {klass!r}")
            entities[entity_id] = {"id": entity_id, "class": klass, "label": str(label), "aliases": [str(a) for a in aliases or []],
                                   "origin": origin, "layer": layer,
                                   "attributes": validate_attributes(klass, attributes, f"entity {entity_id}", classes)}

        catalog = catalog or {}
        for key, klass in CATALOG_CLASSES.items():
            for record in catalog.get(key, []):
                add(record["id"], klass, record.get("label", record["id"]), record.get("aliases"), record.get("origin", "synthetic_fixture"))
        for record in entity_records:
            add(record.get("id"), record.get("class"), record.get("label", record.get("id")), record.get("aliases"),
                record.get("origin", "synthetic_fixture"), record.get("attributes"))
        for record in catalog.get("models", []):
            for target in record.get("requires", []):
                edges.append({"from": record["id"], "relation": "requiresVariable", "to": target, "origin": record.get("origin", "synthetic_fixture")})
        for record in edge_records:
            edges.append({"from": record.get("from"), "relation": record.get("relation"), "to": record.get("to"),
                          "origin": record.get("origin", "synthetic_fixture")})

        for edge in edges:
            relation = relations.get(edge["relation"])
            where = f"edge {edge['from']} {edge['relation']} {edge['to']}"
            if relation is None:
                raise ValueError(f"{where}: unknown relation")
            if edge["from"] not in entities or edge["to"] not in entities:
                raise ValueError(f"{where}: unknown entity")
            source_class, target_class = entities[edge["from"]]["class"], entities[edge["to"]]["class"]
            if edge["relation"] in ANY_RANGE:
                if source_class != relation["domain"] or target_class not in GUIDES_TARGETS:
                    raise ValueError(f"{where}: guides must go from {relation['domain']} to one of {sorted(GUIDES_TARGETS)}")
            elif source_class != relation["domain"] or target_class != relation["range"]:
                # `about` has range owl:Thing too, but it is a link relation and is not in ANY_RANGE, so it fails here as an edge.
                raise ValueError(f"{where}: classes do not match the relation's domain and range")

        by_id = {e.id: e for e in evidence}
        links, seen = [], set()
        for raw in link_records:
            link = Link.model_validate(raw)
            where = f"link {link.evidence_id} -> {link.entity}"
            if link.evidence_id not in by_id:
                raise ValueError(f"{where}: unknown evidence")
            if link.entity not in entities:
                raise ValueError(f"{where}: unknown entity")
            if entities[link.entity]["class"] not in by_id[link.evidence_id].concepts:
                raise ValueError(f"{where}: the entity's class is not among the evidence record's concept tags")
            if (link.evidence_id, link.entity) in seen:
                raise ValueError(f"{where}: duplicate link")
            seen.add((link.evidence_id, link.entity))
            links.append(link)
        return cls(entities, edges, links)

    def merge(self, other):
        """A new graph holding both. Entity IDs must be disjoint; edges and links already belong to one layer each, so
        nothing can cross layers (a cross-layer edge would have failed as an unknown entity when its own layer was built)."""
        clash = set(self.entities) & set(other.entities)
        if clash:
            raise ValueError("entity IDs present in more than one knowledge layer: " + ", ".join(sorted(clash)[:5]))
        return EntityGraph({**self.entities, **other.entities}, self.edges + other.edges, self.links + other.links)

    def seeds(self, query, explicit=()):
        """Entities whose label or alias occurs as a contiguous word run in the query, plus explicitly named IDs."""
        unknown = [e for e in explicit if e not in self.entities]
        if unknown:
            raise ValueError("unknown entity: " + ", ".join(unknown))
        found = list(explicit)
        query_words = words(query)
        for entity in self.entities.values():
            if entity["id"] in found:
                continue
            if any(contains_phrase(query_words, words(name)) for name in [entity["label"], *entity["aliases"]]):
                found.append(entity["id"])
        return found

    def walk(self, seeds, relations, direction="out", depth=1):
        """Breadth-first over `relations`. Returns {entity ID: path} for the entities reached beyond the seeds; a path is the
        list of edges taken from a seed. `direction` is "out" (follow from -> to), "in" (to -> from) or "both"."""
        if direction not in ("out", "in", "both"):
            raise ValueError("direction must be out, in or both")
        paths, queue = {s: [] for s in seeds}, deque((s, []) for s in seeds)
        while queue:
            node, path = queue.popleft()
            if len(path) == depth:
                continue
            edges = []
            if direction in ("out", "both"):
                edges += [(e, e["to"]) for e in self._out.get(node, [])]
            if direction in ("in", "both"):
                edges += [(e, e["from"]) for e in self._in.get(node, [])]
            for edge, nxt in edges:
                if edge["relation"] in relations and nxt not in paths:
                    paths[nxt] = path + [edge]
                    queue.append((nxt, path + [edge]))
        return {entity: path for entity, path in paths.items() if entity not in seeds}

    def expand(self, seeds, depth):
        """Query expansion: forward over the domain EXPANSION_RELATIONS (unchanged since 0.1.0) and, since 2026-11-18, both ways
        over CHAIN_EXPANSION_RELATIONS. An entity reached both ways keeps its shorter path."""
        reached = self.walk(seeds, EXPANSION_RELATIONS, "out", depth)
        for entity, path in self.walk(seeds, CHAIN_EXPANSION_RELATIONS, "both", depth).items():
            if entity not in reached or len(path) < len(reached[entity]):
                reached[entity] = path
        return reached

    def linked_evidence(self, entity_paths):
        """{evidence ID: [(entity ID, path)]} for reviewed links into the given {entity: path} map."""
        out = {}
        for link in self.links:
            if link.status == "reviewed" and link.entity in entity_paths:
                out.setdefault(link.evidence_id, []).append((link.entity, entity_paths[link.entity]))
        return out

    def describe(self, entity_id):
        e = self.entities[entity_id]
        return {"id": e["id"], "class": e["class"], "label": e["label"], "layer": e.get("layer", DEFAULT_LAYER)}

    def listing(self):
        return {"entities": list(self.entities.values()), "edges": self.edges,
                "links": [link.model_dump() for link in self.links],
                "note": "Fixture entities and edges are synthetic teaching data. Only reviewed links are used by retrieval."}


def apply_link_review(links_doc, evidence_id, status, reviewer=None, date=None, entity=None):
    """Return a copy of a links.json document with the review of one link (or every link of one evidence record) recorded.
    Used by the `link-review` command, which records a decision a person makes; nothing here decides anything."""
    import copy
    import re
    if status not in ("candidate", "reviewed"):
        raise ValueError("status must be candidate or reviewed")
    updated = copy.deepcopy(links_doc)
    matches = [l for l in updated["links"] if l["evidence_id"] == evidence_id and (entity is None or l["entity"] == entity)]
    if not matches:
        raise ValueError(f"no link found for evidence {evidence_id!r}" + (f" and entity {entity!r}" if entity else ""))
    if status == "reviewed":
        if not reviewer or not reviewer.strip():
            raise ValueError("marking a link reviewed needs a reviewer name")
        if not date or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError("marking a link reviewed needs a date as YYYY-MM-DD")
    for link in matches:
        link["status"] = status
        link["reviewer"], link["date"] = (reviewer.strip(), date) if status == "reviewed" else (None, None)
    return updated
