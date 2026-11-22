# Setup and reproducibility

Use Python 3.12 or 3.13 and the README installation commands. Core runtime dependencies are pinned in pyproject.toml; python-dotenv has a constrained compatible range. uv.lock captures a complete resolved environment. With uv installed, `uv sync --extra dev --frozen` reproduces that environment. The package includes the ontology, domain fixtures, benchmark and browser assets, so a wheel installation runs independently of the checkout.

## Commands

```bash
python -m pytest -q
scientific-dss benchmark --k 3 > benchmark.json
uvicorn scientific_dss_kag.api:app --host 127.0.0.1 --port 8091
```

Keep the API on localhost. The Docker container listens on port 8000 internally; Compose publishes it on `127.0.0.1:${DSS_PORT:-8091}`. The host port is a proposed research-demo choice; it is not an approved production endpoint.

## Compose

Copy `.env.example` to `.env` locally if needed; replace the database password only for the optional vector override. Keep that file private. The default API works without `.env` or database credentials. The optional `compose.vector.yaml` override requires POSTGRES_PASSWORD.

```bash
docker compose config --quiet
docker compose up --build
# Stop without deleting retained database volumes:
docker compose stop
```

`config --quiet` verifies configuration only; it does not prove container images build or services run.

## Persistent embeddings (pgvector)

Optional and local. The vector store keeps one embedding per reviewed evidence passage, per domain and embedding model, and the `pgvector` retrieval backend embeds only the query at request time.

```bash
python scripts/init_openspg_env.py            # creates .env.openspg incl. POSTGRES_PASSWORD (skip if it exists)
docker compose -f compose.vector.yaml --env-file .env.openspg --profile vector-store up -d   # 127.0.0.1:5439, image pinned by digest
set -a; . ./.env.openspg; set +a              # exports POSTGRES_PASSWORD (and the gateway token) for the commands below
uv run scientific-dss vector-migrate          # applies the bundled SQL once; safe to repeat
uv run scientific-dss vector-index --domain groundwater-subsidence     # explicit and paid: one batched embedding call
uv run scientific-dss vector-status --domain groundwater-subsidence
uv run scientific-dss compare-backends --domain groundwater-subsidence # len(cases) + 1 embedding calls
```

Point the commands at the gateway with `DSS_GATEWAY_URL` as for any model call. Then `POST /retrieve` with `"backend": "pgvector"` (localhost Host only). If the corpus or model changed since the build, or the index is partial, the API answers 409 `vector_index_stale` and tells you to rebuild; it never answers from stale vectors. The 4096-dimension vectors have no approximate index (pgvector indexes at most 2000 dimensions, or 4000 as `halfvec`), so search is exact, which is fine for a corpus of this size. Stored vectors are float32, so similarities differ from the in-memory backend by about 1e-6. Tests that need the database run only when `POSTGRES_PASSWORD` is exported and the database answers; otherwise they skip. `docker compose -f compose.vector.yaml --env-file .env.openspg --profile vector-store down -v` also deletes the stored vectors (rebuildable).

## Corpus admin (create a corpus from PDFs)

Optional and local. The admin page and its API do not exist (404) unless `DSS_ADMIN_TOKEN` is set. `scripts/init_openspg_env.py` generates one into `.env.openspg` for a new file; for an existing file add a line `DSS_ADMIN_TOKEN=<16+ random characters>`. Start the API with that environment, open `http://127.0.0.1:8091/admin`, and paste the token (it is kept in the page only).

```bash
uv run --env-file .env.openspg uvicorn scientific_dss_kag.api:app --host 127.0.0.1 --port 8091
```

