# Decision Pathways ontology

Version 0.2.0. Source of truth: [`ontology/decision-pathways.ttl`](../ontology/decision-pathways.ttl) (OWL, 21 classes, 22 object properties including `about` and `guides`, 10 datatype properties) and [`ontology/shapes.ttl`](../ontology/shapes.ttl) (SHACL). The namespace `https://example.org/scientific-dss/decision-pathways#` (prefix `dp:`) is a **placeholder**. IRIs are identifiers, not fetch endpoints, and need a versioned migration before any durable publication.

The ontology is deliberately small and flat. It has no subclass hierarchy, no disjointness axioms and no imports. Nothing here relies on an OWL reasoner, and `rdfs:domain`/`rdfs:range` are documentation, not enforced constraints.

## What the ontology is for

It names the things a scientific decision depends on, and the links between them, so that evidence can be tagged and filtered by what it is about:

```
a decision problem needs information -> a method addresses it -> a model implements the method
-> the model needs datasets and variables -> the model is validated -> evidence supports claims
```

## Two knowledge layers, one ontology (0.2.0)

Since 2026-11-16 the testbed holds two kinds of knowledge with the same classes:

| Layer | Holds | Scope | Where |
|---|---|---|---|
| `domain` | domain methods, models, interventions, datasets, variables (the decision chain below) | one active domain | `domains/<name>/`, unchanged |
| `dss` | generalized DSS knowledge: presentation (figures, interfaces, adaptive guidance), decision-analytic methodology (multi-objective optimization, MCDA), process (iterative design, stakeholder engagement) | shared by every domain | `knowledge/dss/` (redistributable text, committed) merged with `$DSS_DATA_DIR/knowledge/dss/` (local text) |

The 0.2.0 classes form a layer-neutral evidence-to-guidance chain: a `Publication` (review, primary study or report; `attributes.kind`) `cites` other publications and `reports` a `Finding`, which `findingSupports` or `contradicts` a `ScientificClaim`, which `justifies` a `Guidance` (`attributes.topic`: presentation, methodology, process). A guidance `appliesUnder` an `ApplicabilityCondition`, `derivesRequirement` a `Requirement`, and `guides` an `Artifact`, `ScientificMethod`, `ComputationalModel` or `Dataset`. The same chain holds a visualization principle, a MOO practice or a groundwater modelling convention; what differs is the layer, not the class. Multi-objective optimization is a `ScientificMethod` entity in the `dss` layer, exactly as finite-difference flow is one in the groundwater domain.

```mermaid
flowchart LR
  classDef new fill:#fff4d6,stroke:#b8860b,stroke-dasharray:5 3
  Pub["Publication<br/>kind: review | primary | report"]:::new -->|cites| Pub2[Publication]:::new
  Pub2 -->|reports| F[Finding]:::new
  F -->|findingSupports / contradicts| SC[ScientificClaim]
  Ev[Evidence] -->|supports| SC
  Ev -.->|about| Pub
  SC -->|justifies| G["Guidance<br/>topic: presentation | methodology | process"]:::new
  G -->|appliesUnder| C["ApplicabilityCondition<br/>phase · classes · user_characteristics · component"]:::new
  G -->|derivesRequirement| Rq[Requirement]:::new
  G -->|guides| Art[Artifact]:::new
  G -->|guides| SM["ScientificMethod (dss layer)<br/>e.g. multi-objective optimization"]
```

`dss` edges stay inside the layer. The bridge to a domain is `ApplicabilityCondition.attributes.classes` (class names such as `Alternative`), never an edge to a domain instance, so the layer never depends on one domain. `GET /guidance?phase=&class=&component=` reads this chain (see below).

## Class and relation map (decision chain, unchanged since 0.1.0)

```mermaid
flowchart LR
    DP[DecisionPathway] -- formulates --> DPr[DecisionProblem]
    DPr -- hasObjective --> Obj[Objective]
    DPr -- considers --> Alt[Alternative]
    DPr -- hasStakeholder --> Sh[Stakeholder]
    DPr -- hasUncertainty --> Unc[Uncertainty]
    DPr -- needsInformation --> IN[InformationNeed]
    IN -- addressedBy --> SM[ScientificMethod]
    SM -- hasAssumption --> As[Assumption]
    SM -- implementedBy --> CM[ComputationalModel]
    CM -- requiresDataset --> Ds[Dataset]
    CM -- requiresVariable --> SV[ScientificVariable]
    CM -- evaluatedBy --> VA[ValidationActivity]
    Ev[Evidence] -- supports --> SC[ScientificClaim]

    classDef prov fill:#fde8c8,stroke:#b8741a
    class Ev prov
```

