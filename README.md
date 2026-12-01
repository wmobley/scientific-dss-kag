# scientific-dss-kag

A reusable **Decision Pathways Ontology guided scientific DSS research testbed**. The first teaching domain is vector-borne disease species distribution modeling (SDM).

**Version 0.1 is an offline, runnable scaffold.** It includes a portable OWL/RDF ontology, SHACL validation, a draft OpenSPG schema, FastAPI, a student workbench, traceable synthetic evidence and reproducible retrieval comparisons. OpenSPG/KAG, DYNAMO and SVO are **not live-verified**. Opt-in OpenAI embeddings and evidence-cited answer generation are implemented with mocked contract tests; live OpenAI verification requires a local API key. There is no automated scientific extraction, model execution or disease risk prediction.

## Run locally

Requires Python 3.12 or 3.13. From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install '.[dev]'
python -m pytest -q
uvicorn scientific_dss_kag.api:app --host 127.0.0.1 --port 8091
```

Open [the student workbench](http://127.0.0.1:8091) or [API docs](http://127.0.0.1:8091/docs). Port 8091 is a proposed local research-demo port, not a deployed DSO service assignment; use another free port if needed.

The deployed domain evidence service (`DSS_SERVICE_MODE=1`, [docs/service.md](docs/service.md)) has its own interface in [`ui/`](ui/): a React application styled with TACC Core-Styles, built with `cd ui && npm ci && npm run build` (Node 24 or newer) and served by the API under `/app`. `uv run python scripts/demo_service.py` runs the whole service with seeded data and no models for working on it.

```bash
scientific-dss benchmark --k 3 > benchmark.json
curl -s http://127.0.0.1:8091/retrieve -H 'Content-Type: application/json' \
  -d '{"query":"How should occurrence observations be validated?","mode":"ontology","context":["ValidationActivity"],"k":3}'
```

## Use OpenAI APIs

See [OpenAI setup](docs/openai.md). The default endpoint is TACC Tejas (gpt-oss-120b, E5-Mistral-7B-Instruct). Put your key only in the ignored **local** `OPENAI_API_KEY` of `.env` and restart; that is all it takes to turn model features on (`DSS_OPENAI_ENABLED=false` turns them off). The workbench offers explicit paid semantic-retrieval and cited-answer actions. Models are configurable server-side. No keys go to the browser or GitHub. Default tests and the shared benchmark remain offline.

## Run with Compose

```bash
cp .env.example .env
# Set a local random POSTGRES_PASSWORD only if using the optional vector override.
docker compose up --build
```

The API binds only to localhost. `docker compose -f compose.vector.yaml --env-file .env.openspg --profile vector-store up -d` provisions a local pgvector database used only by the explicit `pgvector` retrieval backend (see [setup](docs/setup.md)); **the default retriever does not use it**. See [setup](docs/setup.md) for validation and stopping instructions. OpenSPG uses its own upstream deployment, described in [integrations](docs/integrations.md).

## What students can compare

- `lexical`: normalized word-overlap baseline.
- `hybrid`: reciprocal rank fusion of word overlap and deterministic signed character-trigram vectors.
- `ontology`: the hybrid method, filtered by ontology classes (named by the caller, or inferred with `infer_context`), optionally widened along relations from entities named in the question (`expand`; add `rank_links` to let relation-reached evidence compete for the top k). See [ontology documentation](docs/ontology.md).

Every request may also name knowledge `layers`: the active decision domain (default) and the shared `dss` layer of generalized DSS knowledge (presentation, decision-analytic methodology, process). `GET /guidance` asks that layer which evidence-backed guidance applies in a decision-pathway phase. The built-in layer ships empty of text; `scripts/pull_references.py` pulls a review's open-access citations and `scripts/build_knowledge_layer.py` builds the layer from PDFs you hold locally (see [setup](docs/setup.md)).
- `kag`: returns HTTP 503 until real schema loading and queries are implemented and verified.

The default offline modes are teaching baselines. An explicit `backend: openai` option supplies learned semantic embeddings for hybrid and ontology retrieval. The separate `/answer` route adds OpenAI generation; none of these modes implements graph reasoning. The four synthetic benchmark cases test mechanics; their scores do not demonstrate scientific effectiveness. Ontology context is supplied independently of relevance judgments.

All retrieved passages carry exact source spans and SHA-256 hashes. Candidate assertions are excluded. The word “reviewed” in the bundled fixtures denotes teaching-fixture eligibility, **not expert scientific review**. Habitat suitability must not be interpreted as disease incidence or transmission risk.

## Repository guide

- [Ontology and shapes](ontology/): 21 classes (15 decision-chain classes plus the 0.2.0 evidence-to-guidance chain), relationships, validation examples and [draft SPG mapping](ontology/mappings/openspg/README.md).
- [Shared knowledge layer](knowledge/dss/): generalized DSS knowledge (manifest, tags, authored links; text built locally from PDFs).
- [Answer-level results](experiments/results/): output of `scientific-dss answer-eval` (IDs and numbers only).
- [SDM fixtures](domains/vector-borne-disease/): synthetic source notes, model/variable records and a worked decision pathway.
- [Architecture diagram](docs/architecture.md), [ontology documentation](docs/ontology.md), [integration status and verification](docs/integrations.md), [student guide](docs/student-guide.md).
- [Benchmarks](experiments/benchmarks/): shared queries, contexts and relevance judgments.
- [Roadmap](docs/roadmap.md), [issue plan](planning/issues.json), [milestones](planning/milestones.json).
- [Design and decisions](docs/design/2026-11-06-research-testbed.md).

## Boundaries

This local demo has no user accounts, multiuser storage or production deployment. Browsing the corpus and ontology and asking questions need no login. The optional admin page (`/admin`, off unless `DSS_ADMIN_TOKEN` is set) lets one person with the token, on this computer, upload PDFs into a corpus they create; confirming an upload marks its passages as reviewed, and there is no other ingestion endpoint and no automatic promotion of candidate knowledge. See docs/setup.md. The configured catalog Python client is read-only and tested with mocked HTTP contracts. SVO identifiers in fixtures remain unset until expert alignment. OpenAI is optional, server-only and bounded; paid operations require explicit requests. No secrets belong in source control. See [verification](docs/verification.md) for checks actually performed and outstanding work.