- Corpora you create live in `DSS_DATA_DIR/domains/<name>/` (default `./data`, git-ignored, never inside the package). Built-in corpora are read-only and cannot be shadowed. Back up `./data` yourself; deleting it removes every admin-created corpus.
- Upload a PDF, read the extracted passages, untick any that are wrong, then enter the title, license and origin and confirm. **Confirming marks the ticked passages as reviewed**, so they are used by retrieval, KAG and pgvector. Text comes from the PDF's own text layer, extracted on this computer (pypdf, no OCR, no network). Limits: 20 MB, 200 pages, 2 million characters, 400 passages; encrypted or scanned PDFs are refused. Uploaded articles may be copyrighted; keep the data local.
- A new corpus has an empty catalog, pathway and crosswalk (nothing is claimed aligned) and no benchmark, so `/evaluate` returns 422 for it. "Use for questions" switches the corpus the workbench asks (in the running process; a restart returns to `DSS_DOMAIN`).
- After any change the stored indexes are out of date. "Rebuild pgvector index" makes one batched embedding call through the gateway and needs the vector store. KAG is **not** rebuilt by the page: "Prepare KAG export" writes the evidence CSV to `DSS_DATA_DIR/kag/` and lists the commands to run by hand (setup steps above), because a KAG project per corpus needs the OpenSPG stack.
- Run one server worker. The admin routes also require a localhost Host, a same-origin request and the Bearer token.

## Ontology-guided retrieval options

All are opt-in fields on `POST /retrieve` with `mode: ontology`; without them behaviour is unchanged.

```bash
# Infer the classes from the question (offline, no model call), and show what was inferred:
curl -s http://127.0.0.1:8091/retrieve -H 'Content-Type: application/json' \
  -d '{"query":"What observation data do I need to calibrate the model?","mode":"ontology","infer_context":true}'
# Also follow relations from entities named in the question:
curl -s http://127.0.0.1:8091/retrieve -H 'Content-Type: application/json' \
  -d '{"query":"What does MODFLOW 6 need to run?","mode":"ontology","expand":"relations","expand_depth":1,"k":10}'
# infer_backend: "tejas" or "vista" uses a model for the inference (one call; localhost Host only)
uv run scientific-dss infer-eval --infer-backend offline   # score a backend on the 20-question reviewed gold set
```

In `domains/groundwater-subsidence/links.json` 14 of the 18 pilot links are reviewed (the 4 for `ev-gw-decision` are still `candidate`), so `expand` works there. To review more: `uv run scientific-dss link-review --domain groundwater-subsidence --list`, then `... --evidence-id ev-gw-modflow --status reviewed --reviewer "<your full name>"` (run from the repository root; the file records reviewer and date). For `vista`, start the FlexServ job, then set `DSS_INFER_BASE_URL`, `DSS_INFER_MODEL` and `DSS_INFER_API_KEY` in `.env` (see integrations.md). `GET /entities` lists a domain's entities, edges and links.

## Knowledge layers and guidance (2026-11-16)

The shared `dss` layer (generalized DSS knowledge) loads beside every domain. Searching it is opt-in per request; the guidance query reads it directly:

```bash
curl -s http://127.0.0.1:8091/retrieve -H 'Content-Type: application/json' \
  -d '{"query":"optional highlighting","mode":"hybrid","layers":["dss","domain"],"k":5}'
curl -s 'http://127.0.0.1:8091/guidance?phase=EvaluationChoice&class=Alternative'
uv run scientific-dss guidance --domain groundwater-subsidence --phase EvaluationChoice --class Alternative
# opt-in graph-reach ranking for relation expansion
curl -s http://127.0.0.1:8091/retrieve -H 'Content-Type: application/json' \
  -d '{"query":"What does MODFLOW 6 need to run?","mode":"ontology","expand":"relations","expand_depth":2,"rank_links":true,"k":5}'
```

