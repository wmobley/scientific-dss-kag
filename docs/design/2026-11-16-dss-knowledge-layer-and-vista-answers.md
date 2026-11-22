# A generalized DSS-knowledge layer, seeded from the adaptive-visualization review, with answers generated on Vista FlexServ

## Status

Implemented (2026-11-16) for the code steps (ontology 0.2.0, shared layer and `/guidance`, Vista answerer and `rank_links`, Tapis reader, answer-level benchmark, layer build script, documentation): 486 tests pass, policy check passes. The live steps wait on the user: PDFs in `data/pdfs/`, a running FlexServ job, a Tapis JWT, promoted tags and links, then the model probe, `infer-eval`, `answer-eval --diff` and `answer-eval --generator vista` (see `docs/verification.md`, 2026-11-16, and the deviations under Decisions).

## Objective

1. Add **generalized DSS knowledge** (how to build and run a decision-support system for any problem: presentation, decision-analytic methodology, process) as a shared layer that loads beside whatever **domain knowledge** (groundwater, vector-borne disease) is active.
2. Represent scientific evidence and derived guidance in a layer-neutral chain: Publication → Finding → ScientificClaim → Guidance → Requirement, with applicability conditions saying where in a decision pathway the guidance applies.
3. Give the DSS agent one read-only query, `GET /guidance`, returning applicable guidance with requirements and the evidence chain.
4. Make the user-run FlexServ deployment on Vista usable for **answer generation** through an evaluation command, and add an **answer-level benchmark** that scores citation accuracy, evidence coverage, contradiction coverage and abstention. The pilot is a **pipeline and generator check**: before any model call, an offline diff shows whether the retrieval configurations differ at all on this corpus, and the results header says what the run does and does not show.
5. Seed the layer from *The State of the Art in User-Adaptive Visualizations* (Yanez, Conati, Ottley, Nobre; Computer Graphics Forum 44(1) e15271, 2025) and three of the primary studies it cites, plus the USGS report "So, you want to build a decision-support tool?" (public domain) as the non-visualization seed, to show the chain is not visualization-specific.

### Non-goals (this spec)

- Changing the DSS agent advisor (2026-11-11 spec) or making it call `/guidance`; this spec only defines the query.
- A `generator` field on `/answer` or any workbench change; Vista answers run only through `answer-eval` (deferred, see below).
- pgvector or KAG support for layers; vector backends refuse layer requests with a clear error (deferred).
- Changing how retrieval ranks (the link-reached 0.0 append); offered as an opt-in flag only if the user chooses it (Open question 1).
- Embeddings from Vista; a second Vista model or a Tejas baseline in this round; `--write-env` in the Tapis reader.
- A second decision domain, a production corpus, or any CKAN, MINT or GitHub write.
- Claiming scientific validity of any answer or a statistical ranking of configurations.

## User need

- **Primary user:** the user (DSS researcher) and, later, the DSS agent that designs or evaluates interfaces, analyses and processes for a decision domain. Students use the workbench to compare retrieval configurations.
- **Job to be done:** when building or evaluating a DSS for any domain, retrieve evidence-backed guidance (how to present trade-offs, which decision-analytic method fits, how to engage stakeholders) with the primary studies behind it and the conditions under which it holds, and generate cited answers on the user's own Vista model.
- **Current pain:** the testbed holds one domain at a time, so cross-cutting knowledge has no home; review conclusions cannot be traced to cited studies or contradictions; Vista can only label classes; the FlexServ model name cannot be configured; answers are never scored; port and model are copied by hand from a job log after every job.
- **Definition of success:** (a) `GET /guidance?phase=EvaluationChoice&class=Alternative` returns the same visualization guidance, with its chain to the review and a cited primary study, under both built-in domains; (b) `answer-eval --generator vista` completes on the pilot benchmark, writing rows incrementally, and reports citation accuracy, evidence coverage, limiting coverage, abstention correctness and parse-failure rate per configuration and capability; (c) `vista-discover` turns a Tapis job UUID into the `DSS_INFER_*` values to copy; (d) existing tests and benchmarks are unchanged with the layer loaded.

## Current code/system summary

Checked 2026-11-16 against the working tree (uncommitted 2026-11-10 work included).

