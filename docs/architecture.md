# Architecture

## System diagram

Everything runs on one machine and binds to `127.0.0.1`. Paid model calls go through one rate-limited gateway, and KAG runs in its own virtualenv.

```mermaid
flowchart TB
    subgraph Client[Browser]
        WB[Workbench /<br/>Admin /admin<br/>no CDN, no keys]
    end

    subgraph API[FastAPI :8091 - scientific_dss_kag]
        R[api.py routes<br/>/retrieve /answer /guidance /corpus /ontology<br/>/entities /catalog/* /validate/pathway /evaluate]
        RET[retrieval.py<br/>lexical / hybrid / ontology<br/>domain + knowledge layers]
        GU[guidance.py<br/>applicable guidance + evidence chain]
        ANS[answers.py<br/>shared answer model, VistaAnswerer]
        INF[inference.py<br/>Vista FlexServ: classify, chat]
        TJ[tapis_jobs.py<br/>GET-only job reader]
        KA[kag_adapter.py<br/>subprocess + citation check]
        VS[vector_store.py<br/>pgvector backend]
        OAI[openai_provider.py<br/>embeddings + cited answers]
        CW[crosswalk.py / connectors.py<br/>read-only catalog client]
        AD[admin.py<br/>PDF -> reviewable passages]
        BR[browse.py<br/>ontology + corpus views]
    end

    subgraph Data[Repository data]
        ONT[ontology/<br/>decision-pathways.ttl<br/>shapes.ttl, SPG schema]
        DOM[domains/name/<br/>corpus, catalog,<br/>crosswalk, pathway]
        KL[knowledge/dss/ + DSS_DATA_DIR/knowledge/dss/<br/>shared generalized-DSS layer:<br/>corpus, entities, links, manifest, tags]
    end
    VISTA[(FlexServ on Vista<br/>user-run Tapis job, https, Bearer)]
    TAPIS[(Tapis Jobs API<br/>public.tapis.io, GET only)]

    GW[LLM gateway :8092<br/>token, rate limit, call cap<br/>only holder of upstream key]
    LLM[(OpenAI-compatible endpoint<br/>TACC Tejas: gpt-oss-120b,<br/>E5-Mistral-7B-Instruct)]

    subgraph KAGenv[KAG v0.8.0 - isolated Python 3.10 venv]
        KQ[scripts/kag_query.py<br/>solver]
        KI[scripts/kag_ingest.py<br/>builder]
    end

    subgraph SPG[OpenSPG v0.8 stack - compose.openspg.yaml]
        OS[OpenSPG server :8887]
        N4[(Neo4j 5.26 + DozerDB<br/>:7474 / :7687)]
        MD[(MariaDB 10.5)]
    end

    PG[(PostgreSQL 16 + pgvector :5439<br/>compose.vector.yaml)]
    CAT[(DYNAMO catalog dev API<br/>read-only, HTTPS)]
    SVO[SVO URIs<br/>via catalog sameAs]

    WB --> R
    R --> RET
    R --> KA
    R --> VS
    R --> OAI
    R --> CW
    R --> AD
    R --> BR
    R --> GU
    GU --> RET
    RET --> DOM
    RET --> KL
    INF --> VISTA
    ANS --> INF
    TJ --> TAPIS
    BR --> ONT
    BR --> DOM
    AD -->|writes user corpora<br/>export_kag_csv| DOM
    OAI --> GW
    VS --> GW
    VS --> PG
    KA -->|spawn, no secrets in env| KQ
    KQ --> OS
    KQ --> GW
    KI --> OS
    KI --> GW
    OS --> N4
    OS --> MD
    GW --> LLM
    CW --> CAT
    CAT -.-> SVO
    ONT -.->|compose_kag_schema.py<br/>knext schema commit| OS
    DOM -.->|evidence CSV| KI
```

**Reading the diagram**

- **Trust boundary.** Only the gateway holds the upstream key. The API, the KAG subprocess and the ingest script hold a throwaway local token, and every model call is counted against the gateway's cap.
- **Three retrieval paths, one citation contract.** `lexical`, `hybrid` and `ontology` run in-process over `domains/<name>/corpus.json`. The `openai` and `pgvector` backends add learned embeddings. `kag` runs KAG's solver against the graph. All paths return only *reviewed* evidence, and KAG results are accepted only if every reference resolves to a reviewed evidence ID with matching text.
- **Solid versus dashed lines.** Solid lines are runtime calls. Dashed lines are one-off setup steps: committing the schema to OpenSPG and ingesting the evidence CSV.
- **Where the ontology sits.** It is canonical in `ontology/` and used directly for tags, filtering and the browser. KAG sees only a lossy projection. See [ontology.md](ontology.md).
- **Two knowledge layers.** The active domain (decision knowledge) and the shared `dss` layer (generalized DSS knowledge: presentation, methodology, process) load side by side. `Retriever.corpus`, `.evidence` and `.corpus_hash` stay domain-only; layers live in `Retriever.layers` with their own hashes and graphs and are merged only while answering a request that names them. `GET /guidance` is the query an agent uses to ask which evidence-backed guidance applies in a pathway phase.
- **Vista and Tapis.** `inference.py` is the only module that talks to the user-run FlexServ job (context inference and, through `answers.VistaAnswerer` and the `answer-eval` command, cited answers). `tapis_jobs.py` is the only module that talks to Tapis, GET only, to read a FlexServ job's port and model (`scientific-dss vista-discover`). Neither touches the Tejas path or the gateway.