Pull the publications a review cites (OpenAlex resolves the review's reference list; open-access PDFs are downloaded into `data/pdfs/refs/`, the rest are listed with DOIs in `to-fetch.tsv` for you to get through your own access; downloaded papers are appended to the layer manifest):

```bash
uv run python scripts/pull_references.py --pdf "data/pdfs/<review>.pdf" --doi 10.1111/cgf.15271 --out data/pdfs/refs --layer-manifest knowledge/dss/manifest.json
```

Build the layer's local part from PDFs you hold (the review and its primaries are copyrighted and stay under `data/`; the USGS report is public domain and may be built into `knowledge/dss`). Text comes from poppler's `pdftotext` when it is installed (proper word spacing, paragraph breaks, two-column order) and from pypdf otherwise (`--extractor pypdf` pins it); running headers, footers and publisher boilerplate are stripped. A source that cannot be read is skipped and reported, not fatal:

```bash
mkdir -p data/pdfs   # put usgs-sir20235076.pdf and the review here (see knowledge/dss/manifest.json)
uv run python scripts/build_knowledge_layer.py --manifest knowledge/dss/manifest.json --out data/knowledge/dss --record-hash   # once, records sha256
uv run python scripts/build_knowledge_layer.py --manifest knowledge/dss/manifest.json --out data/knowledge/dss \
    --tags knowledge/dss/tags.json --links knowledge/dss/authored-links.json --reviewer wmobley
uv run scientific-dss link-review --layer dss --list
uv run scientific-dss link-review --layer dss --all --status reviewed --reviewer <handle>   # bulk promotion after reading the list
uv run python scripts/build_knowledge_layer.py --manifest knowledge/dss/manifest.json --out data/knowledge/dss \
    --tags knowledge/dss/tags.json --links knowledge/dss/authored-links.json --reviewer wmobley --promote-sources all   # realistic pool
```

**Reviewing one item at a time.** Start the API from the repository root and open `http://127.0.0.1:8091/review` (no admin token since 2026-11-18: the page edits local files only and is served to this machine alone). Enter a reviewer handle once; it is kept in the browser. The *Questions* tab lists each `*.draft.json` under `experiments/benchmarks/` as a tab with its counts and opens the first unfinished one. Each question is a card: question and reference answer (both editable) with Accept / Reject / Reset on the left, and on the right the review paragraph it was drafted from plus, for each gold paper, the three passages that best match the question text, each labelled with the paper's title and passage id (offline text match: question-term coverage weighted by rarity within the paper, short fragments scaled down). **Model check of the gold papers:** `uv run python scripts/verify_gold_papers.py --draft experiments/benchmarks/<stem>.draft.json` (needs the Vista job; one 32B call per undecided case and gold paper) records, per gold paper, whether the paper's best passages answer the question (`supported`, `partial`, `not_supported`, with the supporting passage ids) in the draft's `provenance`; the card then shows a verdict badge beside each gold paper (hover for the model's reason), lists the supporting passages first, and the filter *Flagged by the model check* shows the questions where no gold paper is supported. The verdict is a screening aid from the drafting model's family, not a decision. Decisions go to `<draft>.decisions.json`; *Export accepted* writes the accepted questions to `<draft stem>.json` and never touches the draft. A fourth decision, `hold` (API and `review.decide_question` only, with a `reason`), keeps a question out of the exported cases without rejecting it; the export lists held questions under `held_out` (id, reason, reviewer, date) and `answer-eval` copies that list into each results header, so an exclusion is visible wherever the numbers are read. Used on 2026-11-19 for the 13 Yanez questions whose gold papers the model check could not support from the held text. The *Links* tab shows each passage with its linked entities and accept / reject / reset per link (accept records `reviewed` + handle + date in the layer's `links.json`; reject removes the link and logs it in `links.rejected.json`). To re-review links already bulk-promoted, run `link-review --layer dss --all --status candidate` first. Covered by `tests/test_review.py`.

