# DSS agent, step 1: a read-only pathway advisor

## Status

Draft. Not approved. No code has been written.

## Objective

Let the ontology tell an agent what is still open in a decision pathway, so the agent can suggest the next retrieval instead of only answering one question. Step 1 is a read-only advisor: it reports gaps and suggests actions, and takes none.

## User need

The Decision Pathways Framework (Pierce et al., 2026) moves through Identification, Development, and Evaluation and Choice, with people deliberating throughout. The user wants the ontology to steer an agent toward the objective of the current phase:

- Identification: formalize the problem from stakeholder narratives and data.
- Development: identify the models and data the problem needs.
- Evaluation and Choice: evaluate interventions and support the final discourse.

The corpus should therefore hold methods for decision support, and narratives from which problem-formulation pieces are drawn.

## Current code/system summary

Checked 2026-11-11 against `ontology/decision-pathways.ttl`, `entities.py`, `retrieval.py` and the two domain corpora.

- The ontology already covers all three phases. Identification classes: `DecisionProblem`, `Stakeholder`, `Objective`, `Alternative`, `Uncertainty`, `InformationNeed`, with properties `hasObjective`, `hasStakeholder`, `considers`, `hasUncertainty`, `needsInformation`. Development chain: `InformationNeed` -addressedBy-> `ScientificMethod` -implementedBy-> `ComputationalModel` -requiresDataset/requiresVariable/evaluatedBy->. `ScientificMethod` -hasAssumption-> `Assumption`.
- Entities exist for 8 of 15 classes in groundwater (1 problem, 1 information need, 1 alternative, 3 uncertainties, plus method, dataset, assumption, validation entries and catalog models and variables). There are no `Stakeholder` or `Objective` entities.
- `EXPANSION_RELATIONS` contains only the six Development-side relations. The five Identification relations are never followed.
- Each corpus has 5 reviewed, synthetic passages. Evidence already carries an `origin` field (for example `synthetic_teaching_note`) and `concepts` tags. There is no field that says whether a passage is methods text, a stakeholder narrative, or a catalog record.
- Nothing in the ontology or code records the three phases or which class belongs to which.
- No agent loop exists. Context inference (terms, Tejas, Vista) is the only model call, and it only labels a question.

## Proposed design

1. **Phase map.** A small file `ontology/phases.json` assigning each of the 15 classes to one phase (Identification, Development, Evaluation and Choice). It lives beside the ontology but outside the OWL file, so the ontology and SHACL are unchanged in step 1. Recording phases in the OWL itself is deferred (Open questions).
2. **Source kind.** A required field on evidence, `source_kind`: `methods`, `narrative` or `catalog`. Existing passages are `methods`. Narrative passages must carry `origin` and a data-handling marker, and the retriever excludes `narrative` unless the request asks for it.
3. **Gap check.** A pure function `pathway_gaps(graph, problem_id, phase)` returning, for each class required in that phase, whether the problem has at least one reviewed entity reached by its Identification or chain relations, and which are missing. Required classes per phase come from the phase map. No model call.
4. **Advice.** A function that maps each gap to a suggested next retrieval: the class to ask for, the source kind to search, and the question text. Output is a list of suggestions with the gap each addresses. It performs no retrieval itself.
5. **Surface.** `GET /pathway/{problem_id}/advice?phase=` and a `scientific-dss pathway-advice` CLI command. Read-only. Responses never include narrative text.
6. **Entities from narratives (proposed only, not built in step 1).** A later step lets a model propose entities and links from narrative passages as `candidate`, reviewed by a named person exactly like `links.json`.

## Files likely affected

- New: `ontology/phases.json`, `src/scientific_dss_kag/pathway.py`, `tests/test_pathway.py`.
- Changed: `models.py` (source_kind), `retrieval.py` (filter on source kind), `domain.py` (load phase map, validate), `api.py`, `cli.py`, both domains' `corpus.json` (add `source_kind`), `docs/ontology.md`, `docs/architecture.md`, `docs/verification.md`.
- Corpus hash: adding `source_kind` to `corpus.json` changes its hash and invalidates stored vectors. Decide in review whether to keep it in `corpus.json` (re-embed the 10 passages) or in a sidecar like `links.json`.