`Evidence` (orange) is the only class that carries provenance fields and the only one used as a record type by the application. Evidence reaches the chain through its `concepts` tags and through reviewed `about` links to entities (see Evidence links and entities).

### Classes

| Class | Meaning |
|---|---|
| `DecisionProblem` | A bounded decision question and its context. |
| `Stakeholder` | An actor affected by or participating in a decision. |
| `Objective` | A desired outcome used to assess alternatives. |
| `Alternative` | A possible course of action. |
| `Uncertainty` | A stated limitation or unresolved aspect of knowledge. |
| `InformationNeed` | Information required to address a decision question. |
| `ScientificMethod` | A scientific analytical procedure. |
| `ComputationalModel` | A computational implementation of a scientific method. |
| `Dataset` | An identified collection of observations or derived data. |
| `Evidence` | A passage with source-integrity metadata. **Not proof of scientific truth.** |
| `ScientificClaim` | An assertion whose evidential and review status must be assessed. |
| `ScientificVariable` | A named scientific quantity, aligned to an external vocabulary (SVO) only after human review. |
| `Assumption` | A condition under which a method or claim is considered applicable. |
| `ValidationActivity` | An activity assessing a model, dataset, claim or pathway. |
| `DecisionPathway` | A project-specific connection between objectives, information needs and alternatives. |
| `Publication` (0.2.0) | A review, primary study or report that passages come from; `attributes.kind` says which. |
| `Finding` (0.2.0) | An empirical result reported by a publication. |
| `Guidance` (0.2.0) | An actionable recommendation justified by claims; `attributes.topic` is presentation, methodology or process. |
| `ApplicabilityCondition` (0.2.0) | Where a guidance applies: `attributes.phase` (Identification, Development, EvaluationChoice), `classes`, `user_characteristics`, `component`. |
| `Requirement` (0.2.0) | A testable requirement derived from a guidance, with acceptance criteria in its label. |
| `Artifact` (0.2.0) | A thing a DSS produces or presents: figure, dashboard, legend, report, agent recommendation. |

### Object properties

| Property | Domain → Range |
|---|---|
| `hasObjective` | DecisionProblem → Objective |
| `considers` | DecisionProblem → Alternative |
| `hasStakeholder` | DecisionProblem → Stakeholder |
| `hasUncertainty` | DecisionProblem → Uncertainty |
| `needsInformation` | DecisionProblem → InformationNeed |
| `addressedBy` | InformationNeed → ScientificMethod |
| `implementedBy` | ScientificMethod → ComputationalModel |
| `hasAssumption` | ScientificMethod → Assumption |
| `requiresDataset` | ComputationalModel → Dataset |
| `requiresVariable` | ComputationalModel → ScientificVariable |
| `evaluatedBy` | ComputationalModel → ValidationActivity |
| `supports` | Evidence → ScientificClaim |
| `formulates` | DecisionPathway → DecisionProblem |
| `about` | Evidence → any entity (application layer: see Evidence links and entities) |
| `cites` (0.2.0) | Publication → Publication |
| `reports` (0.2.0) | Publication → Finding |
| `findingSupports` (0.2.0) | Finding → ScientificClaim (distinct from `supports`, whose domain is Evidence) |
| `contradicts` (0.2.0) | Finding → ScientificClaim |
| `justifies` (0.2.0) | ScientificClaim → Guidance |
| `appliesUnder` (0.2.0) | Guidance → ApplicabilityCondition |
| `derivesRequirement` (0.2.0) | Guidance → Requirement |
| `guides` (0.2.0) | Guidance → `owl:Thing` in RDF; the application allows only `GUIDES_TARGETS` = Artifact, ScientificMethod, ComputationalModel, Dataset, in the same layer (`ANY_RANGE` in `entities.py`). `about` keeps the same RDF range but is never an edge. |