- **One domain at a time.** `Retriever.__init__` (`retrieval.py:52-64`) loads `domains/<name>/corpus.json` (or the user copy under `$DSS_DATA_DIR/domains`), validates spans and hashes, computes `corpus_hash` over that file, and builds `EntityGraph.for_domain` from `catalog.json` (required, `entities.py:45`), optional `entities.json` and `links.json`. `retriever.evidence` and `retriever.corpus_hash` are read by `evaluation.py:69`, `build_index`, `api.py:338-353`, `admin.py:302` and `openai_provider.py:207` (in-memory embedding cache keyed on `corpus_hash` alone). `vector_store.scores` requires the stored ID set to equal the passed set and one hash per domain.
- **Ranking.** `_ontology_pool` (`retrieval.py:66-118`) restricts the candidate pool by class filter and reviewed links; when inference leaves no class or fewer than `k` items the pool widens to the whole reviewed corpus (`pool_smaller_than_k`). `retrieve` (`:151-168`) ranks the pool by reciprocal-rank fusion of token overlap and a signed 256-dimension character-trigram vector, keeps positive scores only, and appends link-reached items with no overlap at score 0.0 after them. Link-reached evidence therefore enters the top `k` only when fewer than `k` items scored above zero.
- **Ontology 0.1.0 plus `about`.** 15 classes, 14 object properties (`decision-pathways.ttl:9-51`). `supports` is Evidence→ScientificClaim; `about` (TTL:51) already has range `owl:Thing` and is used only by `links.json`; `browse.ontology()` renders that range as `Thing`. Edge validation requires exact class equality with the relation's domain and range (`entities.py:77`). The class list is duplicated in `CONCEPTS` (`retrieval.py:11`), `tests/test_ontology.py`, `mapping.json` and `decision-pathways.schema`, cross-checked by tests. Link validation (`entities.py:89`) requires the linked entity's class to appear in the evidence record's `concepts`. `EntityGraph.expand` scans all edges per node, forward only.
- **Context inference** has `offline`, `tejas`, `vista` backends; offline inference scored macro P 0.76 / R 0.55 on the reviewed 20-question groundwater gold set.
- **Vista is classification-only.** `InferenceClient.complete()` (`inference.py`) posts to `chat/completions` only (max_tokens 400, temperature 0, thinking off, `truststore` TLS, no redirects, `trust_env=False`, timeout 90, `ATTEMPT_BUDGET` 60). `/answer` (`api.py:225-241`) always uses `OpenAIProvider` (Tejas) with strict `response_format: json_schema`, `finish_reason == "stop"`, certifi TLS and `ALLOWED_LLM_HOSTS`; FlexServ ignores `response_format`, may emit `<think>` blocks and fences, and serves an InCommon leaf certificate certifi cannot complete. `MODEL_PATTERN` (`settings.py:20`) has no `/`, so `Qwen/Qwen3.5-0.8B` is rejected. No live Vista call has been made (`docs/verification.md`).
- **Retrieval-only benchmark.** `evaluation.evaluate()` scores recall@k and reciprocal rank; `context` must be nonempty. Nothing scores generated answers.
- **PDF ingestion** (`admin.py`) extracts the text layer with pypdf, splits passages (target 1200, merge below 200, minimum 40 chars), writes one source per PDF, tags every passage `concepts: ["Evidence"]`. A 20-page two-column review yields roughly 100–120 passages including reference-list fragments; each 8–12 page paper roughly 35–45. `link-review` (`cli.py`) hard-codes `Path("domains")`.
- **FlexServ job discovery is manual.** `svo-adapter-service/app/tapis.py` (modflow-suite) shows the Tapis v3 pattern: header `X-Tapis-Token`, `GET /v3/jobs/{uuid}`, `GET /v3/jobs/{uuid}/output/list/`, `GET /v3/jobs/{uuid}/output/download/<path>`.
- **FlexServ facts** (user screenshot; 2026-11-10 session): app args `--model-name <HF id> --enable-https --device auto --model-timeout 86400 --serving-profile balanced --attn-implementation flash_attention_3 --use-kernels auto --cb-hybrid-cache off`; endpoint `https://vista.tacc.utexas.edu:<port>/v1`; Bearer token (`flex_serve_token` in the git-ignored `.env`, already the fallback for `DSS_INFER_API_KEY`); `/v1/models` empty, loaded models at `/v1/flexserv/models/loaded`; Qwen3-32B gave valid JSON 4/4 (44–76 s, ~66 GB), Qwen3.5-0.8B 0/6. Vista GH nodes: one GPU, 96 GB HBM3. The advisor spec's phase names are `Identification`, `Development`, `EvaluationChoice`.
- **Model cards (fetched 2026-11-16).** `Qwen/Qwen3-32B`: dense 32.8B, bf16 ≈ 66 GB, transformers ≥ 4.51, Apache-2.0, thinking on by default (`enable_thinking=False` to disable), 32k context; fits comfortably. `Qwen/Qwen3.5-27B`: dense 27B language model plus a vision encoder that plain Transformers loads too, ≈ 56 GB+, "latest transformers required", Apache-2.0; fits. `Qwen/Qwen3.5-35B-A3B`: MoE 35B/3B active plus vision encoder, ≈ 72 GB, all experts resident; fits tightly. None states a JSON mode.

## Proposed design

### Two layers, one ontology

| Layer | Holds | Scope | Location |
|---|---|---|---|
| `dss` (generalized DSS knowledge) | presentation (figures, interfaces, uncertainty display, adaptive guidance), decision-analytic methodology (MOO, MCDA, scenario analysis, elicitation), process (iterative design, stakeholder engagement) | shared by every domain | built-in `knowledge/dss/` (redistributable text only) merged with user-local `$DSS_DATA_DIR/knowledge/dss/` (copyrighted text) |
| `domain` | domain methods, models, interventions, datasets, variables | one active domain | `domains/<name>/` or `$DSS_DATA_DIR/domains/<name>/`, unchanged |

Every entity, passage and link carries `layer` (set by the loader). Layer IDs are namespaced: sources `dk-<source>`, evidence `ev-dk-<source>-NNN`, entities `urn:dss:<class-slug>:<slug>`. One owner per entity: a concept such as "multi-objective optimization" is one entity, and other sources link to it. Any ID collision between built-in and user-local layer files, or between a layer and the domain, fails loading. Layers are discovered by directory under `knowledge/`, as domains are, so a second layer needs no code edit.

```mermaid
flowchart LR
  classDef existing fill:#e8eef7,stroke:#3b5b8c,color:#111
  classDef new fill:#fff4d6,stroke:#b8860b,stroke-dasharray:5 3,color:#111

  subgraph DOMAIN["Domain knowledge layer (per domain, existing classes, unchanged)"]
    direction LR
    Problem[DecisionProblem]:::existing -->|needsInformation| Need[InformationNeed]:::existing
    Need -->|addressedBy| Method[ScientificMethod]:::existing
    Method -->|implementedBy| Model[ComputationalModel]:::existing
    Model -->|requiresDataset / requiresVariable| Data[Dataset / ScientificVariable]:::existing
    Problem -->|considers| Alt[Alternative<br/>interventions]:::existing
  end

  subgraph EVID["Evidence chain (both layers)"]
    direction LR
    Review["Publication<br/>attributes.kind = review | primary | report"]:::new -->|+ cites| Primary[Publication]:::new
    Primary -->|+ reports| Finding[Finding]:::new
    Finding -->|+ findingSupports / + contradicts| Claim[ScientificClaim]:::existing
    Evidence[Evidence<br/>passage, span, hash]:::existing -->|supports| Claim
    Evidence -.->|about| Review
  end

  subgraph DSS["Generalized DSS knowledge layer (shared; edges stay inside the layer)"]
    direction LR
    Claim -->|+ justifies| Guidance["Guidance<br/>attributes.topic = presentation | methodology | process"]:::new
    Guidance -->|+ appliesUnder| Cond["ApplicabilityCondition<br/>attributes: phase · classes · users · component"]:::new
    Guidance -->|+ derivesRequirement| Req[Requirement<br/>acceptance criteria]:::new
    Guidance -->|+ guides| Artifact[Artifact<br/>trade-off plot, uncertainty map,<br/>model report, agent recommendation]:::new
    Guidance -->|+ guides| MOO["ScientificMethod (layer dss)<br/>e.g. multi-objective optimization"]:::existing
  end

  Cond -. "attributes.classes = [Alternative, Stakeholder]<br/>attributes.phase = EvaluationChoice<br/>(class names, not domain instances)" .-> Alt
```