## API/schema changes

- Evidence gains required `source_kind`. Existing corpora migrate by adding `methods`.
- New read-only endpoint and CLI command above.
- `phases.json` schema: `{"phases": {"Identification": [classes], "Development": [classes], "EvaluationChoice": [classes]}}`. Every class appears exactly once, validated at load.
- No change to SHACL, to `links.json`, or to the MINT/CKAN read paths.

## Data flow

problem ID and phase -> entity graph (reviewed entities and edges only) -> required classes from the phase map -> gaps -> suggested retrievals. The advisor reads local files only. The retriever is unchanged except for the source-kind filter.

## Integrations with DSO components

Checked 2026-11-11 by reading `DSO-Architecture/docs` and the source of `Semantic_Bridge` and `svo-adapter-service`. Nothing was run, and no integration is built or tested.

| Component | What it does (from its code) | Fit | Limits |
|---|---|---|---|
| `Semantic_Bridge` (library) | A library port of the paper's NLP notebook: LDA topic models, evaluation, keyword-phrase SVO extraction against an 8-domain science taxonomy, per-interview coverage, and `variables.find_variable_support`, which scores each model variable's interview support (Strong, Partial, Weak) and reports gaps. | Identification intake: themes and candidate variables from narratives. The gap report ("model variable nobody discussed") also feeds Evaluation. | Its "SVOs" are keyword phrases matched by substring, not triples and not linked to MINT standard-variable URIs. It is a notebook port with heavy dependencies (LDA, spaCy, Plotly). `git remote -v` shows no remote, so it is not backed up. |
| `svo-adapter-service` | FastAPI on Hasura and PostgreSQL. `POST /readiness/check` compares a registered data object with a model-input requirement on 7 dimensions (semantic variable, unit, spatial, temporal, format, accessibility, catalog). `GET /reachable/{id}` lists the representations a data object can become. `sync-from-mint` turns each MINT ModelConfiguration's inputs and outputs into contracts carrying standard-variable URIs. `sync-from-ckan` registers CKAN datasets as data objects. | Development "check the inputs": its contracts are the source for `requiresVariable` and `requiresDataset`, and its readiness result names missing requirements. | It judges one data object against one requirement and needs Tapis auth. Datasets must first be registered as data objects. No production URL is documented. |
| Model Catalog API (v2.1) | Owns models, configurations and standard variables. | The authoritative source our read-only dev-host reader duplicates. | The production host is not documented. |
| `mint-ensemble-manager`, `subside-api` | `POST /executions` and `POST /runs` start model runs. | The later approved-run step, behind a human approval gate. | Tapis auth. Out of scope for step 1. |
| CKAN and the `dso-ckan` MCP | Dataset search and schema description. | Data discovery for information needs. | Reads are anonymous, writes need approval. |
| `stories-ui` and `stories-actors` | Capture and transcribe narratives. The `nlp_actor` and `semantic_bridge_actor` write results to CKAN. | Source of narrative text. | Writing results to CKAN conflicts with keeping narratives local (Open question 3). |

Overlaps to resolve:

- **MINT reads:** we read the dev catalog directly while the Model Catalog API and adapter own that data. Reuse their contracts and drop the parallel reader.
- **Variable matching:** our crosswalk (9 entries, none accepted) overlaps with `Semantic_Bridge` and the adapter's standard-variable contracts. The crosswalk should be fed from them and keep its reviewed-or-not status.
- **LLM host:** `ckan-agent-api` uses Tejas Llama-3.3-70B and this repo uses gpt-oss-120b and Vista. Aligning them is deferred.

## Risks and tradeoffs

