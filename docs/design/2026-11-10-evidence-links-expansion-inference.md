# Evidence links, relation-based query expansion and context inference

## Status

Implemented (2026-11-10), except the live Vista run, with the deviations listed under Decisions. The user accepted all recommendations except the LLM question, which is in scope (Tejas plus a user-run Vista model). Items 1 to 3 are built and tested offline (369 tests pass); the ablation (item 4) is out of scope. The Vista and Tejas backends are tested against mocks only; the live Vista run waits until the user starts the job.

## Objective

Make the ontology do work at query time instead of only tagging passages:

1. **Evidence links.** Evidence records say which specific model, dataset, variable, assumption or other chain entity they are about, so evidence is addressable from a decision.
2. **Relation expansion.** A question about a model also retrieves evidence about the things that model requires (variables, datasets, assumptions), by following the ontology's relations.
3. **Context inference.** Ontology mode no longer requires the caller to supply class names. The system infers them from the question, shows what it inferred, and falls back safely when unsure.

## User need

From the 2026-11-10 discussion: today `ontology` mode is a class-tag filter over caller-supplied classes. Only 2 of the 13 relations are even partly represented in data (`requires` in the catalog fixtures), none is used when searching, evidence has no instance-level link into the decision chain, and a student must already know the class names. The user asked to implement and test items 1 to 3.

## Current code/system summary

- `Evidence` (`models.py`) has `concepts` (class names only), `review_status` (`candidate|reviewed`), and provenance fields. `retrieval.py` `Retriever.retrieve` filters reviewed evidence by `set(e.concepts) & set(request.context)` in ontology mode, then ranks with reciprocal rank fusion (lexical plus vector). `context` is validated against the hand-kept `CONCEPTS` set. Ontology mode raises `ValueError` if `context` is empty.
- `domains/<name>/catalog.json` already holds fixture models with a `requires` list of fixture variable IDs (e.g. MODFLOW 6 requires groundwater head, hydraulic conductivity, pumping rate). This is the only instance-level relation data today.
- `domains/<name>/crosswalk.json` maps fixture records to DYNAMO catalog IDs (and SVO URIs for variables). **No entry is accepted**, so no catalog alignment is verified. `crosswalk.aligned()` returns only accepted entries.
- `connectors.CatalogClient` reads only `/models` and `/standardvariables` (first pages, normalized to id, label, description, SVO URIs). The DYNAMO OpenAPI (`modflow-suite/monorepo/model-catalog-api/openapi.yaml`) also defines `/modelconfigurations`, whose records carry `hasInputVariable`, `hasOutputVariable`, `hasParameter` and `hasInput`. **Not yet read against the live dev catalog**; which endpoint links a model to its configurations and whether anonymous reads cover them is unverified.
- KAG mode is separate: it consumes only the schema projection and our evidence IDs. This spec does not change KAG.
- The groundwater corpus has 5 evidence records (4 reviewed, 1 candidate); the vector-borne-disease corpus is similar in size. Benchmarks have 4 cases and saturate.

## Proposed design

### 1. Evidence links (`about`)

**Ontology.** Add `dp:about` (ObjectProperty, domain `dp:Evidence`, range `owl:Thing`) to `ontology/decision-pathways.ttl`. It points from an evidence record to an *entity*, an instance of one of the chain classes. Add an optional SHACL property shape on `dp:EvidenceShape` (`sh:path dp:about`, no `minCount`).

**Entities.** Introduce an instance layer per domain:
- Models and variables stay in `catalog.json` (class `ComputationalModel` / `ScientificVariable`, ID is the fixture ID).
- A new optional `domains/<name>/entities.json` holds instances of the other chain classes and the edges between entities:
  ```json
  {"entities": [{"id": "urn:example:assumption:preconsolidation-head", "class": "Assumption", "label": "..."}],
   "edges": [{"from": "urn:example:method:fd-flow", "relation": "hasAssumption", "to": "urn:example:assumption:preconsolidation-head"}]}
  ```
  Edges from `catalog.json` `requires` are read as `requiresVariable` edges, so nothing is duplicated.

**Evidence record.** New optional field:
```json
"about": [{"entity": "urn:example:model:modflow6", "status": "reviewed"}]
```
`status` is `candidate|reviewed`, mirroring evidence. Only `reviewed` links are used by retrieval or expansion. Validation (application layer, extending `validate_evidence`): every `entity` resolves in `catalog.json` or `entities.json`; the entity's class must appear in the evidence record's `concepts` (tags and links cannot disagree); no duplicate entity per record.