**Judging answers against the reviewed reference answers.** `uv run python scripts/judge_answers.py --results experiments/results/<answer-eval file>.json [--dry-run]` sends, for each generated answer, the question, the benchmark's reference answer (the exported reviewed file when it exists) and the model's claims joined into one answer to the configured Tejas model (`OPENAI_*` in `.env`, strict JSON schema), and records agrees / partially_agrees / disagrees with one sentence of reasoning in `experiments/results/judge-<results stem>-<stamp>.json` (ids, verdicts, reasons and per-configuration agreement rates; no passage text). Claims that repeat eight or more consecutive words of any corpus passage are withheld from the judge and counted; abstentions are recorded without a call. Needs the raw replies under `work/answer-eval/` (`answer-eval --keep-raw`).

**Runs cut off by the end of a job (2026-11-20).** With `--keep-raw`, `answer-eval` writes each answer's claim text to `work/answer-eval/<stem>.raw.jsonl` as soon as it is produced, not only at the end. If the run stops part-way (the job reached its time limit, the endpoint failed), it still writes `experiments/results/<stem>.json` with the completed answers and a header field `partial` (`completed`, `planned`, `stopped_by`), so `scripts/judge_answers.py` can score what was finished. A run stopped by a signal (for example `kill`) leaves only the rows file and the raw claims written so far.

**Second drafting pass from the held papers.** `scripts/draft_questions_from_review.py --mode held-papers [--skip-accepted <v1 draft>]` writes one question per citing *sentence* instead of per paragraph: the model sees the sentence, the paragraph for context, and each cited held paper's title with its best-matching passages, and must write a question those papers answer (plus a `grounded` flag saying whether the passages shown contain the answer). `--skip-accepted` leaves out paragraphs whose v1 question the reviewer accepted and the gold-paper check did not flag. Case ids are `<prefix>2-<passage>-<n>`.

**Paper cards and card-first retrieval (design spec 2026-11-18, section D).** `uv run python scripts/draft_paper_cards.py --layer edss [--limit N] [--redo] [--sources a,b]` writes one card per source of a layer with the Vista job's chat model (summary, 3 to 6 findings tied to passage ids, method/setting, 10 keywords) into `$DSS_DATA_DIR/knowledge/<layer>/cards.json` (derived from copyrighted text, never committed; `review_status: candidate`, rejected cards are ignored). Configurations `cards10-xrerank64`, `cards15-xrerank64` and their `-cap2` variants score the question against the cards first (embedding order, then one cross-encoder call over at most 128 cards), keep the top 10 or 15 papers, and rerank their passages; results rows carry `card_recall` (share of expected papers the card stage kept) and `strategy_detail.papers_kept`. `per_source_cap` (the `-cap2` configurations) limits passages per paper in the final k; `hybrid-vista-xrerank128` reranks 128 candidates from the fused lexical and embedding ranking. `RetrievalRequest.only_sources` restricts a pool to named sources and `k` now goes to 128.

**Question rewriting (section D.3, 2026-11-19).** Configurations `hypo-vista-xrerank64`, `hypo-vista-xrerank64-cap2` and `hypo-vista-xrerank64-cap1` (`strategy: hypothetical`) spend one chat call per question on the Vista job: the model writes the three-to-five-sentence passage a primary paper would contain if it answered the question; that text is embedded as a second query, its ranking is fused with the question's (reciprocal rank) into the candidate pool, and the cross-encoder scores the pool against the original question. Results rows record only the rewrite's length (`strategy_detail.hypothetical_chars`), never its text; an unparseable reply keeps the question-only pool and sets `strategy_parse_failure`; within one run the rewrite is made once per question and shared by the hypothetical configurations (`rewrite_cached`). `--k 12` (any k up to 20) widens the window the generator reads; the strategy client's attempt budget counts two calls per case for the cards and hypothetical configurations.