- The phase map is an assumption mapping classes to phases. Some classes (`Uncertainty`, `Evidence`, `Assumption`) matter in more than one phase. A single-phase assignment may be too coarse.
- Gap checking measures the presence of entities, not their quality. A problem with one weak objective shows no gap.
- With 5 passages per corpus and 1 problem, the advisor will be trivially correct and prove little. It tests the mechanism, not usefulness.
- Narrative data is a data-handling decision for the project, not just a field. `source_kind` is a mechanism, and it does not make narrative storage safe by itself.
- The suggestions are rules, not model judgment. That is deliberate for step 1 and limits what the agent can notice.

## Alternatives considered

- Put the phases in the OWL ontology now: more principled, but it is a schema change that SHACL and every example must follow. Deferred.
- Let a model choose the next action: more flexible, but unverifiable against 1 problem and 10 passages, and it adds model calls before the mechanism is proven.
- Skip the advisor and build the full loop: rejected, since there is no way yet to tell whether the gap logic is right.

## Test plan

- Phase map: every class appears exactly once; unknown or missing classes fail loading.
- Gap check: a problem with all required entities has no gaps; removing a `Stakeholder` or `Objective` produces exactly that gap; a candidate (unreviewed) entity does not count.
- Source kind: `narrative` passages never appear without an explicit request; migrated corpora retrieve identically to before (existing 372 tests still pass).
- Endpoint and CLI: read-only, no model calls, no narrative text in output.
- Not testable yet: whether the advice is useful. That needs a real problem and reviewer.

## Documentation plan

Update `docs/ontology.md` (phase map), `docs/architecture.md` (advisor, source kind), `docs/verification.md` (what was and was not shown). Update the DSO-Architecture service page for the new endpoint, as the user's standing instructions require.

## Rollout/rollback plan

Additive, except the `source_kind` field. Rollback is reverting the commit, with corpora restored from git. No external writes and no new network paths.

## Open questions

1. Should the three phases be recorded in the OWL ontology or only in `phases.json`?
2. Which classes belong to which phase, and which belong to several? The mapping needs the user's or a domain expert's input.
3. Where do narrative passages live and who may see them? Local only is the assumption. Does Tejas ever see them?
4. Is `source_kind` kept in `corpus.json` (re-embed) or in a sidecar?
5. Who are the reviewer roles (stakeholders, analysts, domain experts) and does the review record need a role field?
6. Is the intake step (turning narratives into candidate entities) in scope for step 2 or a separate spec?
7. When the agent is a fresh repo and service, does the gap check stay in this repo (the agent calls it over HTTP) or move into the agent? The spec currently assumes it stays here.
8. `Semantic_Bridge` has no remote. Should it be pushed before anything depends on it?
9. Does the svo-adapter's readiness check replace our "check the inputs" step, or only inform it? It needs registered data objects and Tapis auth, which this localhost testbed does not have.

## Related (2026-11-16)

The spec `2026-11-16-dss-knowledge-layer-and-vista-answers.md` added a shared `dss` knowledge layer and the read-only query `GET /guidance?phase=&class=&component=` (`guidance.py`), which returns the evidence-backed guidance applicable in a pathway phase with its requirements and evidence chain. The phase names are the constant `PHASES` in `entities.py` (`Identification`, `Development`, `EvaluationChoice`), importable by this advisor. Whether the advisor calls the route over HTTP or imports the module is an open question of that spec; nothing in this draft is changed by it.

## Decisions

- 2026-11-11: the agent does not have to live in `ckan-agent-api`. It can be a fresh repo and service. This repo keeps the ontology, retrieval and (proposed) gap check that the agent calls. This reading is mine and needs confirming (Open question 7).
- 2026-11-11: reuse the Model Catalog API and svo-adapter contracts for MINT data. Do not build a parallel reader. Agreed by the user.
- 2026-11-11: feed the crosswalk from `Semantic_Bridge` and the svo-adapter instead of maintaining it separately. Agreed by the user.
- 2026-11-11: aligning the LLM host and model across `ckan-agent-api` and this repo is deferred.

## User feedback / decisions

- 2026-11-11: the user described the intended role of the ontology and corpus (steer the agent toward the phase objective; corpus supports methods, narrative extraction, and model and data identification) and asked for this spec with a read-only advisor as the first scope.