**Browse and API.** `GET /corpus` and `GET /ontology` include the links and entities read-only. No new write path; links are authored in the corpus file or, later, in the admin flow (not in this change).

### 2. Relation expansion

**Request.** New optional field on `RetrievalRequest`: `expand` with `"none"` (default) or `"relations"`, and `expand_depth` (1 default, max 2). Valid with `mode: ontology` only; an error with other modes, like `context` today.

**Algorithm** (`expansion.py`, pure functions, offline):
1. **Seed entities.** Entities whose normalized label appears in the normalized query (token-boundary match), plus entities named in a new optional `entities` request field. No model call.
2. **Traverse.** Follow edges up to `expand_depth` along an allowlist: `requiresVariable`, `requiresDataset`, `hasAssumption`, `implementedBy`, `addressedBy`, `evaluatedBy`. Direction is forward only in v1.
3. **Candidate pool.** Union of (a) the existing class-filtered pool (when `context` is given) and (b) reviewed evidence with a reviewed `about` link to any seed or expanded entity. If neither context nor seeds produce anything, return the usual error or empty result; never silently widen to the whole corpus.
4. **Rank.** The existing hybrid ranking over the pool. Seeds and expansions do not change the score in v1 (no boost), only eligibility.
5. **Explain.** Each result carries `via`: `{"entity": ..., "path": ["modflow6", "requiresVariable", "groundwater-head"]}` or `"class-filter"` or `"query-match"`. The response also lists `seeds` and `expanded`.

**DYNAMO.**
- *Phase A (this change, offline):* edges come from the fixture catalog's `requires`. Catalog IDs are attached to entities only through **accepted** crosswalk entries (`crosswalk.aligned()`); unreviewed candidates never create or alter edges.
- *Phase B (not committed here):* extend `CatalogClient` to read `/modelconfigurations` and derive `requiresVariable` edges from `hasInputVariable`. This needs a verification step first (see Open questions) and the crosswalk to be reviewed. It is described so the Phase A data shape does not block it.

### 3. Context inference

**Request.** `context` stays supported. New optional `infer_context` (bool, default false). In ontology mode with empty `context` and `infer_context: true`, the system infers classes; with empty `context` and `infer_context` false, behavior is unchanged (422).