### Datatype properties

| Property | On | Type | Purpose |
|---|---|---|---|
| `sourceId` | Evidence | string | ID of the source document. |
| `sourceHash` | Evidence | string | SHA-256 of the source text (64 hex chars). |
| `passage` | Evidence | string | Exact passage text. |
| `start`, `end` | Evidence | integer | Character offsets of the passage in the source. |
| `reviewStatus` | Evidence | string | `candidate`, `reviewed` or `rejected` (SHACL). |
| `objective`, `informationNeed`, `alternative`, `uncertainty` | DecisionPathway | string | Free-text summaries used by pathway validation. |

The lower-case pathway strings are **not** the same as the object links. `objective` (a string on a `DecisionPathway`) does not create or identify an `Objective` node, and nothing translates one into the other.

## How the ontology is used at runtime

| Use | Where | What it does | What it does not do |
|---|---|---|---|
| **Concept tags** | `domains/<name>/corpus.json`, `retrieval.py` `CONCEPTS` | Each evidence record lists the class names it is about (e.g. `ScientificVariable`). Unknown or empty tags make the record invalid. | Tags are asserted by the corpus author, not inferred. |
| **Ontology-mode retrieval** | `POST /retrieve` with `mode: ontology` | Keeps *reviewed* evidence whose tags intersect the chosen classes (given as `context`, or inferred with `infer_context`), plus evidence reached through reviewed links (`expand: relations`), then ranks it (hybrid method). Every result says why it is included (`via`). | Class filtering is a tag filter, not reasoning. Expansion follows the six domain relations forward and the eight evidence-chain relations in both directions, to depth 1 or 2. See the next two sections. |
| **Pathway validation** | `POST /validate/pathway`, `validation.py` | Reports missing pathway fields and unknown or unreviewed evidence IDs. | It never claims scientific validity; that flag is always false in v0.1. |
| **Ontology browser** | `GET /ontology`, `browse.py` | Parses the Turtle file and lists classes and relations in the workbench. | Read-only. |
| **KAG schema** | `ontology/mappings/openspg/`, `scripts/compose_kag_schema.py` | Projects the classes and 13 relations into an OpenSPG schema so KAG's graph has typed entities. | See "Loss in the OpenSPG projection". |

## Evidence links and entities

Class tags say what *kind* of thing a passage is about. Links say *which one*. Each domain can have an instance layer:

- `catalog.json` holds the models (`ComputationalModel`) and variables (`ScientificVariable`). A model's `requires` list is read as `requiresVariable` edges.
- `entities.json` (optional) holds entities of the other classes and the edges between them. Each entity has an `id`, a `class`, a `label` and optional `aliases`.
- `links.json` (optional) holds `{evidence_id, entity, status}` records, where `status` is `candidate` or `reviewed`. Only reviewed links affect retrieval.

Links are kept apart from `corpus.json` on purpose. The corpus hash covers `corpus.json`, so editing a link there would invalidate stored pgvector vectors, and a link is reviewed separately from the passage it describes.

Everything is checked when the corpus loads, and a failure stops loading (like tampered evidence does):

- an edge must use a real relation, and its two entities must be of that relation's domain and range class (so `requiresVariable` runs only from a `ComputationalModel` to a `ScientificVariable`); `guides` is the one exception and is checked against its target allowlist instead;
- an entity's `attributes` must use the vocabulary its class allows (`kind`, `topic`, `phase`, `classes`, `user_characteristics`, `component`); these are validated in Python only and are invisible to SHACL and the OpenSPG mapping;
- a link must name real evidence and a real entity, and the entity's class must appear in that evidence record's `concepts` tags, so tags and links cannot disagree. This means linking a passage to an entity of a class it is not tagged with needs a tag change first, which changes the corpus hash;
- duplicate entity IDs and duplicate links are rejected.