### Question flow for `mode: kag`

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API :8091
    participant K as KAG subprocess
    participant S as OpenSPG + Neo4j
    participant G as Gateway :8092
    participant L as LLM endpoint
    B->>A: POST /retrieve {mode: kag}
    A->>A: localhost Host check, one KAG question at a time
    A->>S: GET /public/v1/project (liveness)
    A->>K: run kag_query.py (no secrets in env)
    loop 25-50 model calls
        K->>S: graph and vector search
        K->>G: chat / embedding request
        G->>L: forwarded within rate limit and cap
    end
    K-->>A: result.json (answer, references, answer_chunks)
    A->>A: resolve every reference to a reviewed evidence ID and verify text
    A-->>B: ranked evidence + kag_answer + answer_claims
```

An unknown, candidate or altered reference rejects the whole result. There is no fallback to another mode.

The core ontology is independent of the retrieval engine. Evidence links and the entity layer live beside the corpus in `domains/<name>/entities.json` and `links.json`. Stable prototype IRIs use `https://example.org/scientific-dss/decision-pathways#`; replace this example namespace through an explicit versioned migration before publishing a durable ontology. These IRIs are identifiers, not fetch endpoints.

The bundled corpus has three logical concerns: immutable source records, evidence assertions with review status, and decision-specific pathways. Source hashes and exact passage offsets are checked before ranking. Candidate assertions never become eligible merely because a question retrieves related text. In this release pathways are request-scoped and are not stored.

## Retrieval

Token overlap is the lexical baseline. Local vectors hash normalized character trigrams into 256 signed dimensions using SHA-256; cosine similarity ranks them. Reciprocal rank fusion combines positive-score lexical and vector rankings with constant 60. Ontology mode filters reviewed evidence by intersection with core class names (caller-supplied or inferred), then ranks it. With `expand: relations` it also admits evidence reached through reviewed evidence-to-entity links, following six relations forward from entities named in the question (`entities.py`). It is a tag filter plus a small, explicit graph walk, not a KAG reasoning engine. Class inference (`context_inference.py`) is offline by default and can call Tejas or the user-run Vista endpoint (`inference.py`, chat completions only); a failed or unconfident inference falls back to all reviewed evidence and says so. See [ontology.md](ontology.md).

API routes: GET `/health`, `/integrations`, `/entities`, `/guidance`, `/corpus`, `/ontology`, `/catalog/models`, `/catalog/variables`; POST `/retrieve`, `/answer`, `/validate/pathway`, `/evaluate`. `/retrieve` takes `layers` (default `["domain"]`) and, in ontology mode with `expand: relations`, the opt-in `rank_links`. The same-origin workbench is at `/`. FastAPI serves interactive API documentation at `/docs` with a route-specific nonce and Swagger CDN permission. Offline browsers can use `/openapi.json`; the workbench has no CDN dependency. Requests have typed bounded fields and forbidden extras. The local demo has no authentication or persistence.

## Validation layers

Pydantic validates API and evidence record types. Application provenance checks ensure hashes, exact spans and known concepts. SHACL validates canonical RDF required properties, datatypes, status and offsets; it does not prove an assertion true or match hashes against external documents. Pathway completeness reports missing fields and unknown/unreviewed evidence IDs, separately from scientific validation (always false in this release).

## Integration boundaries

`CatalogClient` accepts an operator-configured HTTPS base URL and supports GET of `models` and `standardvariables`, a bounded first page only. It does not execute or register models. Endpoint shapes were checked against local catalog OpenAPI and are tested using HTTP mocks; no live service compatibility has been established. The fixture variable alignment is not an SVO lookup implementation. Draft SPG schema/mapping preserves selected directed relations and explicitly loses OWL/SHACL semantics. Provenance literals remain outside its initial projection.

The optional pgvector service backs the explicit `pgvector` retrieval backend: reviewed evidence is embedded once, stored with its model, dimension and corpus hash, and checked for staleness on every query. A production version still needs authenticated and isolated projects, approximate indexing for larger corpora and independently evaluated scientific applicability.

## OpenAI provider

The opt-in provider uses fixed official HTTPS REST endpoints through httpx, with no retries, no redirects and no environment proxy configuration. Server settings load the ignored local .env with process environment precedence; no credentials are accepted from or returned to the browser. Requests choose offline/openai retrieval backend; generation through /answer always uses OpenAI. Offline defaults and benchmark remain deterministic. The local-only origin guard and one-operation lock wrap paid requests. A process-local quota counts every outbound HTTP attempt; it is not a dollar cap.

Reviewed corpus vectors are atomically cached only after full index/count/dimension/finite-value validation; query vectors are checked against corpus dimensions. Raw Responses message/output_text JSON is validated against bounded models and actual retrieved evidence IDs. Refusal, truncation and invalid citations fail explicitly. Sources are untrusted prompt data, and no tools are available. Reference integrity is distinct from entailment/truth. Full configuration and data-sharing details: openai.md.

## Answer-level evaluation and the Vista generator

`answers.py` holds the answer model (`GeneratedAnswer`: at most 10 claims of at most 600 characters, control characters stripped, unknown keys rejected), the prompt builder, a lenient-but-fail-closed parser (reasoning blocks and fences stripped, first `{` to last `}`, then strict validation), the citation check (status consistent with claims, cited IDs a subset of retrieved IDs) and `VistaAnswerer`, which generates through `InferenceClient.chat` (max_tokens 1800, timeout 180 s) and never raises: every failure becomes `status: "failed"` with a code. `OpenAIProvider.answer` shares the model and the citation check but keeps strict `json_schema`. `/answer` is unchanged and uses the Tejas provider; Vista answers run only through `scientific-dss answer-eval`, which runs every benchmark case under named retrieval configurations (offline retrieval, so only generation varies), writes rows as they complete, and commits only IDs and numbers under `experiments/results/`. See `docs/design/2026-11-16-dss-knowledge-layer-and-vista-answers.md`.