**Question typing and facet retrieval (section D.4, 2026-11-19).** Configurations `facets-vista-xrerank64-cap1` and `facets-vista-xrerank64-cap2` (`strategy: facets`) spend one chat call per question on the Vista job to type its shape (enumeration, comparison, specific, definition, applicability) and write facet questions: two to four for an enumeration or comparison, one sharpened restatement otherwise. Each facet question gets its own 64-candidate pool and cross-encoder ranking; half of the top k is reserved for the original question's ranking, the facets fill the rest in turn, duplicates are dropped and the per-paper cap applies once. The typing is cached in `work/question-facets.json` (git-ignored; the question and its facets, no passage text; keyed by a hash of the question and the prompt version) so later runs spend no chat call; unusable typings are not cached and fall back to plain reranking. `answer-eval --prompt-variant exhaustive` switches the generator's instructions to ask for every distinct item the evidence supports (up to 8 claims); the variant is recorded in the results header as `prompt_variant`. Both were built after the 2026-11-19 coverage check showed the judge's omission verdicts split evenly between items the answer had in its cited passages and items the retrieval never brought in.

For a corpus whose papers cite by author and year, add `--cleaning conservative` (2026-11-18): the default `legacy` cleaning treats prose paragraphs with four or more years as reference-list entries and drops them. Changing the cleaning of an existing layer renumbers its passages, so keep whatever a layer was built with (the `edss` manifest records its build flags).

The retriever searches reviewed passages only, so without `--promote-sources` the pool is the tagged passages alone (62 on 2026-11-17). `--promote-sources all` (or a comma-separated list of manifest keys) marks every kept passage of those sources reviewed as plain Evidence, with no concept tag and no link, so they are reachable by text similarity only. Use it before any evaluation whose numbers should mean something about a corpus of this size.

Promotion is the reviewer's act: the `--reviewer` handle given to the build is recorded on every promoted passage, and `link-review --all` records it on every link. The assistant drafts `tags.json`, `entities.json` and `authored-links.json` as candidates; nothing it drafts affects retrieval or `/guidance` until a person runs these two commands.

Answer-level benchmark (one model call per case, configuration and repetition; retrieval is offline):

```bash
uv run scientific-dss vista-discover --list                       # needs DSS_TAPIS_BASE_URL and DSS_TAPIS_TOKEN (a short-lived JWT)
uv run scientific-dss vista-discover --job <uuid> --write-env work/vista.env   # port, model and the job's own FlexServ token into an ignored 0600 file
echo "DSS_INFER_EMBEDDING_MODEL=Qwen/Qwen3-Embedding-0.6B" >> work/vista.env   # if the job lists an embedding model; enables the vista retrieval backend
set -a; . ./work/vista.env; set +a                                 # then the commands below see DSS_INFER_*
uv run scientific-dss answer-eval --domain groundwater-subsidence --diff          # offline: do the configurations retrieve different top-k lists?
uv run scientific-dss answer-eval --domain groundwater-subsidence --dry-run       # offline: the call plan
uv run scientific-dss answer-eval --domain groundwater-subsidence --generator vista --keep-raw   # k=8 by default; results under experiments/results/, raw text under work/
```

`answer-eval` reads `experiments/benchmarks/<--benchmark>.json` (default stem `dss-layer-answers`), which scores only once the layer is built and the gold passages are reviewed. The held-out set `dss-layer-answers-heldout-plain.draft.json` draws its questions from claims the review makes with a citation and sets `exclude_sources: ["dk-yanez2025"]` on every case, so the review is left out of the pool and the answer must come from the cited primaries; it needs the promoted pool above. Run it with `--benchmark dss-layer-answers-heldout-plain.draft` (rename the file to drop `.draft` once its gold is reviewed). Its questions are plain-language and name no authors, so it also carries paper-level gold (`expected_sources`). The original author-naming version that the 2026-11-17 and 2026-11-18 results were measured on is kept, with its decisions file, under `experiments/archive/`; copy it back into `experiments/benchmarks/` to re-run it. `--retrieval-only` measures supporting-gold recall at k and in the top 3 per configuration without generating an answer (results under `experiments/results/<domain>-retrieval-<benchmark>-<stamp>.json`); configurations that name a strategy (`vector-vista-rerank32`, `-decompose`, `-iterate`) still spend one chat call per case. Configurations ending in `-vista` embed through the job's embedding model instead of the offline trigram vector (`--configs vector-vista,ontology-soft-expand-rank-vista`); the first run embeds the whole pool (about two minutes for 3,700 passages) and caches the vectors under `data/vectors/`, and `--diff` with those configurations does the same without a generation call.