`GET /entities` shows a domain's entities, edges and links (read-only). The groundwater-subsidence domain has a pilot of 19 entities, 21 edges and 18 links. The links were drafted by the assistant. On 2026-11-10 Will Mobley reviewed 14 of the 18 (the links of `ev-gw-modflow`, `ev-gw-drawdown` and `ev-gw-observations`); the 4 for `ev-gw-decision` are still `candidate`. **A link affects retrieval only once a person marks it reviewed.** Use `scientific-dss link-review --domain groundwater-subsidence --list` to see every link beside its passage, then `scientific-dss link-review --domain groundwater-subsidence --evidence-id ev-gw-modflow --status reviewed --reviewer "<your full name>"` to approve all of one passage's links (add `--entity <id>` for one link; `--status candidate` undoes it). A reviewed link must carry a reviewer and a date. Fixture entities and edges are synthetic teaching data, not a claim that a real model requires a variable.

## Relation expansion

`expand: relations` (ontology mode only) widens which evidence is eligible by following relations from the entities named in the question.

1. **Seeds.** Entities whose label or alias occurs in the question as whole, contiguous words, plus any IDs passed in `entities`. Matching is exact: "heads" does not match "head". Add an alias to cover other wordings.
2. **Traverse** forward along `requiresVariable`, `requiresDataset`, `hasAssumption`, `implementedBy`, `addressedBy` and `evaluatedBy`, and (since 2026-11-18) in both directions along the evidence-chain relations `cites`, `reports`, `findingSupports`, `contradicts`, `justifies`, `appliesUnder`, `derivesRequirement` and `guides`, to `expand_depth` (1 by default, at most 2). So a question that names a claim reaches the findings behind it at depth 1 and their publications at depth 2. The remaining relations are not followed; in particular a decision problem does not expand to its information needs.
3. **Eligible evidence** is the evidence with a reviewed link to a seed or an expanded entity, together with the class-filtered evidence if `context` was given. If nothing is seeded and no context is given, the result is empty. It does not widen to the whole corpus.
4. **Ranking** is unchanged by default (hybrid). Relation-linked evidence that shares no words with the question is appended after the ranked items with score `0.0`, so it is not dropped. With `rank_links: true` (opt-in since 2026-11-16, requires `expand: relations`) graph reach becomes extra rankings fused like the other two: one orders every link-reached passage by reach depth, and a second (2026-11-17) holds only passages linked directly to an entity named in the question, so direct evidence outranks depth-2 reach; the response `method` then ends in `,graph-reach)`.

The response lists `seeds` and `expanded` (with the path taken) and every result carries `via`, such as `{"kind": "entity-link", "entity": "...:variable:groundwater-head", "path": [{"from": "...:model:modflow6", "relation": "requiresVariable", "to": "..."}]}`. Expansion changes eligibility only; it does not boost scores. Whether it improves retrieval has not been measured.

## Knowledge layers at query time

A `Retriever` loads the active domain plus the layers its `domain.json` declares under `layers` (default: every layer under `knowledge/`). `/retrieve` searches the domain alone unless the request names layers (`"layers": ["dss", "domain"]`), so domain results and benchmarks are unchanged by the layers a server loads. Each result carries its `layer`; responses and `/health` report `layer_hashes` beside the unchanged `corpus_hash`. Remote embedding backends (`openai`, `pgvector`) refuse layer requests (`layers_unsupported_for_backend`): per-layer vector indexes are a follow-up. `GET /entities?layers=domain,dss` lists the merged graph; `GET /corpus` lists each layer's sources.

With several layers in a request, `layer_balance: true` (opt-in, 2026-11-17) guarantees each layer that has any ranked passage at least one slot in the top `k`, replacing the lowest-ranked passage of the layer that holds the most slots; the response lists what was promoted under `layer_balance` and the `method` ends in `+layer-balance`. It exists because a strongly seeded layer entity (eight passages linked to "highlighting") pushed the only groundwater passage out of a cross-layer question's top 8 in the first pilot.

`fusion` (2026-11-17) chooses how the text signals combine: `rrf` (default) fuses the token-overlap ranking with the vector ranking as before; `vector` ranks by the vector alone, for use with a real embedding backend, where the length-normalized word-overlap heuristic written for five-passage synthetic corpora pulls a good vector ranking down (measured in verification.md). The graph and class rankings are fused on top of either.