```
NEW CLASSES (6)     Publication, Finding, Guidance, ApplicabilityCondition, Requirement, Artifact
NEW RELATIONS (8)   Publication --cites--> Publication          Publication --reports--> Finding
                    Finding --findingSupports--> ScientificClaim    Finding --contradicts--> ScientificClaim
                    ScientificClaim --justifies--> Guidance     Guidance --appliesUnder--> ApplicabilityCondition
                    Guidance --derivesRequirement--> Requirement
                    Guidance --guides--> GUIDES_TARGETS = {Artifact, ScientificMethod, ComputationalModel, Dataset} (same layer)
UNCHANGED           all 15 classes and 14 relations; EXPANSION_RELATIONS unchanged
Classes 15 -> 21    Object properties 14 -> 22    Version 0.1.0 -> 0.2.0
```

`dss` edges, including `guides`, may point only at `dss` entities. The bridge to a domain is the ApplicabilityCondition's `attributes.classes` (class names such as `Alternative`), never an edge to a domain instance. Entity `attributes` (validated in Python, invisible to SHACL and the SPG mapping, which the docs state): ApplicabilityCondition `phase` ∈ {Identification, Development, EvaluationChoice} (one constant, importable by the advisor), `classes` ⊆ ontology class names, `user_characteristics` (free list), `component` (free text), any absent meaning "any"; Publication `kind` ∈ {review, primary, report}; Guidance `topic` ∈ {presentation, methodology, process}. The ontology stays flat.

### 1. Ontology 0.2.0

- `ontology/decision-pathways.ttl`: version 0.2.0; six classes, eight relations; `guides` declared with range `owl:Thing` and a comment naming the allowed target classes.
- `ontology/shapes.ttl`: `PublicationShape` (`cites` must be an IRI); examples extended.
- Kept in sync: `mapping.json` and `decision-pathways.schema` (the `guides` projection is generated per class in `GUIDES_TARGETS`), `CONCEPTS`, `CLASSES` in `tests/test_ontology.py`.
- `entities.py`: `ANY_RANGE = {"guides"}` and `GUIDES_TARGETS`; an edge whose relation is in `ANY_RANGE` is accepted only if the target class is in `GUIDES_TARGETS` and both ends share a layer; every other relation keeps exact matching, with a test that `about` is still not edge-able. `EXPANSION_RELATIONS` is **unchanged**. `EntityGraph` gains an incoming-edge index and `walk(seeds, relations, direction, depth)`; `expand` becomes `walk(..., EXPANSION_RELATIONS, "out", depth)`. `EntityGraph.for_domain` is refactored into `from_records(entities, edges, links, evidence, layer)`; `for_domain` and `for_layer` both feed it (a layer has no `catalog.json`); the cross-layer rule is checked at merge. `add()` keeps `attributes` and `layer`, with the attribute vocabularies validated.
- `context_inference.py` `CLASS_TERMS` for the six classes; re-run `infer-eval --infer-backend offline` and re-record.

### 2. The shared `dss` layer

