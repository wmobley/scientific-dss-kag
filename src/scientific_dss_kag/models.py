from enum import StrEnum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mode(StrEnum):
    lexical = "lexical"
    hybrid = "hybrid"
    ontology = "ontology"
    kag = "kag"


class Backend(StrEnum):
    offline = "offline"
    openai = "openai"
    pgvector = "pgvector"  # query embedded live, corpus vectors read from PostgreSQL
    vista = "vista"        # query and corpus embedded by the user-run FlexServ endpoint (DSS_INFER_EMBEDDING_MODEL); cached locally


class InferBackend(StrEnum):
    offline = "offline"  # deterministic term matching, no model call
    tejas = "tejas"      # one gpt-oss-120b chat call through the configured OpenAI-compatible endpoint
    vista = "vista"      # one chat call to the user-run FlexServ endpoint (DSS_INFER_*)


class Expand(StrEnum):
    none = "none"
    relations = "relations"


class RetrievalRequest(StrictModel):
    query: str = Field(min_length=1, max_length=2000)
    mode: Mode = Mode.hybrid
    backend: Backend = Backend.offline
    k: int = Field(default=3, ge=1, le=128)  # raised from 20 on 2026-11-17 (rerank candidates) and to 128 on 2026-11-18 (the rerank route's limit)
    context: list[str] = Field(default_factory=list, max_length=15)
    # Ontology mode only (rejected elsewhere by the retriever): follow relations from entities named in the question,
    # and infer the context classes instead of requiring the caller to name them.
    expand: Expand = Expand.none
    expand_depth: int = Field(default=1, ge=1, le=2)
    entities: list[str] = Field(default_factory=list, max_length=10)
    infer_context: bool = False
    infer_backend: InferBackend = InferBackend.offline
    # Opt-in: fuse graph reach (evidence linked to entities reached by expansion) into the ranking as a third signal,
    # instead of appending link-only evidence at score 0.0. Requires expand: relations.
    rank_links: bool = False
    # Opt-in: with infer_context, use the inferred classes as a ranking boost over the whole reviewed pool instead of a hard
    # filter, so a wrong inference cannot hide the right passage (2026-11-17, after the first pilot run).
    soft_context: bool = False
    # Opt-in: when several layers are searched, guarantee each layer that has eligible passages at least one slot in the top k,
    # so a strongly seeded layer cannot crowd the other out of a cross-layer question (2026-11-17).
    layer_balance: bool = False
    # Knowledge layers to search: "domain" (the active decision domain) and/or shared layers such as "dss". Default: the
    # domain alone, so domain results are unchanged by the layers a server loads.
    layers: list[str] = Field(default_factory=lambda: ["domain"], min_length=1, max_length=5)
    # Source IDs whose passages are left out of the pool (for example the review a question was drawn from, so the answer
    # must come from the primary studies it cites). Unknown IDs are an error, so a typo cannot silently include a source.
    exclude_sources: list[str] = Field(default_factory=list, max_length=10)
    # Source IDs the pool is restricted to (the second stage of card-first retrieval: only the papers the card stage kept).
    # Empty = no restriction. Unknown IDs are an error (2026-11-18).
    only_sources: list[str] = Field(default_factory=list, max_length=32)
    # How the text signals are combined. "rrf" fuses token overlap and the vector score (the default, unchanged); "vector" ranks
    # by the vector score alone. Added when real embeddings on a 3,700-passage pool showed the length-normalized word-overlap
    # ranking dragging a good vector ranking down in the fusion (2026-11-17). Not for lexical mode.
    fusion: Literal["rrf", "vector"] = "rrf"
    # Paper-first (hierarchical) retrieval: score the shared layers' sources from their metadata (authors, title, venue, citation
    # key, opening passages) and their best-ranked passage, keep the top N, and rank passages inside them. Domain passages are
    # never routed out. 0 = off (2026-11-17).
    route_sources: int = Field(default=0, ge=0, le=10)
    # Neighbor expansion: the passages adjacent (by position in the source) to each top-k hit join the ranking as one more fused
    # signal, since results sections put the measurement and its interpretation in consecutive passages. 0 = off (2026-11-17).
    neighbors: int = Field(default=0, ge=0, le=3)

    @field_validator("layers")
    @classmethod
    def layer_names(cls, values):
        import re
        out = []
        for v in values:
            if not isinstance(v, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", v):
                raise ValueError("layers must be lowercase layer names such as 'domain' or 'dss'")
            if v not in out:
                out.append(v)
        return out

    @field_validator("query")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("query must contain non-whitespace text")
        return value.strip()

    @field_validator("context")
    @classmethod
    def known_context(cls, values):
        from .retrieval import CONCEPTS
        if any(v not in CONCEPTS for v in values):
            raise ValueError("context must contain known ontology class names")
        return sorted(set(values))


    @field_validator("entities")
    @classmethod
    def bounded_entities(cls, values):
        if any(not v.strip() or len(v) > 300 for v in values):
            raise ValueError("entities must be nonblank IDs of at most 300 characters")
        return sorted(set(values))


class Link(StrictModel):
    """One evidence-to-entity link. Only reviewed links affect retrieval."""
    evidence_id: str = Field(min_length=1, max_length=200)
    entity: str = Field(min_length=1, max_length=300)
    status: str = Field(pattern=r"^(candidate|reviewed)$")
    reviewer: str | None = Field(default=None, max_length=200)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def reviewed_needs_a_person(self):
        if self.status == "reviewed" and not (self.reviewer and self.reviewer.strip() and self.date):
            raise ValueError("a reviewed link needs a reviewer and a date")
        return self


class Evidence(StrictModel):
    id: str
    source_id: str
    source_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    passage: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    concepts: list[str]
    review_status: str = Field(pattern=r"^(candidate|reviewed)$")
    origin: str


class Pathway(StrictModel):
    objective: str = Field(default="", max_length=2000)
    information_needs: list[str] = Field(default_factory=list, max_length=20)
    alternatives: list[str] = Field(default_factory=list, max_length=20)
    uncertainties: list[str] = Field(default_factory=list, max_length=20)
    evidence_ids: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("information_needs", "alternatives", "uncertainties", "evidence_ids")
    @classmethod
    def bounded_items(cls, items):
        if any(len(item) > 2000 or not item.strip() for item in items):
            raise ValueError("items must be nonblank and at most 2000 characters")
        return items


class EvaluationRequest(StrictModel):
    k: int = Field(default=3, ge=1, le=20)


CAPABILITIES = ("factual", "citation_tracing", "contradiction", "applicability", "requirement_translation", "provenance", "cross_layer")


class AnswerCase(StrictModel):
    """One answer-level benchmark case. Backward compatible with the retrieval benchmark (id, query, context, expected_ids);
    the other fields drive answer scoring. `supporting_ids` defaults to `expected_ids`."""
    id: str = Field(min_length=1, max_length=100)
    query: str = Field(min_length=1, max_length=2000)
    context: list[str] = Field(min_length=1, max_length=15)
    expected_ids: list[str] = Field(default_factory=list, max_length=50)
    # Source-level gold (2026-11-18): the corpus sources (papers) the answer must draw on, for questions drafted from a review
    # paragraph whose citations name the papers but not the passages. A case needs expected_ids or expected_sources.
    expected_sources: list[str] = Field(default_factory=list, max_length=50)
    capability: Literal[CAPABILITIES] = "factual"
    supporting_ids: list[str] = Field(default_factory=list, max_length=50)
    limiting_ids: list[str] = Field(default_factory=list, max_length=50)
    expected_status: Literal["answered", "abstained"] = "answered"
    adversarial: bool = False
    entities: list[str] = Field(default_factory=list, max_length=10)
    layers: list[str] = Field(default_factory=lambda: ["domain"], min_length=1, max_length=5)
    exclude_sources: list[str] = Field(default_factory=list, max_length=10)
    rubric: str = Field(default="", max_length=500)

    @field_validator("context")
    @classmethod
    def known_context(cls, values):
        from .retrieval import CONCEPTS
        if any(v not in CONCEPTS for v in values):
            raise ValueError("context must contain known ontology class names")
        return sorted(set(values))

    @field_validator("layers")
    @classmethod
    def layer_names(cls, values):
        return RetrievalRequest.layer_names(values)

    @model_validator(mode="after")
    def defaults_and_consistency(self):
        if not self.expected_ids and not self.expected_sources:
            raise ValueError("a case needs expected_ids or expected_sources")
        if set(self.expected_sources) & set(self.exclude_sources):
            raise ValueError("an expected source cannot also be excluded from retrieval")
        if not self.supporting_ids:
            self.supporting_ids = list(self.expected_ids)
        if set(self.supporting_ids) & set(self.limiting_ids):
            raise ValueError("an evidence ID cannot be both supporting and limiting")
        if self.expected_status == "abstained" and not self.adversarial:
            raise ValueError("an expected abstention is an adversarial case")
        if self.capability == "cross_layer" and len(self.supporting_ids) != 2:
            raise ValueError("a cross_layer case has exactly two supporting passages: one dss, one domain")
        return self