`route_sources: N` (opt-in, 2026-11-17) is paper-first retrieval: the shared layers' sources are scored by reciprocal-rank fusion of their metadata overlap with the question (authors, title, venue, citation key and the opening passages, from the source record) and the rank of their best passage in the text rankings; the top N sources are kept and passages are ranked inside them. Domain passages are never routed out. The response lists the kept sources and their scores under `routing`. `neighbors: N` (opt-in) adds the passages adjacent (by position in the source) to the top three hits as one more fused ranking at half weight, listed under `neighbors_added`; results sections put a measurement and its interpretation in consecutive passages. Both exist because the recall curve on real embeddings showed the gold inside the right paper but outside the top 8; the measurements are in `docs/reports/`.

The model-backed retrieval strategies (`strategies.py`: `decompose`, `iterate`, `rerank`, and `xrerank` through a cross-encoder the job serves) are not request options. They wrap the retriever in `answer-eval` configurations and spend one chat call on the user's Vista endpoint per question; the retriever stays offline.

`exclude_sources` (opt-in, 2026-11-17) leaves every passage of the named sources out of the pool for one request, and the response echoes the list. It exists for held-out evaluation: a question drawn from a review is answered from the primary studies the review cites, with the review itself excluded, so retrieval cannot succeed by finding the sentence the question was written from. Naming a source with no reviewed passage in the searched layers is an error. A benchmark case carries the same field, and the gold gate refuses gold that lies inside an excluded source.

`GET /guidance?phase=&class=&component=&k=` (and `scientific-dss guidance`) returns the `Guidance` entities whose `appliesUnder` conditions match every given parameter (an omitted parameter matches anything; an absent attribute matches anything), ranked by parameters matched explicitly, then reviewed links, then label. Each item carries its conditions, requirements, `guides` targets, the reviewed passages linked to it and its chain, and the chain itself, walked inbound over `justifies`, `findingSupports`, `contradicts`, `reports` and `cites` (`EntityGraph.walk(..., direction="in")`; query expansion stays forward-only). No model call. A match means a person recorded that the guidance applies here, not that it is scientifically settled.

## Context inference

`infer_context: true` lets ontology mode work without the caller naming classes. `infer_backend` selects how:

| Backend | How | Cost |
|---|---|---|
| `offline` (default) | Matches the question's words against a short signal-word list per class (`CLASS_TERMS` in `context_inference.py`), keeping at most 4. | None. |
| `tejas` | One `gpt-oss-120b` chat call through the configured endpoint (or the local gateway). | One model call on the shared pool. |
| `vista` | One chat call to the user-run FlexServ endpoint (`DSS_INFER_BASE_URL`, `DSS_INFER_MODEL`, `DSS_INFER_API_KEY`). | One call on your own allocation. |

A model reply is parsed for class names and only names from the 21 classes survive. A model that ignores the format, adds markdown or truncates can at worst pick the wrong classes. If the question names an entity (with `expand`), that entity's class is added.

**Soft mode (2026-11-17).** `soft_context: true` (with `infer_context`) turns the inferred classes into a ranking boost over the whole reviewed pool instead of a hard filter: every passage stays eligible, class matches gain one more ranking in the fusion, the response says `context_mode: "soft"` and its `method` ends in `,soft-context)`. The first pilot showed the hard filter abstaining on two cases by excluding the right passages while the pool stayed above `k`; soft mode cannot lose recall that way, at the cost of less focus.

**Safety.** The response always shows `inferred_context` (class, score, method), `context_applied` and `fallback`. The inferred filter is dropped, and every reviewed passage is searched instead, when no class is found (`no_confident_classes`), the filter selects fewer than `k` items (`pool_smaller_than_k`), or a model backend fails (`classifier_unavailable`). A caller-supplied `context` always wins and no inference runs. A backend that is not configured is an explicit error (`vista_unavailable`); one that fails mid-request is not.

**Measuring it.** `scientific-dss infer-eval --infer-backend offline|tejas|vista` scores a backend on `experiments/benchmarks/context-inference-gold.json` (20 questions). The assistant drafted the gold classes from the question wording, and Will Mobley reviewed them on 2026-11-10 (five questions extended, the rest accepted). They measure class inference only, not retrieval quality, they are all about groundwater, and 20 questions cannot rank two good backends. On the reviewed set the offline matcher scored macro precision 0.76 and macro recall 0.55 with the 15 classes of 0.1.0; after the six 0.2.0 classes and their signal words were added (2026-11-16) it scores macro precision 0.725 and macro recall 0.55, with 3 empty predictions and 5 exact matches (untuned; re-recorded, not tuned). The `tejas` and `vista` scores have not been measured.

