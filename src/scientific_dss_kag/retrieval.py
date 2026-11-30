"""Deterministic teaching baselines, not a substitute for OpenSPG reasoning.

A Retriever holds one decision domain (corpus, evidence, corpus_hash, sources, graph: all domain-only, as before) plus the
shared knowledge layers it loads beside it (`layers`, one Unit each, with its own hash and graph). The two are merged only
while answering a request, and only for the layers the request names (default: the domain alone).
"""
import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from .context_inference import ClassifierError, MAX_CLASSES, classify_offline
from .entities import EntityGraph
from .models import Backend, Evidence, Expand, Mode, RetrievalRequest
from .domain import DEFAULT_DOMAIN, DOMAIN_LAYER, LAYERS_FROM_DOMAIN, domain_name, layers_for_domain, load, load_layer

CONCEPTS = frozenset("DecisionProblem Stakeholder Objective Alternative Uncertainty InformationNeed ScientificMethod ComputationalModel Dataset Evidence ScientificClaim ScientificVariable Assumption ValidationActivity DecisionPathway "
                     "Publication Finding Guidance ApplicabilityCondition Requirement Artifact".split())


REMOTE_BACKENDS = (Backend.openai, Backend.pgvector, Backend.vista)
DOMAIN_ONLY_BACKENDS = (Backend.openai, Backend.pgvector)  # their vector indexes are keyed per domain; vista caches per passage
NEIGHBOR_SEEDS, NEIGHBOR_WEIGHT = 3, 0.5  # neighbor expansion: hits whose adjacent passages join the fusion, and their weight


class IntegrationUnavailable(RuntimeError):
    pass


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def vector(text):
    # Stable signed character-trigram hashing. No downloaded embedding model.
    out = [0.0] * 256
    text = " ".join(tokens(text))
    for i in range(max(0, len(text) - 2)):
        digest = hashlib.sha256(text[i:i+3].encode()).digest()
        out[digest[0]] += 1 if digest[1] % 2 else -1
    norm = math.sqrt(sum(v*v for v in out)) or 1
    return [v / norm for v in out]


def validate_evidence(evidence, sources):
    source = sources.get(evidence.source_id)
    if source is None:
        raise ValueError("unknown source")
    text = source["text"]
    if hashlib.sha256(text.encode()).hexdigest() != evidence.source_hash:
        raise ValueError("source checksum mismatch")
    if not evidence.start < evidence.end <= len(text):
        raise ValueError("invalid evidence offsets")
    if text[evidence.start:evidence.end] != evidence.passage:
        raise ValueError("passage does not match source span")
    if not evidence.concepts or not set(evidence.concepts) <= CONCEPTS:
        raise ValueError("unknown or empty ontology concepts")


@dataclass
class Unit:
    """One loaded knowledge layer: its merged corpus, validated evidence, hash and entity graph."""
    name: str
    corpus: dict
    sources: dict
    evidence: list
    hash: str
    graph: EntityGraph
    parts: list = field(default_factory=list)


def _validated_corpus(corpus, what):
    sources = {s["id"]: s for s in corpus["sources"]}
    if len(sources) != len(corpus["sources"]):
        raise ValueError(f"duplicate source IDs in {what}")
    evidence = [Evidence.model_validate(e) for e in corpus["evidence"]]
    if len({e.id for e in evidence}) != len(evidence):
        raise ValueError(f"duplicate evidence IDs in {what}")
    for e in evidence:
        validate_evidence(e, sources)
    return sources, evidence, hashlib.sha256(json.dumps(corpus, sort_keys=True).encode()).hexdigest()