## Ontology validation

```bash
python -m pyshacl -s ontology/shapes.ttl -e ontology/decision-pathways.ttl ontology/examples/valid.ttl
python -m pyshacl -s ontology/shapes.ttl -e ontology/decision-pathways.ttl ontology/examples/invalid.ttl
```

The second command should report nonconformance. Only parse trusted local RDF. The API never accepts RDF locations or imports remote ontologies.

## Troubleshooting

If port 8091 is busy, change the uvicorn port or DSS_PORT. If Docker is unavailable, use the Python path; offline tests need neither Docker nor credentials. Live KAG requests intentionally return 503. A benchmark with perfect scores on this small synthetic corpus is not evidence of scientific usefulness.

## OpenAI

Read openai.md to configure server-side credentials and enable explicit paid actions. Both direct Python startup from the checkout and Compose support the local .env. Use one server worker; restarting resets the in-memory vector cache and process request budget. Never run `docker compose config` without `--quiet` when sharing output: expanded configuration may contain the API key. Default tests/benchmark do not call OpenAI.

## OpenSPG / KAG local stack (M2 verification)

Everything here is local, localhost-only and uses synthetic data. See `docs/design/2026-11-06-kag-deployment.md` for why each step exists. Docker Desktop needs roughly 5 GB free for the stack (server about 1.4 GB, Neo4j about 1 GB, MariaDB about 0.1 GB, plus the server image build); stop other containers or raise Docker's memory first.

1. Sources (tags are pinned): `git clone --depth 1 --branch v0.8 https://github.com/OpenSPG/openspg.git work/openspg/src` and `git clone --depth 1 --branch v0.8.0 https://github.com/OpenSPG/KAG.git work/kag/KAG`.
2. DozerDB plugin (GPL-3.0; adds the per-project `CREATE DATABASE` that KAG needs): download `dozerdb-plugin-5.26.32-1.2.0.jar` and its `.sha256` from the `5.26.32-1.2.0` release of github.com/DozerDB/dozerdb into `work/neo4j-plugins/`. The Neo4j image build re-verifies the checksum.
3. `python scripts/init_openspg_env.py` creates `.env.openspg` (random passwords and the gateway token, mode 0600, git-ignored).
4. Start the gateway so every model call is rate limited and capped: `DSS_GATEWAY_TOKEN=... DSS_LLM_MAX_CALLS=200 uv run scientific-dss gateway`.
5. `docker compose -f compose.openspg.yaml --env-file .env.openspg up -d --build`. The server is built from source with Maven (several minutes the first time).
6. KAG client: `uv venv --python 3.10 work/kag/.venv && uv pip install --python work/kag/.venv/bin/python -c openspg/kag-constraints.txt -e work/kag/KAG`.
7. `uv run python scripts/render_kag_config.py --domain groundwater-subsidence`, then from `work/kag/project`: `../.venv/bin/python ../../../scripts/kag_create_project.py ../kag_config.yaml`, copy `work/kag/kag_config.yaml` over the project's `kag_config.yaml`, run `python scripts/compose_kag_schema.py work/kag/project/GwSubsidence/schema/GwSubsidence.schema`, then `knext schema commit` in the project directory.
8. Ingest and query from the project directory with `scripts/kag_ingest.py ../../evidence.csv` and `scripts/kag_query.py "question"` (both run with the KAG virtualenv's python).

Stop with `docker compose -f compose.openspg.yaml --env-file .env.openspg stop`; `down -v` also deletes the graph, MySQL and Neo4j volumes (synthetic data only).