## Validation layers

Three independent checks guard evidence. Each answers a different question.

| Layer | Checks | Misses |
|---|---|---|
| **SHACL** (`shapes.ttl`) | `Evidence` has exactly one of each provenance field, a 64-hex `sourceHash`, `start < end`, and a `reviewStatus` in {candidate, reviewed, rejected}. `DecisionPathway` has at least one of each summary string. | It cannot match hashes or spans against the source, and it cannot judge truth. |
| **Application** (`retrieval.py` `validate_evidence`) | The source exists, its SHA-256 equals `source_hash`, offsets are in range, the passage text equals the source slice, and every concept tag is a known class. | Whether the passage supports any claim. |
| **Human review** | `reviewStatus` / `review_status` becomes `reviewed`; crosswalk entries are accepted by a named person. | Everything outside the reviewer's expertise. |

Only `reviewed` evidence is eligible for ontology retrieval, KAG citation resolution and cited answers. `candidate` evidence is browsable but never returned. Two small mismatches to know about:

- SHACL permits `rejected`; the Pydantic `Evidence` model accepts only `candidate` or `reviewed`.
- `ontology/examples/valid.ttl` and `invalid.ttl` are the SHACL test pair; `tests/test_ontology.py` runs them.

## Loss in the OpenSPG projection

[`decision-pathways.schema`](../ontology/mappings/openspg/decision-pathways.schema) turns every class into an OpenSPG `EntityType` with one property, `description` (`Text`, indexed `TextAndVector`), and keeps the object properties as directed relations (`guides` is projected as four relations, one per allowed target type; entity attributes and the layer are not projected). [`mapping.json`](../ontology/mappings/openspg/mapping.json) records the mapping and what is lost.

```mermaid
flowchart LR
    TTL[decision-pathways.ttl<br/>OWL + SHACL] -->|hand-written projection| SCH[decision-pathways.schema<br/>15 EntityTypes, 13 relations]
    SCH -->|compose_kag_schema.py<br/>appends to KAG scaffold schema| KS[Project schema<br/>generic KAG types + ours]
    KS -->|knext schema commit| SPG[(OpenSPG server<br/>+ Neo4j)]
    TTL -.->|stays canonical| APP[Application layer<br/>provenance, review status, hashes]
```

| Kept | Dropped |
|---|---|
| 15 classes as entity types. 13 directed relations. | OWL domain/range semantics. SHACL constraints (cardinality, datatype, `sh:in`). |
| A `description` text field with text and vector indexes. | All provenance literals: `sourceId`, `sourceHash`, `passage`, `start`, `end`, `reviewStatus`. The four pathway summary strings. |

Consequences:

- **KAG does not know our provenance.** KAG keeps our evidence ID as the chunk ID. The hash, offsets and review status come back from our own corpus when `kag_adapter.py` resolves each citation. Any unknown, candidate or altered reference rejects the whole result.
- **The graph is populated by KAG's extractor, not from the ontology.** KAG's schema-free extractor builds entities from the passages. In the live run on the synthetic groundwater corpus (4 passages, 114 entities) many were typed with our classes: 27 `ScientificVariable`, 16 `ComputationalModel`, 10 `ScientificMethod`, 3 `DecisionProblem`. No typed relation chain such as `InformationNeed → ScientificMethod → ComputationalModel` has been recorded as queried yet. See [verification.md](verification.md).
- **The scaffold is extended, not replaced.** KAG's own generic types (`Concept`, `Event`, `Others`, …) stay, because its extractor depends on them. Our namespace line is dropped because the project namespace (e.g. `GwSubsidence`) is fixed at project creation.

## External vocabularies