- `knowledge/dss/`: `layer.json` (`name`, `title`, `benchmark`), `corpus.json`, `entities.json`, `links.json`, `tags.json`, `manifest.json`, `README.md`; force-included in the wheel. User-local `$DSS_DATA_DIR/knowledge/dss/` with the same file set is merged at load. No pathway, catalog or crosswalk.
- `domain.py`: `available_layers()`, `load_layer(name)` (merge; disjoint IDs). `domain.json` may declare `"layers": ["dss"]`; absent means all available layers. `Retriever.__init__(corpus=None, domain=…, layers=LAYERS_FROM_DOMAIN)` uses an explicit module sentinel; `()` disables layers (tests that pass a corpus keep today's behaviour unless they ask).
- **Retriever attributes stay domain-only.** `.corpus`, `.evidence`, `.corpus_hash`, `.sources` keep their meaning, so `evaluation.py`, `build_index`, `api.py`, `admin.py` and the KAG export are unchanged by construction. New `self.layers: {name: Unit(corpus, evidence, hash, sources, graph)}` and `layer_hashes` as a derived view. The merged pool and merged graph are built only inside `retrieve` and `guidance`. `/health`, `/retrieve` and `/corpus` report `layer_hashes` and the layer per source.
- **Query opt-in.** `RetrievalRequest.layers` defaults to `["domain"]`, so domain results are unchanged; `/guidance` and the `cross_layer` benchmark cases request `["dss", "domain"]` explicitly; `evaluate()` and `scientific-dss benchmark` pin `["domain"]`. A request that names `dss` with `backend` in `REMOTE_BACKENDS` fails with `layers_unsupported_for_backend` (per-unit vector indexing is deferred).
- `GET /guidance?phase=&class=&component=&k=10` and `scientific-dss guidance` (new `guidance.py`, read-only, no model call). Matching: a Guidance matches if at least one `appliesUnder` condition matches every **given** parameter (omitted parameters match anything): `phase` equal or condition has none; `class` ∈ `attributes.classes` or none; `component` case-insensitive substring or none. Ranking: parameters matched by an explicit attribute (desc), then reviewed links on the guidance and its chain (desc), then label; `k` caps. Each item carries Requirement(s), `guides` targets, `topic`, reviewed linked passages, and the chain assembled with `walk(..., CHAIN_RELATIONS, "in", depth=5)` over `justifies`, `findingSupports`, `contradicts`, `reports`, `cites`.

### 3. Vista as an answer generator (CLI only in this spec)

`inference.py` stays the one audited Vista path (transport plus `ModelClassifier`); Vista is not added to `ALLOWED_LLM_HOSTS`; `OpenAIProvider` transport and `/answer` are unchanged.

- New `answers.py` (no HTTP): `Claim`, `GeneratedAnswer`, `answer_schema`, `INSTRUCTIONS` move here from `openai_provider.py` (re-exported there). `GeneratedAnswer` becomes fail-closed: `extra="forbid"`, at most 10 claims, claim text ≤ 600 chars with control characters stripped. `build_context` (24000-char cap; the system prompt states that passages are data, not instructions), `build_messages` (appends the exact JSON shape and the allowed IDs for servers that ignore `response_format`), `parse_answer_text` (strip `<think>…</think>`; unterminated `<think>` is `truncated_thinking`; strip fences; first `{` to last `}`; validate), `check_citations` (status matches claims; cited ⊆ retrieved, fail closed), `failed_answer(code, …)`. An `Answerer` protocol (`answer(query, retrieval) -> dict`) that `OpenAIProvider` already satisfies. `VistaAnswerer(chat)` lives here with an injected `chat` callable: `chat(messages, max_tokens=1800, timeout=180)`; `finish_reason == "length"` → `truncated`; transport error → `endpoint_error`; parse or citation failure → its code; never raises.
- `inference.py`: `ChatReply(content, finish_reason, model, usage)`; `chat(messages, max_tokens=400, timeout=90)`; `complete()` returns `chat().content`; `__init__(…, attempt_budget=ATTEMPT_BUDGET)` validated 1..600; the API process stays at 60 and nothing in a request can raise it.
- `settings.py`: `MODEL_PATTERN = r"[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,99}(?:/[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,99})?"` (one org segment; segments cannot start with `.` or `-`; `../x`, `a//b`, `a/b/c`, `/a` rejected).
- Sending passages to Vista: the passages are local, some copyrighted; Vista is the user's own TACC job. Whether local non-redistributable passages may be sent is Open question 4; `build_context` honours a per-source `redistributable` flag and a `--allow-local-text` switch on `answer-eval` so the choice is explicit.

### 4. Tapis job-output reader (print-only in this spec)

- New `tapis_jobs.py`, added to `HTTP_ALLOWED_MODULES` (GET only; a test asserts the module contains no `post`, `put`, `delete` or `patch` call). `ALLOWED_TAPIS_HOSTS` in `settings.py` (populated with the tenant host the user supplies, Open question 5) and `normalize_tapis_url()` modelled on `normalize_inference_url`: https, host in the allowlist (from `urlsplit().hostname`, no IP literals), port absent or 443, no userinfo, query or fragment. Client: `follow_redirects=False`, `trust_env=False`, timeout 30, header `X-Tapis-Token` from `DSS_TAPIS_TOKEN` (environment only, `repr=False`, never a CLI flag). Job UUID must fullmatch a strict UUID pattern before it enters a path. Calls: `GET /v3/jobs/{uuid}` (status; model from `parameterSet.appArgs` `--model-name`, accepted only if it fullmatches `MODEL_PATTERN`), `GET /v3/jobs/{uuid}/output/list/`, `GET /v3/jobs/{uuid}/output/download/<name>` where `<name>` is `tapisjob.out` or a listed name matching `^[A-Za-z0-9._-]+$`, streamed with a 1 MiB cap and decoded with `errors="replace"`.
- Log handling: the port comes only from a line matching `https://vista\.tacc\.utexas\.edu:(\d{2,5})/v1` with 1024 ≤ port ≤ 65535. If no line matches, print at most 40 lines of tail with control and ANSI sequences stripped and anything matching `(?i)(token|bearer|authorization|api[_-]?key)\S*` redacted, and exit 2. A real log is captured as a test fixture on the first run before the parser is finalized.
- `scientific-dss vista-discover --job <uuid>` prints `DSS_INFER_BASE_URL=https://vista.tacc.utexas.edu:<port>/v1` and `DSS_INFER_MODEL=<model>` for the user to paste; the API key needs no line because `InferenceSettings` already falls back to `FLEX_SERVE_TOKEN`. Tokens never appear in output or errors (tested with sentinel strings on success, 401 and exception paths). `--write-env` is deferred; its preconditions are recorded under Deferred.
- `policy.check_config`: `DSS_TAPIS_BASE_URL` host must be in `ALLOWED_TAPIS_HOSTS`; `SECRET_ENV_NAMES` (`DSS_TAPIS_TOKEN`, `DSS_INFER_API_KEY`, `OPENAI_API_KEY`, `DSS_GATEWAY_TOKEN`) with a non-empty literal in `.env.example` or compose files is a violation. `.env.example` gains the two variables with the comment "never commit; short-lived JWT; GET only". `.gitignore` gains `*.jwt`.

### 5. Answer-level benchmark

- `AnswerCase`: `id, query, context` (nonempty), `expected_ids`, `capability` ∈ {factual, citation_tracing, contradiction, applicability, requirement_translation, provenance, cross_layer}, `supporting_ids` (default `expected_ids`), `limiting_ids`, `expected_status` ∈ {answered, abstained}, `adversarial`, `entities`, `layers` (default `["domain"]`), `rubric`. For `cross_layer` cases `supporting_ids` is exactly one `dss` passage and one domain passage, scored separately (`dss_recall`, `domain_recall`), and the gold is fixed before the author sees any retrieval output.
- **Pre-run diff gate.** `answer-eval --diff` runs the four configurations offline and prints, per case, the top-`k` ID lists and whether they differ. If no configuration differs from `hybrid` on any case, the run proceeds with the configuration axis collapsed to `hybrid` and the header records `configurations_identical: true`. The ranking change that would make expansion visible (fusing graph reach as a third ranking inside the existing reciprocal-rank fusion, depth-1 before depth-2) is **not** made here; it is offered as an opt-in request flag `rank_links` (default false, existing behaviour byte-identical) only if the user chooses Option B in Open question 1.
- `CONFIGURATIONS = {lexical, hybrid, ontology-infer (infer_context), ontology-expand (infer_context + relations, depth 2)}`; `evaluate_answers(retriever, cases, generate, configurations, repetitions=1, k=5, …)`; retrieval always `backend: offline`, `infer_backend: offline`. Metrics with `S` = supporting, `L` = limiting, `R` = retrieved, `C` = cited: `retrieval_recall = |R∩S|/|S|`; `citation_accuracy = |C∩(S∪L)|/|C|` (null if `C` empty); `evidence_coverage = |C∩S|/|S|`; `limiting_coverage = |C∩L|/|L|` (null if `L` empty); `status_correct`; `parse_failure`. Failed answers are counted and reported separately, not averaged in as zero. Rows are appended to the results file as they arrive so a preempted job keeps what ran. Header: `corpus_hash`, `layer_hashes`, per-source hashes, `benchmark_hash`, ontology version, generator, model, k, repetitions, total_calls, `configurations_identical`, limitations ("pipeline and generator check on a small corpus with offline trigram retrieval; not an ontology-effectiveness result").
- **Results schema is an allowlist:** IDs, metrics, hashes, model name, latency, finish reason, claim count and claim lengths. No URLs, ports, usage, prompts or claim text. `--keep-raw` writes raw replies and claim text under git-ignored `work/answer-eval/` with mode 0600; `assert_no_verbatim(results, corpus)` (8-word longest common substring) guards anything that would be committed. `--out` is confined to `experiments/results/`. If a case's gold IDs are absent from the loaded corpus (local-only passages on another machine) the command fails with the missing IDs; it never scores them as zero.
- CLI: `scientific-dss answer-eval --domain groundwater-subsidence --layers dss,domain --generator vista --configs … --k 5 --out experiments/results [--diff] [--dry-run] [--keep-raw] [--allow-local-text]`. For `vista` the CLI sets `attempt_budget = ceil(cases × configs × 1.1)`.

### 6. Seeding the layer

- First cut: the review plus **three** primary studies (chosen so Q04, Q06 and Q15 each have at least one cited primary) plus the USGS report. Further primaries are a later expansion.
- `scripts/build_knowledge_layer.py --manifest … --out <dir> [--apply-tags tags.json --links links.json --reviewer <handle>]` reuses `admin.extract_pdf_text`, `split_passages`, `build_records` (no network); refuses a PDF whose sha256 differs from the manifest; drops junk passages (reference-list entries, running headers, fragments) by rule before anything is shown for review; writes passages as `candidate`, `concepts: ["Evidence"]`, `origin: pdf_extract`. `--apply-tags` sets concepts and `reviewed` for kept entries only, and only passages the benchmark gold needs are tagged in the first cut. Concept tags and links must agree (`entities.py:89`): applying links adds each linked entity's class to the passage's concepts. The script refuses `--out` inside the repository unless every source in the manifest has `license: public-domain`; CI loads the public-domain subset only. It is idempotent across repeated runs and sources.
- Authoring: the assistant drafts entities, edges and links as `candidate`; the user promotes with `link-review` (fixed to resolve user layers and domains through `domain.py`). The reviewer field records a handle or role, not a personal name (Open question 3). Candidate primaries to confirm against the review's reference list: locus of control (Ziemkiewicz et al. 2011/2013, Ottley et al. 2015, Green & Fisher 2010), adaptive highlighting (Carenini et al. 2014, Toker/Conati, Lallé et al.), interaction-based user modeling (Gotz & Wen 2009, Brown et al. 2014). The user downloads PDFs through UT access into `data/pdfs/`.
- Benchmark `experiments/benchmarks/dss-layer-answers.json`: 8 review questions (Q01, Q03 factual; Q04 citation_tracing; Q06 contradiction; Q09, Q11 applicability; Q13 requirement_translation; Q15 provenance), 2 `cross_layer` questions against the groundwater domain, 2 optional adversarial abstention cases. Gold IDs are filled after the user reviews passages; the same model never writes both gold and answers.

### 7. Model choice and live run

Go/no-go on `Qwen/Qwen3-32B` only (the one model known to run on this FlexServ and to return valid JSON); `Qwen/Qwen3.5-27B` is the fallback if 32B cannot be loaded, noting its vision encoder loads too. Probe: 5 calls (`answer-eval --configs hybrid` on 5 cases); proceed if at most 1 of 5 fails to parse and median latency ≤ 120 s; otherwise stop and report. Then `vista-discover`, probe `/v1/flexserv/models/loaded` and `/v1/embeddings` once (record 200/404), `infer-eval --infer-backend vista` (20 calls), `answer-eval --diff`, `answer-eval --generator vista` (10–12 cases × up to 4 configurations = 40–48 calls, 15–120 min), one `/guidance` call, human rubric pass on Q13, Q15 and the cross-layer answers.

### Needed from the user before the live run

The Tapis tenant host for the FlexServ job (2026-11-10 note: tenant `public`, system `vista-test-nairr`), a Tapis JWT in the environment, the job UUID, the review and three primary-study PDFs in `data/pdfs/`, the promoted tags and links, and the answers to the Open questions.

### Deferred (follow-up specs)

- Per-unit pgvector indexing (`unit = "layer:dss"`) and KAG export per unit; until then vector backends refuse layer requests.
- `generator: vista` on `/answer` behind `DSS_VISTA_ANSWERS_ENABLED` and `require_local_origin`, with the workbench rendering claims via `textContent`.
- `vista-discover --write-env`: only the two keys, values pre-validated, no newline/`#`/quote/whitespace, temp file `O_EXCL` 0600 then `os.replace`, other lines preserved, symlink refused, file must be git-ignored, `.env.bak` kept.
- Graph-reach ranking (`rank_links`) as its own spec with before/after on the 20-question gold set, unless chosen now (Open question 1).
- A second Vista model, the Tejas baseline, more primaries, the advisor calling `/guidance`.

## Files likely affected

New: `src/scientific_dss_kag/answers.py`, `tapis_jobs.py`, `guidance.py`; `knowledge/dss/{layer,corpus,entities,links,tags,manifest}.json`, `knowledge/dss/README.md`; `scripts/build_knowledge_layer.py`; `experiments/benchmarks/dss-layer-answers.json`; `experiments/results/README.md`; tests `test_answers.py`, `test_layers.py`, `test_guidance.py`, `test_tapis_jobs.py`, `test_answer_eval.py`, `test_dss_layer_files.py`.

Changed: `ontology/decision-pathways.ttl`, `shapes.ttl`, `examples/*.ttl`, `mappings/openspg/*`; `src/scientific_dss_kag/{retrieval,entities,domain,models,api,cli,inference,openai_provider,settings,policy,context_inference,evaluation,browse}.py`; `tests/{test_ontology,test_inference,test_openai,test_api,test_entities,test_llm_policy,test_domains,test_retrieval}.py`; `pyproject.toml` (force-include `knowledge/`, pin pypdf); `.env.example`, `.gitignore`; docs listed below.

## API/schema changes

- Ontology 0.1.0 → 0.2.0, additive (6 classes, 8 relations); SPG mapping extended with `guides` projected per `GUIDES_TARGETS` class.
- `RetrievalRequest.layers` (optional, default `["domain"]`). Results, entities and sources carry `layer`; responses and `/health` gain `layer_hashes`; `corpus_hash` keeps its meaning. `layers_unsupported_for_backend` error for remote backends.
- New read-only `GET /guidance`. New CLI: `guidance`, `vista-discover`, `answer-eval`. `link-review` learns user layers and domains. `/answer` unchanged.
- New env: `DSS_TAPIS_BASE_URL`, `DSS_TAPIS_TOKEN`. `MODEL_PATTERN` allows one `/` segment with stricter segment starts.
- Entity records gain optional `attributes` (ApplicabilityCondition, Publication `kind`, Guidance `topic`). Evidence gains `layer` at load, not in files. Sources may carry `redistributable`.
- `GeneratedAnswer` gains caps (10 claims, 600 chars) and `extra="forbid"`; both generators share it.

## Data flow

```
knowledge/dss (+ $DSS_DATA_DIR/knowledge/dss) ─► layer Unit (corpus, evidence, hash, graph) ──┐ merged only inside
domains/<active> (+ user copy) ─────────────► domain corpus/evidence/corpus_hash/graph ─────────┤ retrieve / guidance
                                                                                               ▼
question ─► infer_context / seeds ─► expand (forward, unchanged) ─► rank ─► /retrieve (layers default ["domain"])
phase, class, component ─► /guidance (walk "in" over chain relations) ─► Guidance + Requirement + chain ─► agent
answer-eval ─► --diff gate ─► offline retrieval per configuration ─► VistaAnswerer(chat=InferenceClient.chat) ─► rows appended ─► allowlisted results JSON
Tapis job uuid ─► tapis_jobs (X-Tapis-Token, allowlisted host, GET only, no redirects) ─► port, model ─► printed for .env
```

## Risks and tradeoffs

- With the 0.0 append unchanged, the configuration axis is expected to collapse; the diff gate makes that visible before any model call, and the results are labelled a pipeline check. The ontology question is answered only if `rank_links` is chosen or a later spec changes ranking.
- Authoring is the bottleneck even at review plus three primaries; the junk filter and gold-only tagging bound it, and nothing runs until the user promotes tags and links.
- `guides` with an any-class range is a deliberate exception to exact matching; the allowlist, the target-class set and the layer rule bound it, and a test keeps `about` non-edge-able.
- Entity `attributes` are validated in Python only and are invisible to SHACL and the SPG mapping; KAG export loses applicability until the mapping grows.
- Lenient parsing can accept plausible garbage; `check_citations`, the claim caps and failed-as-failed reporting bound the damage; the 5-call probe is a go/no-go, not a measurement.
- Evidence IDs depend on exact extracted text; the manifest sha256 guard and pinning pypdf keep committed links valid, and local-only gold makes results reproducible only where the PDFs are.
- A second audited network module widens the policy surface; it is GET-only, allowlisted, redirect-free and token-redacting.
- Layer passages have a different redistribution status from domain passages; the `redistributable` flag and `--allow-local-text` make the choice explicit.
- `CLASS_TERMS` additions shift offline inference scores on the groundwater gold set; re-record, do not tune.
- Deferring pgvector per unit, `/answer` vista and `--write-env` keeps this spec shippable at the cost of three manual steps the user wanted removed; each has a recorded follow-up.

## Alternatives considered

- **Treat the visualization review as another domain.** Rejected: it is knowledge about building the DSS, not a decision problem; unreachable from other domains.
- **Copy DSS knowledge into each domain.** Rejected: duplicated authoring and review, divergence, no single place for the agent to query.
- **Separate classes per topic (methodology vs presentation).** Rejected: MOO is a `ScientificMethod`; the difference is scope (`layer`) and `topic`.
- **One merged `corpus_hash`.** Rejected: invalidates every existing index on any layer edit and breaks the call sites that read `retriever.corpus_hash`.
- **Default `layers` to both.** Rejected (architect): layer passages would enter class filters and ranking for domain questions and perturb benchmarks.
- **Key `guides` on a rendered range of `Thing`.** Rejected: `about` has the same range and would become edge-able.
- **Add the eight relations to `EXPANSION_RELATIONS`.** Rejected: forward traversal never reaches Guidance from a method or model seed; the useful direction is inbound, served by `walk`.
- **Change ranking now (RRF graph fusion) unconditionally.** Rejected: it confounds the layer change with a ranker change; offered as an opt-in flag or a separate spec.
- **Add Vista to `ALLOWED_LLM_HOSTS`.** Rejected: truststore and long timeouts in the Tejas path; Vista could become the embeddings endpoint by accident.
- **Suffix match `.tapis.io`.** Rejected (security): lookalike hosts; an explicit allowlist instead.
- **Infer applicability with a model.** Rejected for v1: authored data keeps the agent query reproducible offline.

## Test plan

All offline unless stated; the current suite (`uv run pytest -q`) stays green and `scientific-dss benchmark` output is unchanged.
- Ontology: classes and relations present; SHACL examples; `CONCEPTS`, `CLASSES`, `mapping.json`, `.schema` agree; `guides` accepted only to `GUIDES_TARGETS` in the same layer; other relations still exact; `about` not edge-able; attribute vocabularies validated.
- Layers: merge; disjoint IDs; cross-layer edge or link rejected; `layers` default `["domain"]` leaves `/retrieve` byte-identical; `dss` opt-in; remote backend plus layers → `layers_unsupported_for_backend`; `layer_hashes` change with layer content while `corpus_hash` does not; `from_records` loads a layer without `catalog.json`; `walk` in both directions; `expand` unchanged.
- Guidance: omitted parameters match all; phase and class matching; ranking order; chain by inbound walk; candidate links ignored; no model call; same result under both built-in domains.
- Answers: think/fence stripping, truncated thinking, prose around JSON, unretrieved citation fails closed, claim caps and `extra="forbid"`; `VistaAnswerer` with a fake `chat` returns `status: failed` on 500, `length`, unterminated think and garbage and requests max_tokens 1800 / timeout 180; `MODEL_PATTERN` accepts `Qwen/Qwen3-32B`, rejects `../x`, `a//b`, `a/b/c`, `/a`; attempt budget 1..600 and the API budget not raisable by a request.
- Tapis: stub transport; lookalike hosts (`evil-tapis.io`, `tapis.io.evil.com`, `a.tapis.io@evil.com`, `http://`) rejected; redirect not followed; bad UUID rejected; port parsed from the fixture log only from the anchored line; model only from `appArgs`; tail redaction and control-character stripping; token never in output or errors (sentinel on success, 401, exception); module has no non-GET call; policy branch and `SECRET_ENV_NAMES`.
- Answer-eval: metric formulas with a fake generator; failed generation reported separately and the run continues; `--diff` output and `configurations_identical`; rows appended incrementally; results schema allowlist (no URL, port, usage, text); `assert_no_verbatim`; `--out` confined; missing gold IDs fail clearly; `--dry-run` makes no network call.
- Build script: sha256 guard; junk filter; tags and links agree; refuses in-repo `--out` for non-public-domain sources; idempotent.
- Live (opt-in, recorded in `docs/verification.md`): 32B probe, `infer-eval --infer-backend vista`, `answer-eval --generator vista`, one `/guidance`.

## Documentation plan

`docs/ontology.md` (0.2.0, layers, attributes, diagram), `docs/architecture.md`, `docs/integrations.md` (Vista: inference and CLI answers; FlexServ app args; `vista-discover`; cert note), `docs/setup.md`, `docs/verification.md`, `README.md`, `.env.example`, `knowledge/dss/README.md`, `experiments/results/README.md`. A note in the 2026-11-11 advisor spec's open questions pointing at the `/guidance` contract and the phase constant; the advisor itself is unchanged. DSO-Architecture: `docs/services/scientific-dss-kag.md` and `docs/dev/environment-variables.md`, committed locally only and pushed after approval.

## Rollout/rollback plan

Additive and default-compatible: with `layers` defaulting to `["domain"]`, no Tapis settings and `/answer` unchanged, `uv run pytest -q` and `scientific-dss benchmark` give today's results and `corpus_hash` values are unchanged. Roll back by reverting the commits and deleting `$DSS_DATA_DIR/knowledge/dss/` and `work/answer-eval/`. Revoke the Tapis JWT after use. No external writes besides the approved Vista and Tapis calls.

## Open questions

All five questions below were answered by the user on 2026-11-16; the answers are recorded under Decisions and kept here for the record.

1. **Ranking.** Option A (discourse recommendation): leave ranking alone; run the diff gate; if the configurations are identical, report that and take the ranking change to a separate spec. Option B (assistant recommendation): add `rank_links` as an opt-in request flag now (default off, existing behaviour unchanged), so the pilot can include an `ontology-expand+rank` configuration and actually exercise the ontology.
2. **Scope cuts.** Confirm dropping the second Vista model and the Tejas baseline from this round, and running with one repetition.
3. **Reviewer field.** Which handle or role should the committed `links.json` and `tags.json` record instead of a personal name?
4. **Local text to Vista.** May passages from copyrighted, locally stored papers be sent to your own FlexServ job on Vista for answer generation? If yes, `--allow-local-text` is the default for `answer-eval`; if no, only redistributable passages enter prompts and the review questions cannot be answered by the model.
5. **Tapis host.** Which Tapis tenant host serves the FlexServ job (for `ALLOWED_TAPIS_HOSTS`)?

## Decisions

- 2026-11-16 (user, plan mode): knowledge is two layers, **domain knowledge** and **generalized DSS knowledge**; the generalized layer is shared and loads beside the active domain.
- 2026-11-16 (user): the ontology extension is layer-neutral; methodology such as multi-objective optimization uses the existing `ScientificMethod` class with `layer: dss`.
- 2026-11-16 (user): 8-question review pilot with the ontology extension; the 2 cross-layer questions test the shared layer; 2 adversarial cases optional.
- 2026-11-16 (user): a script reads the Tapis job output for port and model.
- 2026-11-16 (user): paper text stays under `data/`; only authored entities, links, tags, manifest and benchmark are committed; public-domain text (USGS) may be committed.
- 2026-11-16 (user): the Vista model is chosen after a Hugging Face check.
- 2026-11-16 (design review): `dss` edges stay inside the layer; domain classes are reached through `attributes.classes` on conditions.
- 2026-11-16 (design review, architect): per-unit hashes; `Retriever` attributes stay domain-only and layers live in `self.layers`.
- 2026-11-16 (architect, proposed): query layers default to `["domain"]`; `guides` via `ANY_RANGE` and `GUIDES_TARGETS`; `EXPANSION_RELATIONS` unchanged; inbound `walk` in `EntityGraph`; `from_records`; Publication `kind` and Guidance `topic` attributes; `VistaAnswerer` in `answers.py` with injected `chat`.
- 2026-11-16 (discourse, proposed): cut from this spec the `/answer` generator field, workbench change, pgvector and KAG per-unit work, `--write-env`, the second Vista model and the Tejas baseline; one repetition; review plus three primaries; failed answers reported separately; rows written incrementally; cross-layer gold as one `dss` plus one domain passage.
- 2026-11-16 (security, proposed): Tapis host allowlist, no redirects, strict UUID and filename checks, anchored port regex, token redaction, `SECRET_ENV_NAMES`; `GeneratedAnswer` caps; results allowlist and `assert_no_verbatim`; stricter `MODEL_PATTERN`; attempt budget bounds; `redistributable` flag.
- 2026-11-16 (assistant, proposed): keep `inference.py` as the single audited Vista path; do not widen `OpenAIProvider`.
- 2026-11-16 (user, answering the open questions): **Option B**, add `rank_links` as an opt-in request flag now (default off; existing behaviour unchanged) and include an `ontology-expand+rank` configuration in the pilot. **All scope cuts accepted**: Qwen3-32B only, no Tejas baseline, one repetition, review plus three primaries, `/answer` generator, pgvector-per-layer and `--write-env` deferred. **Local copyrighted passages may be sent to the user's own FlexServ job on Vista** (`--allow-local-text` is the default; nothing goes to Tejas or a third party). **Tapis host is `public.tapis.io`** (`ALLOWED_TAPIS_HOSTS`). **Reviewer field** records the handle `wmobley` (assistant default; the user did not object). With these answers the spec is Approved and every "proposed" decision above stands.

### Implementation deviations (2026-11-16)

- `rank_links` is implemented as the user chose (Option B): a third ranking fused into the existing reciprocal-rank fusion (depth-0 and depth-1 reach before depth-2), default off; `CONFIGURATIONS` gained `ontology-expand-rank` beside the four planned ones.
- `admin._paragraphs` gained a paragraph-break heuristic for single-newline PDF text (sentence end, ragged line under 90 % of the block's typical line, next line starts like a paragraph). Not in the spec; found when the build script's fixture showed that pypdf emits no blank lines between paragraphs, confirmed on a real USGS PDF. It changes admin ingestion as well.
- Authored links for local-only sources live in `knowledge/dss/authored-links.json` and are copied into the user-local part by the build script; the built-in `knowledge/dss/links.json` holds only links for committed passages. Otherwise the built-in part could not load on a machine without the PDFs.
- `InferenceSettings` also falls back to the lowercase `flex_serve_token` already present in the user's `.env`; `vista-discover` prints no key line and suggests `DSS_INFER_API_KEY=${flex_serve_token}` if one is wanted.
- `answer-eval` appends rows to `<stem>.rows.jsonl` during the run and replaces it with the final JSON at the end; `--keep-raw` writes claim text under `work/answer-eval/` with mode 0600; the header records a `raw_verbatim_check` result instead of failing the run.
- The committed benchmark `experiments/benchmarks/dss-layer-answers.json` is not created yet: its gold IDs need the locally built passages. The twelve questions (8 pilot, 2 cross-layer, 2 adversarial) are in `dss-layer-answers.draft.json`.
- The USGS report could not be downloaded from the session (the publisher refuses automated fetches and the download was also blocked by the tool permission classifier); the user downloads it into `data/pdfs/usgs-sir20235076.pdf` and builds the committed part with `--out knowledge/dss --sources usgs2023`.
- `tests/test_domains.py` and `test_catalog_contract.py` keep their hard-coded domain lists; the layer is covered by `tests/test_layers.py`, `test_guidance.py` and `test_build_knowledge_layer.py` instead.
- Offline inference precision on the groundwater gold set moved from 0.76 to 0.725 with the new class terms (recorded, not tuned).
- (2026-11-17, after the first pilot run, user: "do this") `answer-eval` defaults to k=8 (gold sets hold 4 to 9 passages); `rank_links` gained a second, direct-link ranking so depth-0 evidence outranks depth-2 reach; new opt-in `soft_context` (inferred classes boost instead of filter) and configuration `ontology-soft-expand-rank`; Carenini 2014 result passages tagged and linked to the highlighting claim and artifact, with aliases so highlighting questions seed them.
- (2026-11-17, evening) opt-in `layer_balance` on `RetrievalRequest` (each requested layer keeps at least one top-k slot) and configuration `ontology-soft-expand-rank-balanced`, after the k=8 slice showed a seeded layer entity crowding the domain passage out of a cross-layer question.
- (2026-11-17) `vista-discover --write-env PATH` added on the user's request: reads the job's own FlexServ token from `flexserv_access_info.txt` and writes the three `DSS_INFER_*` keys to a git-ignored 0600 file (only those keys, atomic, symlink and git-tracked paths refused, token never printed). The working FlexServ argument set is recorded in `docs/integrations.md`; the 2026-11-16 crash was the argument set, not the image.
- (later 2026-11-16, live) `tapis_jobs.py` gained `list_jobs` (`vista-discover --list`) and the Files API path for running jobs, because the Jobs output routes refuse running jobs; the FlexServ token turned out to be per job, so `DSS_INFER_API_KEY` must be updated for each job and the reader never extracts it from logs. A five-case groundwater probe benchmark was added for the generator go/no-go since the dss gold does not exist yet.
- (later 2026-11-16, user: "do it") `scripts/pull_references.py` added: resolves the review's references through OpenAlex (not in the spec, which assumed the user downloads three primaries), downloads open-access PDFs and lists the rest by DOI. 35 open papers plus the review were built into the local layer (2592 candidate passages); the "three primaries" scope still applies to tagging and linking. The build script now skips an unreadable source instead of aborting, exempts the data directory from the in-repo guard, prefers the machine's `pdftotext` over pypdf (pypdf ran words together in two sources), treats page breaks as paragraph breaks and strips recurring header and footer lines and publisher boilerplate. Result: 36 sources, 3333 candidate passages, none reviewed yet. Tests are isolated from the local `data/` directory by an autouse fixture.

## User feedback / decisions

- 2026-11-16: "I'm still confused how we keep this work generalizable. And integrated into our DSS Ontology." and "These are for Design of Figures. But then there will be methodological pieces too. Multi-objective optimization etc. … Then there are the Domain aspects (Methods, Interventions, common data etc). The domains will change." → two-layer model.
- 2026-11-16: "I think its Domain knowledge, and generalized DSS knowledge" → layer names and scope.
- 2026-11-16: plan approved via plan mode (scope listed under Status).