**Classifier** (`context_inference.py`):
- **Default, offline and free:** score each of the 15 classes against the question using the existing deterministic trigram vector and token overlap, against the class label, comment and a short synonym list kept in the ontology module (e.g. `ComputationalModel`: model, simulation, MODFLOW; `Dataset`: data, observations, measurements). Keep classes scoring above a threshold, at most 4.
- **LLM backends (`infer_backend`: `offline` default, `tejas`, `vista`)**, in scope by user decision. One chat call returns class names from the closed set of 15; the reply is parsed, every name is checked against `CONCEPTS`, and anything else is discarded (no strict-schema reliance: Tejas enforces `json_schema` on `/chat/completions` for gpt-oss-120b, but a small Vista model may not, so validation happens in our code either way). A call that fails, times out or returns nothing valid counts as "no confident classes" and triggers the fallback below; there is no retry. These backends spend model calls, so they require a localhost origin like the other paid routes.
  - **`tejas`:** `gpt-oss-120b` through the existing gateway, so the rate limit (shared 100 calls per minute across all Tejas users; gateway default 40) and call cap apply.
  - **`vista`:** the user's FlexServ (Transformers backend) deployment on Vista. Facts from the 2026-11-09/10 session that verified it (transcript `e4eaea57`):
    - Base URL `https://vista.tacc.utexas.edu:<port>`; the port was 60731 and **changes with each job**, so it is configuration, never code. Auth is a Bearer token (kept as `flex_serve_token` in the git-ignored `.env`); FlexServ also accepts an `x-flexserv-secret` header, which we do not use.
    - Routes we may call: `/v1/chat/completions` only (this feature needs no embeddings). FlexServ also exposes model management routes (`fetch`, `copy`, `unload`, `delete`); the client must be unable to reach them (path allowlist, like the gateway's `ALLOWED_ROUTES`).
    - `/v1/models` returns an empty list even when models are loaded; the real list is `/v1/flexserv/models/loaded`. The model name is therefore configured explicitly, not discovered.
    - The server does not enforce `response_format`/`json_schema`: replies may be wrapped in markdown fences or truncated. Our parser strips fences and validates against the closed class set. Chat accepts `enable_thinking` and `chat_template_kwargs`; thinking should be off for this short task.
    - Models seen: Qwen3.5-0.8B (0 of 6 valid JSON on extraction, 20 to 150 s per call), Qwen3-32B (valid JSON 4 of 4 on extraction, 44 to 76 s per call, loaded at about 66 GB of GPU memory), gpt-oss-20b (downloaded but cannot run on the server's Transformers version), Qwen3-Embedding-0.6B (embeddings, 1024 dimensions). These were results for long entity-and-relation extraction; classification returns a few class names, so the latency and quality are expected to differ and are to be measured, not assumed.
    - Which model is loaded now, and whether the job is still running, is unknown. Both change between sessions.
    - Because it is separate from Tejas, it has its own endpoint, key and limits (no shared 100-calls-a-minute pool). It is configured with `DSS_INFER_BASE_URL`, `DSS_INFER_MODEL` and `DSS_INFER_API_KEY`, all optional and unset by default. The host must be added to the allowlist in `settings.py` (`vista.tacc.utexas.edu`; it is not there today) and the connection must be https; the URL is never taken from a request. The token goes only to that host.
  - **Policy.** `policy.py` currently enforces one audited path to one allowlisted upstream. This change extends it to a second, explicitly configured inference endpoint through the same audited client module, with a test that no other module opens an HTTP client and that the Vista host is either loopback or allowlisted. Keys are never logged or returned.
  - **Comparison.** The same gold question set (grown to about 20 questions) scores all three backends on recall and precision of the gold classes, plus latency and calls used. This is the first measurement of whether an LLM beats the offline classifier for this task; it measures class inference only, not retrieval quality.

**Safety.**
- Inferred classes are applied as a union filter.
- If no class clears the threshold, or the filtered pool has fewer than `k` items, **fall back to the unfiltered reviewed pool** and say so.
- The response always includes `inferred_context: [{class, score, method}]`, `context_applied: bool`, and `fallback: null | "no_confident_classes" | "pool_smaller_than_k"`. A user can see and override what was inferred by passing `context` explicitly.

**Interaction with expansion.** Seeds from step 2.1 can also contribute classes (a matched model implies `ComputationalModel`) but do not need inference to run.

## Files likely affected

- `ontology/decision-pathways.ttl`, `ontology/shapes.ttl`, `ontology/examples/valid.ttl`, `invalid.ttl`
- `src/scientific_dss_kag/models.py` (link model, request fields), `retrieval.py` (pool building, `via`), new `expansion.py`, new `context_inference.py`, `domain.py` (load `entities.json`), `browse.py` (surface links and entities), `api.py` (route wiring, no new routes), `settings.py` (inference endpoint settings), `policy.py` (second audited endpoint), `.env.example`
- `domains/groundwater-subsidence/entities.json` (new), `corpus.json` (`about` links on the 4 reviewed records)
- `tests/test_expansion.py`, `tests/test_context_inference.py`, `tests/test_ontology.py`, `tests/test_retrieval.py`, `tests/test_browse.py`
- `docs/ontology.md`, `docs/architecture.md`, `docs/integrations.md`, `README.md`
- `static/workbench.js` (show `via`, `inferred_context`; small)

## API/schema changes

All additive and optional; defaults reproduce current behavior.
- `RetrievalRequest`: `expand`, `expand_depth`, `entities`, `infer_context`, `infer_backend`.
- `Evidence`: optional `about: list[Link]`.
- Retrieval response: `seeds`, `expanded`, `inferred_context`, `context_applied`, `fallback`, and per-result `via`.
- Ontology: `dp:about`; one new optional SHACL property. The OpenSPG projection and `mapping.json` are **unchanged** (KAG is out of scope); `mapping.json` `omitted` gains `about`.
- `CONCEPTS` is still hand-kept. A test will assert it equals the classes parsed from the Turtle file, so the two cannot drift silently.

## Data flow

```
question ──► [infer_context?] ──► classes ─┐
        └──► seed entities (label match) ─► traverse edges ─► expanded entities
                                             │                     │
corpus.evidence (reviewed) ──► class filter ─┴──► ∪ ◄── reviewed `about` links
                                                 │
                                          hybrid ranking ──► results + via + inferred_context
```

## Risks and tradeoffs

- **Authoring cost.** Links must be written and reviewed. On 5 passages this is trivial; at production scale it needs the triage workflow discussed separately. This change builds the mechanism, not the review process.
- **Links can be wrong.** A wrong `about` pulls irrelevant evidence into results. Mitigations: per-link `candidate|reviewed` status, class/tag consistency check, and `via` shown with every result.
- **Inference can hide the right evidence.** Mitigated by union semantics, thresholds, a pool-size fallback and a visible `inferred_context`. A bad classifier degrades to "search everything", not to silent loss.
- **Evaluation validity.** The existing benchmark states that ontology context is supplied independently of relevance judgments. With inference, benchmark gold classes must still be written before the classifier is tuned. We will not claim these features improve retrieval: with 5 passages every method saturates. A real comparison is the ablation (item 4), not part of this change.
- **Expansion is eligibility-only.** No boost means it can add noise; the boost is a later experiment.
- **Fixture edges are synthetic.** Phase A edges are teaching data and are labelled `origin: synthetic_fixture`. They are not a validated scientific claim that a model requires a variable.
- **A second LLM endpoint widens the policy surface.** The M2 rule is one audited path to one upstream. Mitigation: configuration only from the environment, loopback or allowlisted host, same client module, extended policy test, no key in logs or responses.
- **Vista is user-run and ephemeral.** The node may be down or its URL may change; that must degrade to the fallback, never an error that blocks search. A 0.8B model may classify poorly or ignore the closed set, which is why output is validated and why the comparison exists. Neither backend's quality is assumed.
- **Tejas is shared.** The `tejas` backend adds one call per question against a pool other people use, so 429s can occur; they follow the fallback and the gateway's existing pause behavior.
- **Catalog dependency.** Phase B needs a verified endpoint and an accepted crosswalk; neither exists today.
- **Schema drift between RDF, Pydantic and SPG** grows by one more place; the `CONCEPTS` equality test and the `mapping.json` note limit it.

## Alternatives considered

- **Per-class link fields** (`aboutModel`, `aboutVariable`, ...): rejected; 15 fields, harder to extend, same information.
- **Store edges in RDF and query with SPARQL:** rejected for v1; the app does not load the corpus as RDF, and adds a dependency for 5 passages. Revisit if the entity graph grows.
- **Always-on expansion:** rejected; opt-in keeps the benchmark and current behavior unchanged.
- **LLM-only inference:** rejected as the default; it costs calls and is not reproducible offline. Offered as an option.
- **Use the live catalog as the only edge source:** rejected for now; unverified endpoint, unreviewed crosswalk, and it would make tests depend on a network service.
- **Project `about` into the KAG schema:** deferred; KAG relations need a typed target and the KAG path is separately verified.

## Test plan

All offline; no network or paid calls.
- **Ontology/SHACL:** `about` valid and invalid examples; `CONCEPTS` equals the Turtle classes.
- **Validation:** unresolved entity, class not in `concepts`, duplicate link, and `candidate` link ignored by retrieval.
- **Expansion:** seed by label match (including no match, partial-word non-match), depth 1 and 2, allowlist enforcement, no widening when nothing seeds, `via` paths, deterministic ordering, `expand` rejected outside ontology mode, unreviewed crosswalk entries create no edges.
- **Inference:** labelled question-to-classes set (8 to 12 questions with gold classes written first), threshold and max-4 behavior, empty-result fallback, pool-smaller-than-k fallback, response always lists what was inferred, LLM backends with a stub transport (closed-set validation, invalid or empty reply falls back, timeout falls back, localhost-only, no retry, key never in output), the policy test for the second endpoint, and a gold set of about 20 questions scored per backend. An opt-in live smoke command (not run in CI) will send a few questions to each configured backend and report agreement with the gold classes.
- **Regression:** existing tests and the benchmark are unchanged with defaults; `/retrieve` responses without new fields are byte-compatible except additive keys.
- **Manual smoke:** run the workbench path against the groundwater corpus and record the commands and outputs in `docs/verification.md`. Not claimed as live-verified for KAG or the catalog.

## Documentation plan

Update `docs/ontology.md` (new property, entity layer, "how the ontology is used" table), `docs/architecture.md` (data flow), `docs/integrations.md` (Phase B status), README repository guide, and `docs/verification.md` (what was run). Also, per the DSO documentation rules, update `DSO-Architecture/docs/services/scientific-dss-kag.md` (new request fields in the API table); that checkout has unrelated unpushed work, so commit locally only and ask before pushing. Republish the review artifact.

## Rollout/rollback plan

Additive and default-off: no `expand`, no `infer_context`, no `about` means current behavior. Roll back by reverting the commit; existing corpora remain valid because every new field is optional. No data migration, no external writes, no change to KAG, pgvector or the catalog.

## Open questions

Resolved 2026-11-10 (see Decisions): per-link status; assistant drafts pilot links as `candidate`; LLM inference backends in scope; labels plus optional `aliases`; forward-only depth 1; Phase B catalog check scheduled after this change; KAG untouched.

Remaining after implementation:

1. **Vista, live run (deferred).** The user will start the Vista job when everything else is ready (2026-11-10). Until then the `vista` backend is built and tested against stubs only. At that point the user supplies the port and the loaded text model, confirms the token variable (proposed `DSS_INFER_API_KEY`, copied from `flex_serve_token`), and approves sending it to `vista.tacc.utexas.edu` for a few classification calls.
2. **Default backend.** Implemented as proposed: `infer_backend` defaults to `offline` even when Tejas is configured, so no question spends a call unless asked. Say so if you want `tejas` to be the default when a key exists.
3. **Gold set review.** Done 2026-11-10: Will Mobley reviewed the 20 questions in `experiments/benchmarks/context-inference-gold.json` (status `reviewed`). Five were extended (q08, q16, q17, q18, q19), q01, q04 and q20 were kept, and uncommented questions were accepted as drafted. A required-versus-acceptable split for arguable classes was proposed and not adopted.

## Decisions

- 2026-11-10: items 1 to 3 are in scope; the ablation (item 4) is separate (user: "Lets do 1-3").
- 2026-11-10: links carry their own `candidate|reviewed` status (user, recommended).
- 2026-11-10: the assistant drafts pilot links and entities as `candidate`; the user promotes them (user, recommended).
- 2026-11-10: seed matching uses labels plus an optional per-entity `aliases` list (user, recommended).
- 2026-11-10: expansion is forward-only, default depth 1 (user, recommended).
- 2026-11-10: schedule the live catalog read-only check (Phase B) after this change (user, recommended).
- 2026-11-10: KAG mode and the OpenSPG schema are untouched (user, recommended).
- 2026-11-10: **LLM inference backends are in scope**, replacing the recommendation to ship offline only. Tejas gpt-oss-120b through the gateway, and a small Vista model the user starts. The offline classifier stays as the default and the fallback (user: "we have tejas and we can spin up the vista model").
- 2026-11-10: Vista is set up later; implementation proceeds with Tejas and Vista backends tested by stub only, live Vista smoke deferred (user).
- 2026-11-10 (deviation): **links live in `domains/<name>/links.json`, not in `corpus.json`.** The corpus hash covers all of `corpus.json`, so a link field there would make every link edit invalidate the stored pgvector vectors and force a re-embed, and a link is reviewed separately from its passage. The `Evidence` model is unchanged; `links.json` records are `{evidence_id, entity, status}`. The class-must-be-in-concepts rule is kept.
- 2026-11-10 (deviation): added read-only `GET /entities` (the spec said `/corpus` and `/ontology` would include links and entities). `/ontology` is domain-independent and cached, so it could not.
- 2026-11-10 (deviation): relation-linked evidence with no text overlap is appended after the ranked results with score 0.0. The existing ranker keeps only positive similarities and would have dropped exactly the evidence expansion adds.
- 2026-11-10 (deviation): `ScientificVariable` and the other unlinked classes need a matching concept tag before a link is allowed; this means the pilot cannot link `ev-gw-modflow` to the variables it mentions, because that passage is not tagged `ScientificVariable`. Retagging would change the corpus hash, so it is left for the user to decide.
- 2026-11-10 (deviation): the workbench page was not changed; the options are API and CLI only. Showing `via` and `inferred_context` in the page is a follow-up.
- 2026-11-10 (implementation note): `needsInformation` is not in the expansion allowlist, as the spec lists it, so a decision problem does not expand to its information needs. If decisions should expand, add it to `EXPANSION_RELATIONS` in `entities.py`.
- 2026-11-10 (approval): the user approved reading the Vista key as `DSS_INFER_API_KEY` and sending it to `vista.tacc.utexas.edu` for classification calls (the `infer-eval` run and a few `/retrieve` requests). The FlexServ job (`761e6531-...-007`, Tapis tenant `public`, system `vista-test-nairr`) was still `QUEUED` at 18:55 UTC, so no live call has been made yet. The port and model come from the job's log once it starts.
- 2026-11-10 (addition): a `scientific-dss link-review` command (list with passages; record reviewed/candidate with reviewer and date) replaces hand-editing `links.json`, and a reviewed link now requires a reviewer and a date. Modelled on `crosswalk-review`.
- 2026-11-10 (gold set): reviewed by the user; five questions extended as above. On the reviewed set the untuned offline classifier scored macro precision 0.76 and macro recall 0.55 (3 of 20 empty, 5 exact). It was 0.71 and 0.57 on the unreviewed draft.
- 2026-11-10: additive, opt-in fields; Phase A edges from fixtures only.

## User feedback / decisions

2026-11-10: "3. no we have tejas and we can spin up the vista model. Lets plan on that. Your other recommendations are fine." Spec approved as amended above. Implementation followed. Still waiting on the user: review the pilot links and the gold questions, and run the live Vista step.