| Vocabulary | Role | State |
|---|---|---|
| **DYNAMO model catalog** | Source of model and standard-variable records. Read-only HTTP client (`connectors.py`). | Anonymous read contract verified against the dev catalog on 2026-11-06. |
| **SVO** (Scientific Variables Ontology) | Identity for `ScientificVariable`. SVO URIs come from the catalog's `sameAs` links, not a separate lookup. | Fixture `svo_uri` values are null. Each crosswalk entry stays `unreviewed` until a person accepts it. |

The crosswalk (`domains/<name>/crosswalk.json`) holds candidate catalog matches with a confidence and rationale, plus a `review` block (`status`, `reviewer`, `date`, `accepted_catalog_id`). Only entries a person has accepted count as aligned. One candidate (`groundwater__drawdown`) has no SVO link in the catalog and must never be reported as SVO-aligned. At the time of writing **none of the 9 entries is accepted**; see [crosswalk-review.md](crosswalk-review.md) and the `scientific-dss crosswalk-review` command.

## Domains

A domain is a folder under `domains/` that instantiates the ontology for one subject.

| File | Contents |
|---|---|
| `domain.json` | Name, title, benchmark name and optionally `layers` (the knowledge layers to load; default all). |
| `corpus.json` | Sources (text, URI, license, origin) and evidence records with offsets, hash, concept tags and review status. |
| `catalog.json` | Fixture model and variable records. |
| `crosswalk.json` | Candidate catalog and SVO alignments with review state. |
| `pathway.json` | A worked `DecisionPathway`: objective, information needs, alternatives, uncertainties and evidence IDs. |

`groundwater-subsidence` is the domain used to verify KAG, pgvector and the catalog. `vector-borne-disease` is the species-distribution teaching domain and records gaps where the catalog has no counterpart. The bundled corpora are **synthetic**. The word "reviewed" on fixture records means eligible for the teaching demo, not expert-reviewed.

## Knowledge layers on disk

A layer is a folder under `knowledge/<name>/` with `layer.json`, `corpus.json` and optional `entities.json` and `links.json`; a user-local part at `$DSS_DATA_DIR/knowledge/<name>/` with the same files is merged in (IDs must be disjoint; they carry the prefixes `dk-`, `ev-dk-`, `urn:dss:`). `knowledge/dss/manifest.json`, `tags.json` and `authored-links.json` are the authoring inputs of `scripts/build_knowledge_layer.py`, which extracts passages from local PDFs, numbers them by position in the raw split (so IDs depend only on the PDF text, pinned by sha256), drops reference-list and header junk, promotes the tagged passages, and copies the authored links for the built sources while adding each linked entity's class to the passage's concepts. Writing inside the repository is refused unless every built source is marked redistributable. `scientific-dss link-review --layer dss` reviews a layer's links.

## Extending the ontology

1. Add the class or property to `ontology/decision-pathways.ttl`. Keep labels and comments, because the `/ontology` browser reads them.
2. Add the class name to `CONCEPTS` in `src/scientific_dss_kag/retrieval.py` and signal words to `CLASS_TERMS` in `context_inference.py`. `CONCEPTS` is hand-maintained; `tests/test_ontology.py` fails if it differs from the Turtle classes.
3. Add a shape to `ontology/shapes.ttl` if the class carries required properties, and a case to `ontology/examples/`.
4. Update `decision-pathways.schema` and `mapping.json`, then re-run `compose_kag_schema.py` and the schema commit for each KAG project. `compose_kag_schema.py` is idempotent and skips a project that already has the marker, so an existing project needs its schema section replaced by hand.
5. Bump `owl:versionInfo` and run `uv run pytest -q`.

## Known limitations

- Placeholder namespace (`example.org`).
- No class hierarchy. Review versus primary study is an attribute (`kind`), not a subclass. `guides` has an any-class RDF range bounded only by the application allowlist. Entity attributes are validated in Python and lost in the OpenSPG projection. `CONCEPTS` duplicates the class list (a test fails if they drift).
- Expansion follows six relations forward to depth 2 and does not boost scores; context inference with `offline` is a signal-word matcher with modest measured accuracy; neither has been shown to improve retrieval, and the corpus is far too small to show it.
- SHACL covers only `Evidence` and `DecisionPathway`.
- The OpenSPG projection is description-only, so ontology structure helps KAG's schema but not provenance or validation.
- Pathways are request-scoped and are not stored.