class Retriever:
    def __init__(self, corpus=None, domain=DEFAULT_DOMAIN, layers=LAYERS_FROM_DOMAIN):
        self.domain = domain_name(domain)
        self.corpus = corpus or load(self.domain, "corpus.json")
        self.sources, self.evidence, self.corpus_hash = _validated_corpus(self.corpus, "the domain corpus")
        self.graph = EntityGraph.for_domain(self.domain, self.evidence)  # validates entities, edges and links against the ontology and corpus
        # Shared knowledge layers. An explicit corpus (admin validation, tests) loads none unless `layers` says otherwise.
        if layers is LAYERS_FROM_DOMAIN:
            names = () if corpus is not None else layers_for_domain(self.domain)
        else:
            names = tuple(layers)
        self.layers = {}
        self._layer_of = {e.id: DOMAIN_LAYER for e in self.evidence}
        self._by_id = {e.id: e for e in self.evidence}
        self._all_sources = dict(self.sources)
        for name in names:
            if name == DOMAIN_LAYER or name in self.layers:
                raise ValueError(f"invalid layer list: {names}")
            unit = self._load_unit(name)
            for e in unit.evidence:
                if e.id in self._layer_of:
                    raise ValueError(f"evidence {e.id!r} is present in more than one knowledge layer")
                self._layer_of[e.id] = name
                self._by_id[e.id] = e
            clash = set(unit.sources) & set(self._all_sources)
            if clash:
                raise ValueError("source IDs present in more than one knowledge layer: " + ", ".join(sorted(clash)[:5]))
            self._all_sources.update(unit.sources)
            self.layers[name] = unit
        self.layer_hashes = {name: unit.hash for name, unit in self.layers.items()}
        self._index_sources()

    def _index_sources(self):
        """Per-source metadata token profiles (for route_sources) and per-source passage order (for neighbors)."""
        everything = list(self.evidence) + [e for unit in self.layers.values() for e in unit.evidence]
        by_source = {}
        for e in everything:
            by_source.setdefault(e.source_id, []).append(e)
        self._source_order, self._position, self._source_profile = {}, {}, {}
        for sid, items in by_source.items():
            items.sort(key=lambda e: (e.start, e.id))
            self._source_order[sid] = [e.id for e in items]
            for idx, e in enumerate(items):
                self._position[e.id] = (sid, idx)
            source = self._all_sources.get(sid, {})
            text = " ".join(str(source.get(k) or "") for k in ("title", "venue", "cited_as")) + " " + " ".join(source.get("authors") or [])
            text += " " + " ".join(e.passage for e in items[:2])  # title page: authors and affiliations as extracted
            self._source_profile[sid] = {t for t in tokens(text) if len(t) > 2}

    def _route(self, request, candidates, rankings):
        """Top route_sources shared-layer sources by fused metadata overlap and best passage rank. Domain passages are kept."""
        query_tokens = {t for t in tokens(request.query) if len(t) > 2}
        shared = sorted({e.source_id for e in candidates if self._layer_of[e.id] != DOMAIN_LAYER})
        scores = {sid: 0.0 for sid in shared}
        metadata = {sid: len(query_tokens & self._source_profile.get(sid, set())) / (len(query_tokens) or 1) for sid in shared}
        for rank, sid in enumerate(sorted((s for s in shared if metadata[s] > 0), key=lambda s: (-metadata[s], s)), 1):
            scores[sid] += 1 / (60 + rank)
        for ranking in rankings:
            seen = set()
            for rank, (_, e) in enumerate(ranking, 1):
                if e.source_id in scores and e.source_id not in seen:
                    seen.add(e.source_id)
                    scores[e.source_id] += 1 / (60 + rank)
        kept = sorted(shared, key=lambda s: (-scores[s], s))[:request.route_sources]
        return {"kept": kept, "candidates": len(shared),
                "scores": [{"source": s, "metadata_overlap": round(metadata[s], 3), "fused": round(scores[s], 5)} for s in kept]}

    @staticmethod
    def _load_unit(name):
        doc = load_layer(name)
        sources, evidence, digest = _validated_corpus(doc["corpus"], f"layer {name}")
        graph = EntityGraph.from_records(doc["entities"], doc["edges"], doc["links"], evidence, layer=name)
        return Unit(name, doc["corpus"], sources, evidence, digest, graph, doc["parts"])

    # ---- layer selection ----
    def resolve_layers(self, names):
        """Validate a request's layer list against what is loaded; keeps order, drops repeats."""
        out = []
        for name in names:
            if name != DOMAIN_LAYER and name not in self.layers:
                raise ValueError(f"unknown knowledge layer {name!r}; loaded: {[DOMAIN_LAYER, *self.layers]}")
            if name not in out:
                out.append(name)
        if not out:
            raise ValueError("at least one knowledge layer is required")
        return out

    def evidence_for(self, names):
        out = list(self.evidence) if DOMAIN_LAYER in names else []
        for name in names:
            if name != DOMAIN_LAYER:
                out.extend(self.layers[name].evidence)
        return out

    def graph_for(self, names):
        graph = self.graph if DOMAIN_LAYER in names else EntityGraph()
        for name in names:
            if name != DOMAIN_LAYER:
                graph = graph.merge(self.layers[name].graph)
        return graph

    def layer_of(self, evidence_id):
        return self._layer_of[evidence_id]

    def source_of(self, evidence):
        return self._all_sources[evidence.source_id]

    def source_id_of(self, evidence_id):
        """The source id of a loaded passage (domain or layer), or None for an unknown id."""
        e = self._by_id.get(evidence_id)
        return e.source_id if e else None

    def _bridge_publications(self, graph, paths, reviewed, linked):
        """{evidence ID: [(publication ID, path)]} for every reviewed passage of a source whose Publication entity was named in
        the question or reached from it (2026-11-18). Authored links cover a few passages per paper; the bridge lets the graph
        reach the whole paper. Passages that already have a direct link to that publication are left to the link."""
        out = {}
        for entity, path in paths.items():
            record = graph.entities.get(entity, {})
            source = (record.get("attributes") or {}).get("source") if record.get("class") == "Publication" else None
            if not source:
                continue
            for e in reviewed:
                if e.source_id == source and all(ent != entity for ent, _ in linked.get(e.id, [])):
                    out.setdefault(e.id, []).append((entity, path))
        return out

    def _ontology_pool(self, request, reviewed, classifier, graph):
        """Eligible evidence for ontology mode, plus a trace of what was matched, inferred and why each item is included.

        Sources of eligibility: the class filter (caller-supplied or inferred context) and reviewed links to the entities named
        in the question or reached from them. An inferred filter is dropped, and the fallback reported, when it selects nothing
        or fewer than k items, so a wrong guess cannot silently hide the right evidence. Nothing here widens to the whole
        corpus unless that fallback fires."""
        context = list(request.context)
        trace = {"seeds": [], "expanded": [], "inferred_context": [], "context_applied": False, "fallback": None}
        seeds, paths = [], {}
        if request.expand == Expand.relations:
            seeds = graph.seeds(request.query, request.entities)
            reached = graph.expand(seeds, request.expand_depth)
            paths = {**{s: [] for s in seeds}, **reached}
            trace["seeds"] = [graph.describe(s) for s in seeds]
            trace["expanded"] = [{**graph.describe(entity), "path": [{k: edge[k] for k in ("from", "relation", "to")} for edge in path]}
                                 for entity, path in reached.items()]
        linked = graph.linked_evidence(paths) if paths else {}
        bridged = self._bridge_publications(graph, paths, reviewed, linked) if paths else {}
        inferring = request.infer_context and not context
        failure = None
        if inferring:
            inferred = []
            try:
                inferred = classifier.classify(request.query) if classifier else classify_offline(request.query)
            except ClassifierError:
                failure = "classifier_unavailable"
            for seed in seeds:  # a question that names a model is about a ComputationalModel, whatever the classifier said
                klass = graph.entities[seed]["class"]
                if len(inferred) < MAX_CLASSES and all(i["class"] != klass for i in inferred):
                    inferred.append({"class": klass, "score": None, "method": "entity-match"})
            trace["inferred_context"] = inferred
            context = [i["class"] for i in inferred]
        by_class = {e.id: e for e in reviewed if set(e.concepts) & set(context)} if context else {}
        pool = dict(by_class)
        pool.update({e.id: e for e in reviewed if e.id in linked or e.id in bridged})
        widened = False
        soft = inferring and request.soft_context
        if soft:
            # Soft mode: the inferred classes boost rather than filter. Every reviewed passage stays eligible; class matches get a
            # third ranking in the fusion (see retrieve). A wrong inference therefore costs rank, never recall.
            pool, widened = {e.id: e for e in reviewed}, False
            trace["context_mode"] = "soft"
        elif inferring and (not context or len(pool) < request.k):
            trace["fallback"] = (failure or "no_confident_classes") if not context else "pool_smaller_than_k"
            pool, widened, by_class = {e.id: e for e in reviewed}, True, {}
        if failure and trace["fallback"] is None:
            trace["fallback"] = failure  # the model backend failed but the question's named entities still gave a filter
        trace["context_applied"] = bool(context) and not widened
        vias = {}
        for e in pool.values():
            via = []
            if e.id in by_class:
                via.append({"kind": "class-filter", "classes": sorted(set(e.concepts) & set(context))})
            for entity, path in linked.get(e.id, []):
                via.append({"kind": "entity-link", "entity": entity, "path": [{k: edge[k] for k in ("from", "relation", "to")} for edge in path]})
            for entity, path in bridged.get(e.id, []):
                via.append({"kind": "publication-source", "entity": entity, "path": [{k: edge[k] for k in ("from", "relation", "to")} for edge in path]})
            if widened:
                via.append({"kind": "unfiltered"})
            if soft and e.id not in by_class and not linked.get(e.id) and not bridged.get(e.id):
                via.append({"kind": "unfiltered"})
            vias[e.id] = via
        return list(pool.values()), trace, vias

    def retrieve(self, request: RetrievalRequest, provider=None, classifier=None):
        if request.mode == Mode.kag:
            raise IntegrationUnavailable("KAG schema import and query have not been verified")
        if request.mode != Mode.ontology and (request.expand != Expand.none or request.entities or request.infer_context or request.rank_links or request.soft_context):
            raise ValueError("expand, entities, infer_context, rank_links and soft_context apply to ontology mode only")
        if request.soft_context and not request.infer_context:
            raise ValueError("soft_context is used only with infer_context")
        if request.entities and request.expand == Expand.none:
            raise ValueError("entities are used only with expand: relations")
        if request.rank_links and request.expand == Expand.none:
            raise ValueError("rank_links is used only with expand: relations")
        if request.mode == Mode.ontology and not (request.context or request.infer_context or request.expand == Expand.relations):
            raise ValueError("ontology mode requires explicit decision context, infer_context, or expand: relations")
        if request.backend in REMOTE_BACKENDS and request.mode == Mode.lexical:
            raise ValueError("lexical mode uses the offline backend")
        if request.fusion == "vector" and request.mode == Mode.lexical:
            raise ValueError("fusion: vector has no meaning in lexical mode")
        if request.neighbors and request.mode == Mode.lexical:
            raise ValueError("neighbors is used with hybrid or ontology mode, whose scores are fused ranks")
        layer_names = self.resolve_layers(request.layers)
        if request.layer_balance and len(layer_names) < 2:
            raise ValueError("layer_balance needs at least two layers in the request")
        if request.backend in DOMAIN_ONLY_BACKENDS and layer_names != [DOMAIN_LAYER]:
            raise ValueError("layers_unsupported_for_backend: the openai and pgvector backends search the domain layer only; "
                             "per-layer vector indexes are a follow-up (docs/design/2026-11-16-dss-knowledge-layer-and-vista-answers.md)")
        if request.backend in REMOTE_BACKENDS and provider is None:
            raise IntegrationUnavailable(f"Embedding provider for the {request.backend.value} backend is unavailable")
        # Candidate assertions never enter retrieval implicitly.
        reviewed = [e for e in self.evidence_for(layer_names) if e.review_status == "reviewed"]
        if request.exclude_sources:
            known = {e.source_id for e in reviewed}
            unknown = sorted(set(request.exclude_sources) - known)
            if unknown:
                raise ValueError(f"exclude_sources names sources with no reviewed passages in the searched layers: {unknown}")
            reviewed = [e for e in reviewed if e.source_id not in request.exclude_sources]
        if request.only_sources:
            keep = set(request.only_sources)
            unknown = sorted(keep - {e.source_id for e in reviewed})
            if unknown:
                raise ValueError(f"only_sources names sources with no reviewed passages in the searched layers: {unknown}")
            reviewed = [e for e in reviewed if e.source_id in keep]
        candidates, trace, vias = reviewed, None, {}
        if request.mode == Mode.ontology:
            candidates, trace, vias = self._ontology_pool(request, reviewed, classifier, self.graph_for(layer_names))
        query_terms = Counter(tokens(request.query))
        def lexical(e):
            words = Counter(tokens(e.passage))
            return sum(min(n, words[t]) for t, n in query_terms.items()) / (len(words) or 1)
        embedding_usage = []
        provider_scores = {}
        if request.backend in REMOTE_BACKENDS and candidates:
            provider_scores, embedding_usage = provider.embedding_scores(request.query, reviewed, self.corpus_hash)
        qv = vector(request.query)
        def cosine(e):
            if request.backend in REMOTE_BACKENDS:
                return provider_scores.get(e.id, 0)
            return sum(a*b for a,b in zip(qv, vector(e.passage)))
        lex = sorted(((lexical(e), e) for e in candidates), key=lambda x: (-x[0], x[1].id))
        lex = [(s,e) for s,e in lex if s > 0]
        vec = []
        if request.mode != Mode.lexical:
            vec = sorted(((cosine(e),e) for e in candidates), key=lambda x: (-x[0], x[1].id))
            vec = [(s,e) for s,e in vec if s > 0]
        routing = None
        if request.route_sources:
            routing = self._route(request, candidates, [lex, vec] if vec else [lex])
            kept = set(routing["kept"])
            allowed = {e.id for e in candidates if self._layer_of[e.id] == DOMAIN_LAYER or e.source_id in kept}
            candidates = [e for e in candidates if e.id in allowed]
            lex = [(s, e) for s, e in lex if e.id in allowed]
            vec = [(s, e) for s, e in vec if e.id in allowed]
        if request.mode == Mode.lexical:
            ranked = lex
        else:
            scores = Counter()
            rankings = [lex, vec] if request.fusion == "rrf" else [vec]
            if trace is not None and request.rank_links:
                # Opt-in (2026-11-16, two-level since 2026-11-17): graph reach as extra rankings fused like the others. One ranking
                # orders every link-reached passage by reach depth; a second holds only passages linked directly to an entity named
                # in the question (depth 0), so direct evidence outranks depth-2 reach. Default off keeps the baseline byte-identical.
                def reach(e):  # a passage reached through its publication's source counts one step deeper than the publication
                    return min(len(v["path"]) + (1 if v["kind"] == "publication-source" else 0) for v in vias[e.id] if v["kind"] in ("entity-link", "publication-source"))
                graph = sorted(((reach(e), e) for e in candidates if any(v["kind"] in ("entity-link", "publication-source") for v in vias[e.id])), key=lambda x: (x[0], x[1].id))
                rankings.append([(1.0 / (1 + depth), e) for depth, e in graph])
                rankings.append([(1.0, e) for depth, e in graph if depth == 0])
            for ranking in rankings:
                for rank, (_, e) in enumerate(ranking, 1):
                    scores[e.id] += 1/(60+rank)
            if trace is not None and trace.get("context_mode") == "soft":
                # Soft context: passages tagged with an inferred class form one more ranking, ordered by their text score so far.
                matches = sorted((e for e in candidates if any(v["kind"] == "class-filter" for v in vias[e.id]) and scores[e.id]), key=lambda e: (-scores[e.id], e.id))
                for rank, e in enumerate(matches, 1):
                    scores[e.id] += 1/(60+rank)
            ranked = sorted(((scores[e.id],e) for e in candidates if scores[e.id]), key=lambda x: (-x[0], x[1].id))
        neighbors_added = []
        if request.neighbors and ranked:
            # Passages adjacent to the top NEIGHBOR_SEEDS hits, in the order of the hit they neighbor, as one more fused ranking at
            # NEIGHBOR_WEIGHT. Only reviewed, non-excluded passages qualify; the current top-k are exempt. Measured 2026-11-17 on the
            # held-out set with real embeddings: neighbors of every top-k hit at full weight displaced the hits (0.45 to 0.12);
            # three seeds at half weight gained 0.03. Reciprocal-rank fusion makes any extra signal strong, hence the restraint.
            eligible = {e.id: e for e in reviewed}
            taken = {e.id for _, e in ranked[:request.k]}
            for _, seed in ranked[:min(request.k, NEIGHBOR_SEEDS)]:
                sid, idx = self._position[seed.id]
                order = self._source_order[sid]
                for distance in range(1, request.neighbors + 1):
                    for j in (idx - distance, idx + distance):
                        if 0 <= j < len(order) and order[j] in eligible and order[j] not in taken:
                            taken.add(order[j])
                            neighbors_added.append(eligible[order[j]])
            if neighbors_added:
                fused = {e.id: s for s, e in ranked}
                for rank, e in enumerate(neighbors_added, 1):
                    fused[e.id] = fused.get(e.id, 0.0) + NEIGHBOR_WEIGHT / (60 + rank)
                pool_by_id = {e.id: e for _, e in ranked}
                pool_by_id.update({e.id: e for e in neighbors_added})
                ranked = sorted(((fused[i], e) for i, e in pool_by_id.items()), key=lambda x: (-x[0], x[1].id))
        if trace is not None:
            # Evidence reached only through a relation may share no words with the question, and the ranking above keeps only positive
            # similarities. Append it after the ranked items with score 0.0 instead of dropping it, so expansion has its intended effect.
            present = {e.id for _, e in ranked}
            extra = sorted((e for e in candidates if e.id not in present and any(v["kind"] == "entity-link" for v in vias[e.id])), key=lambda e: e.id)
            ranked = ranked + [(0.0, e) for e in extra]
        if request.layer_balance and len(ranked) > request.k:
            # Each requested layer with any ranked passage keeps at least one slot: the best passage of a layer missing from
            # the top k replaces the lowest-ranked passage of the layer that holds the most slots. Order inside the cut is kept.
            top = ranked[:request.k]
            present = {self._layer_of[e.id] for _, e in top}
            for name in layer_names:
                if name in present:
                    continue
                best = next(((s, e) for s, e in ranked[request.k:] if self._layer_of[e.id] == name), None)
                if best is None:
                    continue
                counts = Counter(self._layer_of[e.id] for _, e in top)
                crowd = max(counts, key=counts.get)
                victim = max(i for i, (_, e) in enumerate(top) if self._layer_of[e.id] == crowd)
                top = top[:victim] + top[victim + 1:] + [best]
                present.add(name)
                if trace is not None:
                    trace.setdefault("layer_balance", []).append({"layer": name, "promoted": best[1].id})
            ranked = top + [item for item in ranked if item not in top]
        text_signal = "token-overlap," if request.fusion == "rrf" else ""
        method = "token-overlap" if request.mode == Mode.lexical else f"rrf({text_signal}signed-char-trigram-256)"
        if request.backend in REMOTE_BACKENDS:
            method = f"rrf({text_signal}{request.backend.value}:{provider.settings.embedding_model})"
        if trace is not None and request.rank_links:
            method = method[:-1] + ",graph-reach)"
        if trace is not None and trace.get("context_mode") == "soft":
            method = method[:-1] + ",soft-context)"
        if request.layer_balance:
            method += "+layer-balance"
        if request.route_sources:
            method += f"+route{request.route_sources}"
        if request.neighbors:
            method += f"+neighbors{request.neighbors}"
        return {"mode": request.mode, "backend": request.backend, "embedding_usage": embedding_usage, "query": request.query, "context": request.context,
                "corpus_hash": self.corpus_hash, "synthetic": bool(self.corpus.get("synthetic", True)),
                "layers": layer_names, "layer_hashes": {n: self.layer_hashes[n] for n in layer_names if n != DOMAIN_LAYER},
                "exclude_sources": list(request.exclude_sources),
                "routing": routing, "neighbors_added": [e.id for e in neighbors_added],
                "method": method,
                **(trace or {}),
                "results": [{"score": s, "evidence": e.model_dump(), "source": self.source_of(e), "layer": self._layer_of[e.id],
                             **({"via": vias[e.id]} if trace else {})}
                            for s,e in ranked[:request.k]],
                "limitations": "Synthetic teaching corpus; ranking scores are not probabilities or scientific confidence. No generated answer or SDM execution."}
