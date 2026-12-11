# Domain evidence service

The multi-project service built from `docs/design/2026-11-22-domain-evidence-service.md`. It runs beside the local testbed: the
same package, switched on with `DSS_SERVICE_MODE=1`. Deployment to Tapis Pods is prepared (`deploy/`) but not done; it needs
approvals listed at the end.

## What a user can do

| Role in a project | Can |
|---|---|
| member | Ask questions of the project's **published** domains (plain, or in-depth marked experimental), read cited passages, upload papers to a domain being built; explore research questions and turn an exploration into an unreviewed research question; delete their own explorations |
| reviewer | Everything a member can, on draft domains too; review drafted questions; add questions written from scratch |
| admin | Everything a reviewer can; delete any exploration in the project; add or remove members; create domains; set the review and its reference list; start, cancel and retry pipeline jobs; publish |

### Search (passages without an answer model, 2026-12-10)

`POST /domains/{domain_id}/search` with `{"query": "...", "k": 10}` (query 3 to 500 characters, k 1 to 20) returns the best-matching passages of a domain without calling an answer model. It uses the plain retrieval setting (embedding search, then the cross-encoder re-scorer); no chat model is called, so it does not count against the Tejas daily limits.

- Who: members of the project; a domain that is not published answers 404 to members, as for questions.
- Response: `corpus_version` (a short hash of the domain's corpus and layers, so a caller can tell when results may change), `mode` (the retrieval setting used) and `results`, each with `passage_id`, `source_id`, `title`, `year`, `doi`, `score`, `layer` and `support` (`full_text`).
- Daily limit: its own count, `DSS_CAP_SEARCH_USER_DAILY` (500 per user); over it the route answers 429 `daily_limit`.
- Errors: 503 `index_not_ready` while the domain's vectors are not built, 503 `search_unavailable` for other retrieval failures, 409 `search_needs_chat` if the setting would ever need a chat call. A failed search does not use up the daily count.
- Audit: records the domain and the number of results, never the query text.

### Ingest with a FlexServ job you started (2026-12-10)

The deployed worker cannot start a FlexServ job yet: sign-in keeps no refresh token, and FlexServ and its Vista system are
not visible on the `portals` tenant (both answer 404 there; the jobs so far ran on `public`). Until that is fixed, an admin
runs the same `process` job from their own machine against the live database, using a FlexServ job they started:

1. `scripts/upload_wildfire_domain.py --token-file <portals token, 0600> --create` (dry run), then with `--apply`. It
   creates the project and domain if missing, sets the reference list (no base review), uploads each PDF with its
   reference key, and keeps a copy of each upload in `work/uploads/<project>/<domain>/<upload id>.pdf`.
2. `POST /domains/{domain_id}/jobs` with `{"kind": "process"}` (admin).
3. Start a FlexServ job on Vista serving the drafting model and `Qwen/Qwen3-Embedding-0.6B`; write its details with
   `scientific-dss vista-discover --job <uuid> --write-env work/vista.env`, then add `DSS_INFER_EMBEDDING_MODEL`.
4. With the `dss_worker` database settings, `DSS_UPLOAD_DIR=work/uploads` and `DSS_DATA_DIR=work/seed`:
   `python -m scientific_dss_kag.worker --attach-env work/vista.env --job <job id> --skip-steps draft_questions`. It claims only
   that job (without `--job` it would take the oldest queued job of any domain), never
   submits or cancels a Vista job, and records `vista.attached` in the audit (no token). `draft_questions` is skipped
   because a domain built from a paper list has no review to draft from. A domain of ~165 full papers passes the 20 MB
   corpus limit (each paper's text is stored whole and as passages): set `DSS_MAX_CORPUS_BYTES` (e.g. 67108864) for the run.
5. The embed step writes `work/seed/vectors/domains/<domain>/vista-Qwen-Qwen3-Embedding-0.6B.json`; upload it to the
   `dsskagvectors` volume as in `deploy/README.md` step 7, then restart the query service pod so it reads the new corpus
   and vectors.

Reviewers and admins can search a draft domain; it need not be published for the project's own agent.

**Adding a later round of papers** (for example, papers for one phase's information needs):
- `scripts/wildfire_seeds.py --queries <round>/queries.json --out <round>/seeds.json --known <earlier seeds.json>`
  drops papers that earlier rounds already found.
- `scripts/screen_candidates.py --dir <round> --queries <round>/queries.json` screens each paper against its query's
  `theme`.
- `scripts/download_wildfire_pdfs.py --screened <round>/screened.json` downloads the open copies.
- `scripts/find_repository_copies.py --screened <every round's screened.json>`, then `--merge`, retries papers whose
  download failed, or that had no link, using other open copies OpenAlex lists (repositories first).
- `scripts/upload_wildfire_domain.py --screened <every round's screened.json> --only-downloaded` uploads the new PDFs.
  The references route replaces the whole list, and a JSON request is capped at 64 KB, so list every round and keep
  only papers with a PDF.

Then run a new `process` job as above. Only new passages are embedded. At about 36,500 passages the query pod needed
6 GB of memory: it holds the vectors as Python lists, about 2.5 GB at peak while loading. A search took 14-17 seconds.

### Explore (research-question explorer, 2026-12-01)

The **Explore** tab takes a broad research question and:

1. breaks it into up to 5 parts with one model call (the `axis` planner, from the question alone);
2. lets the member edit the breakdown;
3. shows, for each part, the papers whose summary cards best match it (5 by default, up to 15 under Advanced; no model
   call);
4. answers each part separately with numbered citations (one call per part);
5. lets the member break a part down further (its narrower questions are answered at once), ask up to 5 follow-ups per
   part, or write an optional overview from the part answers.

Explorations are saved to the project, and every member can open them. Endpoints are under
`/domains/{id}/explorations` (see `explorer.py`). Model calls count against their own daily limit,
`DSS_CAP_EXPLORE_USER_DAILY` (default 140), and failed calls are given back. Design and test results:
`docs/design/2026-12-01-research-question-explorer.md`.

Non-members get "not found" for everything in a project. Projects are created by usernames listed in `DSS_PROJECT_CREATORS`
or with `scripts/service_bootstrap.py`.

## Pieces

| File | What it does |
|---|---|
| `service_api.py` | The query service: sign-in, project checks, domains, uploads, jobs, review, benchmark, publish, ask; serves the built interface from `static/app` under `/app` |
| `ui/` | The interface: a React application (TypeScript, Vite, TACC Core-Styles, TanStack Query, Radix for behaviour). `npm run build` writes it to `src/scientific_dss_kag/static/app`, which the wheel and the image include. Design: `docs/design/2026-12-01-react-interface.md` |
| `scripts/demo_service.py` | The service with seeded in-memory data and stand-in models, for working on the interface without a database or a model endpoint |
| `auth.py` | Tapis sign-in on the `portals` tenant (userinfo check, 60-second cache, tenant and expiry checks); membership dependencies; development sign-in for loopback |
| `store.py`, `migrations/002_service.sql` | PostgreSQL store (in-memory version for tests); every project query takes the project id |
| `repository.py` | Loads a database domain exactly as a directory domain; bounded cache of built domains |
| `gate.py` | Two-reviewer merge, per-set scorecard (no answer counted as 0, known ceilings, papers ingested), publish check |
| `strategies.py` (`extended`) | The in-depth search: judge papers from their section, 4 more passages per kept paper, follow-ups add up to 8 papers |
| `search_models.py`, `search_models_service.py` | The small embedder and the re-scorer: from the Vista job, from the search-models pod, or in-process (pending approval of the libraries) |
| `tejas_chat.py` | Answers and in-depth judging on Tejas (`DSS_ANSWER_MODEL`, default Qwen3-32B) |
| `worker.py`, `pipelines.py` | The ingestion worker: `process` (extract, match references, cards, embed, draft questions), `check` (second-model check and passage marks), `benchmark` |
| `tapis_submit.py` | The only code that submits or cancels Tapis jobs; off unless `DSS_ALLOW_JOB_SUBMISSION=1` |
| `token_vault.py` | Encrypted refresh tokens for long jobs; unavailable until the `cryptography` library is approved |

## Run it locally

With the local PostgreSQL from `compose.vector.yaml` running:

```bash
set -a; . ./.env.openspg; set +a; export DSS_DB_PASSWORD="$POSTGRES_PASSWORD" DSS_DB_PORT=5439
uv run python scripts/service_bootstrap.py --project gw-team --title "Groundwater team" --admin <you> \
    --member <reviewer>:reviewer --layer dss --layer edss --domain groundwater-subsidence=gw
DSS_SERVICE_MODE=1 DSS_AUTH_MODE=dev uv run uvicorn scientific_dss_kag.api:app --host 127.0.0.1 --port 8093
```

Open `http://127.0.0.1:8093/` (it redirects to `/app/`) and use "Local development" with your username, or add `?as=<username>`
to the address (development sign-in works on loopback only and refuses to start on a pod). The interface must have been
built first:

```bash
cd ui && npm ci && npm run build        # Node 24 or newer; writes src/scientific_dss_kag/static/app
```

To work on the interface itself, run the Vite dev server beside the service and open `http://127.0.0.1:5175/app/?as=<you>`;
it proxies the API paths to port 8093 (`DSS_API_URL` changes the target):

```bash
cd ui && npm run dev
```

Without a database or models, `uv run python scripts/demo_service.py` serves the whole interface on port 8099 with
seeded data (a published and a draft domain, review questions, uploads, jobs, a worked exploration) as `alice` (admin),
`rita` (reviewer) or `max` (member) through `?as=`. Its responses are also the interface tests' fixtures.

Asking needs the models:

- **Search models from a running Vista job:** `DSS_SEARCH_MODELS=vista` plus the job's `DSS_INFER_*` settings (`work/vista-<job>.env`).
- **Answers from Tejas:** `OPENAI_API_KEY` (or `DSS_GATEWAY_URL` and `DSS_GATEWAY_TOKEN` through the gateway).

The whole stack in containers (database, migrations, query service, worker, search-models pod) is `compose.service.yaml`; see
`deploy/README.md`.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `DSS_SERVICE_MODE` | unset | `1` serves this service instead of the testbed |
| `DSS_AUTH_MODE` | `tapis` | `dev` for loopback development sign-in |
| `DSS_SIGNIN_BASE_URL` | `https://portals.tapis.io` | sign-in tenant |
| `DSS_DB_HOST`, `DSS_DB_PORT`, `DSS_DB_USER`, `DSS_DB_NAME`, `DSS_DB_PASSWORD`, `DSS_DB_SSLMODE` | loopback, 5439 | database; a Tapis pod host requires `require` or `verify-full` |
| `DSS_SEARCH_MODELS` | `vista` | `vista`, `remote` (with `DSS_SEARCH_MODELS_URL`, `DSS_SEARCH_MODELS_SECRET`) or `local` |
| `DSS_SEARCH_MODELS_RERANK_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | re-scorer in the search-models pod; `BAAI/bge-reranker-v2-m3` (also in the image) is about 24 times slower on a processor |
| `DSS_ANSWER_MODEL` | `Qwen3-32B` | answer model on Tejas |
| `DSS_CAP_USER_DAILY`, `DSS_CAP_PROJECT_DAILY`, `DSS_CAP_IN_DEPTH_USER_DAILY` | 200, 2000, 40 | daily Tejas calls (an in-depth question counts 2) |
| `DSS_CAP_EXPLORE_USER_DAILY` | 140 | daily explorer calls per user (planning, part answers, follow-ups, overviews; to be set before production) |
| `DSS_CAP_SEARCH_USER_DAILY` | 500 | daily passage searches per user (no Tejas call) |
| `DSS_UPLOAD_DIR`, `DSS_UPLOAD_MAX_BYTES`, `DSS_UPLOADS_PER_DOMAIN` | `data/uploads`, 50 MB, 400 | uploaded papers |
| `DSS_PUBLISH_MIN_QUESTIONS`, `DSS_PUBLISH_MIN_COVERAGE` | 20, 0.6 | publish gate |
| `DSS_PROJECT_CREATORS` | empty | usernames allowed to create projects |
| `DSS_ALLOW_JOB_SUBMISSION` | `0` | `1` lets the worker submit Vista jobs on a user's behalf |

## Verified so far (2026-11-22)

- 715 tests pass and `policy-check` is clean, including:
  - a test that fails if any route lacks sign-in;
  - cross-project and unpublished-domain access tests;
  - a migration test that a database domain retrieves exactly what the file domain does;
  - plain and in-depth questions end to end with stand-in models.
- Against the local PostgreSQL:
  - Migrations and the store pass their tests.
  - The groundwater-subsidence domain with the `dss` and `edss` layers loads through the database: 3.3 s the first time,
    0.07 s cached.
  - Sign-in, membership and draft hiding behave as tested.

## Not verified yet

- **Models:** the search-models pod itself and the worker against a real Vista job. Answers on Tejas with search on a processor
  were measured on 2026-11-22 (verification log): plain 0.67, in-depth 0.70, matching the Vista runs.
- **Tapis contracts:** the Tapis Pods and job-submission request bodies against live Tapis, and the userinfo response shape on
  `portals`.
- **Storage:** writing passage vectors into the service database. The search uses a per-pod vector cache for now.

## Known gaps

- **Vista steps can't run.** Turning a stored sign-in into a job credential needs the `cryptography` library and a Tapis
  OAuth client, so `process` jobs stop at the first Vista step. Extraction and reference matching run without Vista.
- **Passage vectors** are cached per domain on the pod's volume, not in the database. The first question on a domain embeds
  its corpus.
- **Worker caps:** the worker's model calls aren't held to the daily caps before they're made.
- **PDF extraction** has no per-file time or memory limit.
- **FlexServ readiness:** nothing waits for FlexServ to finish loading after its job starts.
- **The publish gate** doesn't require questions written by people, and a published domain stays published after its papers
  change.

## Needs approval before it can go further

1. **New libraries:** `cryptography`, to store refresh tokens for long jobs, and `sentence-transformers` (with its model
   library), to run the search models on a processor.
2. **Images:** building and pushing the two images, and asking TACC to allowlist them (`deploy/README.md` has the request text).
3. **Pods:** registering the pods (`deploy/tapis/register_pods.py --apply`).
4. **Jobs on users' behalf:** turning on job submission (`DSS_ALLOW_JOB_SUBMISSION=1`) for the first real Vista job submitted
   for a user.
5. **Answers from outside:** the tenant question (FlexServ jobs run on `public`, sign-in is on `portals`) and UT Libraries'
   text-mining terms.
