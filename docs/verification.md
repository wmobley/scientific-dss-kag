# Verification record — 2026-11-06

## Completed locally

- Python 3.12.13: **65 tests passed**, including API modes/bounds, streamed body limit, provenance tampering, SHACL positive/negative cases, mapping coverage, catalog mock failures/timeouts, benchmark arithmetic/reproducibility and publication dry-run/order/resume behavior.
- Tests exercised an installed wheel, not an import from the repository root. Source distribution and wheel builds succeeded.
- CLI benchmark generated `experiments/benchmarks/example-result.json`; four synthetic questions across three offline modes. Result scores establish mechanics only.
- Base Compose and optional vector override configuration validation passed. Base Compose image built and the API container started healthy on localhost port 8091 without optional database credentials.
- Browser verification: workbench rendered, compare retrieval produced evidence in all three columns, blank pathway reported missing fields, shared benchmark completed and enabled export. Swagger API docs loaded successfully under route-specific security policy.
- Independent architecture/security review preceded implementation; independent QA/tester review found docs CSP, default Compose variable, streamed body size and duplicate rank defects; all four were corrected with regression tests.

- GitHub Actions passed both Python 3.12 and 3.13 jobs: https://github.com/wmobley/scientific-dss-kag/actions/runs/42290329473 (initial implementation commit bd0e96b).
- Public repository created and pushed; three milestones and nine issues published. Each issue added immediately to Research Dashboard project 5. Published links are in planning/published-links.json.

## Not verified

- OpenSPG server deployment, actual SPG schema commit, KAG ingestion/query and citation preservation.
- Live DYNAMO catalog response/auth/version or SVO vocabulary lookup and scientific variable alignment.
- Optional pgvector service startup, migrations, indexing and actual database retrieval.
- Scientific extraction, generated-answer faithfulness, scientific model applicability or real SDM execution.
- DSO architecture registry changes are proposed in docs/dso-registration.md and tracked as an issue; no changes to the separate checkout were made.

One upstream warning remains: Starlette TestClient deprecates its httpx backend in favor of httpx2. Tests currently pass using the pinned httpx release. This is a future dependency migration, not a failed integration check.

## M2 step 0 — LLM policy, gateway, endpoint (2026-11-06)

- 143 tests pass locally, including policy, gateway (auth, route allowlist, shared rate limit, call cap, 429 pause, no body/key leaks) and chat-completions contracts.
- Live, through the local gateway to `ai.tejas.tacc.utexas.edu`: `openai-smoke` succeeded (`live_verified: true`) with `gpt-oss-120b` and `E5-Mistral-7B-Instruct`; the answer cited retrieved evidence. 15 upstream calls were counted against a cap of 20.
- Not verified: behaviour under a real upstream 429 (only mocked), Compose-to-gateway connectivity, answer quality beyond protocol checks, OpenSPG/KAG, DYNAMO, SVO, pgvector (unchanged).

## M2 DYNAMO catalog and crosswalk (2026-11-06)

- 182 tests pass locally, including contract tests against responses recorded from the dev catalog (paging, list-valued fields, nested `sameAs`, failure modes) and crosswalk validation (missing IDs, wrong SVO URIs, review-state rules).
- Live, anonymous, GET-only: the dev catalog returned 692 standard variables (294 with SVO `sameAs`) and 23 models. `scientific-dss catalog-verify` passed for `groundwater-subsidence` (7 unreviewed entries; 4 candidates with SVO, 1 without) and `vector-borne-disease` (2 unreviewed entries; documented gaps).
- Not verified: production catalog host, authenticated reads, writes, human review of any crosswalk entry (none accepted), scientific suitability of any candidate.

## M2 OpenSPG/KAG local verification (2026-11-07)

Setup: OpenSPG server v0.8 built from the GitHub source (commit `ceeb3ef549df`), KAG v0.8.0 (commit `de777280584f`), official `mariadb:10.5` and `neo4j:5.26` (5.26.32, APOC 5.26.32) images pinned by digest, DozerDB plugin 5.26.32-1.2.0 (sha256 verified), models `Qwen3-235B-A22B-Instruct-2507` (extraction), `gpt-oss-120b` (answers), `E5-Mistral-7B-Instruct` (4096-dimension embeddings), all through the local gateway. 210+ offline tests pass.

Verified live (synthetic `groundwater-subsidence` corpus):
- Project created on the server; the schema (KAG scaffold plus our decision-pathway types, 32 types) committed; KAG added its system types.
- Ingested 4 reviewed passages with 0 failures (about 14 model calls). The graph has 114 entities, many typed with our classes (27 ScientificVariable, 16 ComputationalModel, 10 ScientificMethod, 3 DecisionProblem), 4 Chunk nodes and 112 entity-to-chunk `source` relationships. **Chunk `id` equals our canonical evidence ID** (`ev-gw-drawdown`, ...).
- One question through KAG's solver (25 calls) returned a referenced answer. Every reference's `chunk_id` was one of our evidence IDs, ranked with scores; the drawdown evidence was ranked first and supported both cited statements. Total gateway use: 82 of 200 calls, no 429s.

Findings and limitations:
- KAG rewrites chunk text (quotes, title prefix, one sentence per line). The passage is equivalent after normalisation but not byte-identical, and KAG does not store our source hash or offsets: both must be resolved from our corpus by evidence ID.
- Inside the answer, KAG uses tags `chunk:{step}_{index}`. KAG's trace does not expose the tag-to-document mapping, but its reporter still holds the exact list the answer prompt was given (`generator_reference_all`; each entry's `document_id` is our evidence ID). `scripts/kag_query.py` now writes that list as `answer_chunks`, and the adapter verifies each entry like any other reference and returns `answer_claims` (claim text plus evidence IDs). A tag outside the verified list rejects the whole answer. This is attribution (which passage the model was shown for a claim), not proof the passage supports the claim. Verified offline against the recorded trace; **not yet re-run end to end on the live stack**.
- KAG v0.8.0's knowledge-unit extractor crashes on every model tried because its prompt contradicts itself ("Core Entities" as dict vs string); the schema-free extractor is used instead. The generic template's `default_generator` does not exist in v0.8.0; `llm_index_generator` is used.
- Cause of the Chinese answers (found 2026-11-07): KAG v0.8.0's English `refer_generator_prompt` ends with a second worked example that answers a Chinese question in Chinese, and gpt-oss-120b copies it. Prompt-level probe with the recorded references: stock prompt, 5 of 5 answers in Chinese; `scripts/kag_prompts` English-only prompt, 5 of 5 in English with the citation tags kept. The fix selects our prompts through the project `biz_scene` (`dss`), so KAG's source is untouched. **Not yet confirmed end to end**: the live stack has to be re-created with the new config first (`docs/setup.md`).
- The OpenSPG server makes model calls itself during project creation (config checks), so the gateway must be reachable from the container.
- Not verified: the KAG adapter behind `/retrieve mode=kag` (still 503), failure paths (server down, malformed results, gateway cap reached), quality of the answer or the extracted graph, anything beyond one domain and one question.

## M2 KAG adapter (2026-11-07)

- 238 offline tests pass. The citation resolver is tested against the real trace recorded from KAG (fixtures/kag/groundwater-trace.json): four evidence IDs, duplicates merged by best score, text equal after normalisation (KAG's trace stores newlines as a literal backslash-n; the first version of the resolver missed that and the test against the recording caught it). Tampered text, candidate or invented evidence IDs, malformed references and missing lists are each rejected as a whole. Failure paths tested: OpenSPG server down, KAG failure (including the gateway cap or rate limit, which surfaces as a KAG exit error), malformed or unreadable output, wrong domain, busy, not installed, no secrets in the KAG process environment.
- Live: `KagAdapter.retrieve` ran the real KAG solver for "What does a MODFLOW model need in order to simulate subsidence from pumping?" in 70 s and 47 gateway calls (129 of 200 used in total, no 429s). The MODFLOW evidence ranked first and results carried our hashes and spans. The answer text was again in Chinese for an English question.
- Not verified live: the gateway cap being hit during a KAG run (covered by an offline test of the error path only), quality of answers and graph, other domains.

## M2 persistent hybrid retrieval, pgvector (2026-11-07)

- Offline tests with a fake store always run; 6 database tests run only when a local pgvector database answers (all 19 vector-store tests passed with the database up; 251 passed and 6 skipped without it). They cover idempotent migration, scores equal to the dot product within float32 rounding, atomic replacement (a duplicate-key failure mid-insert leaves the old index intact), stale-index detection (missing, extra, changed-hash and different-model cases), model and domain isolation, the dimension constraint, and the build from a provider batch. Tests found and fixed two defects: Postgres raised a raw dimension error for a different-model query before the stale-index check could run, and the first test double hid that `/answer` also calls the generation endpoint.
- Live (gateway, E5-Mistral-7B-Instruct): `vector-index` stored 4 rows at 4096 dimensions with 1 model call; `compare-backends` (5 calls) found a maximum cosine difference of 6.1e-7 between the in-memory backend and pgvector and identical rankings in all 8 case/mode pairs. Gateway use is 135 of 200 calls with no 429s.
- Honest limits: 4 synthetic cases saturate recall (1.0 everywhere); offline hybrid MRR 0.875 versus 1.0 for embedding backends is a tiny-sample hint only. KAG is not in the comparison (25 to 50 paid calls per question). No approximate index exists at 4096 dimensions.

## M2 crosswalk review preparation (2026-11-07)

`scientific-dss crosswalk-review` records a person's accept, reject or unreview decision (validated: an acceptance needs a reviewer, a date and one of the entry's own candidate IDs; the input is never mutated). `docs/crosswalk-review.md` lists all 9 entries with the catalog's own descriptions, what to check and a recommendation for each. **No entry has been accepted or rejected**: all 9 remain `unreviewed`, so SVO alignment is still unverified and `/integrations` says so.

## Workbench views and corpus admin (2026-11-07)

Added read-only `GET /corpus`, `GET /corpus/{source_id}`, `GET /ontology`; Library, Ontology and Ask KAG parts of the page; and the admin page and API (`/admin`, PDF upload with preview, confirm, delete, active-corpus switch, index status, pgvector rebuild, KAG export).

Checked offline (`tests/test_browse.py`, `tests/test_admin.py`, 297 passed and 6 skipped in all; the skips are the pgvector tests that need a database): both built-in corpora list reviewed and candidate passages correctly; the admin surface is absent without a token; token, localhost Host, Origin and Sec-Fetch-Site are all enforced and checked before the request body; upload size is capped at 64 KiB for unauthenticated callers; domain names and IDs cannot reach a path; a user directory cannot shadow a built-in corpus; PDFs generated in the tests (valid, empty, tiny, corrupt, over the page, character and passage caps, oversize) are refused or stored as specified; a preview writes nothing; a confirmed corpus re-validates hashes and offsets and is retrievable with `synthetic: false`; a failed validation leaves the file unchanged; delete, switch, index status and the pgvector rebuild (with fakes) behave as specified. Checked live over HTTP against a running server: create, preview, confirm, switch and retrieve with a generated PDF.

**Not checked:** the pages rendered in a browser (layout, clicks, the confirm dialog); PDFs from real publishers (two-column layouts, tables, ligatures and equations will extract badly, which is why the preview is mandatory); the pgvector rebuild against the real database and a real corpus; KAG on an admin-created corpus (not automated by design); hostile PDFs beyond the caps (pypdf parses them in-process; keep the app on localhost); multiple server workers.

## Simplified workbench and Tejas defaults (2026-11-07)

The home page is now one question box (Ask), plus Library, Ontology and an Advanced tab that holds search methods, the pathway check, the benchmark and the technical status. Defaults are TACC Tejas: `https://ai.tejas.tacc.utexas.edu/v1`, `gpt-oss-120b` answers, `E5-Mistral-7B-Instruct` embeddings; `OPENAI_API_KEY` alone turns model features on and `DSS_OPENAI_ENABLED=false` turns them off.

Checked: 301 tests pass (`tests/test_default_endpoint.py` covers the defaults; `tests/test_openai.py` now pins the OpenAI values for its mocked direct-OpenAI path). With only a key in `.env` the app chose Tejas and both models and answered "How can pumping cause permanent subsidence?" with two cited claims in English (3 real model calls). The page was driven in headless Chrome: the Ask flow rendered the answer with numbered citations and the cited passage; the Library (with the dimmed candidate passage), Advanced and side-by-side comparison views rendered.

**Not checked:** the Ontology tab, the admin page and the Ask KAG option as rendered pages (the KAG and admin APIs are tested separately); the no-key fallback view; a phone-width layout; the app's own cap of 60 model calls per server process (about 30 questions) is shown on the page but a restart is the only reset.

## Evidence links, relation expansion and context inference (2026-11-10)

Implemented from `docs/design/2026-11-10-evidence-links-expansion-inference.md`. Checked offline: 369 tests pass (6 skipped, pgvector). New tests cover the `about` SHACL shape, entity-graph validation (ten ways to be inconsistent fail closed), label and alias matching, forward-only expansion to depth 1 and 2, the union with a class filter, candidate links being ignored, the three fallbacks, explicit context overriding inference, the Vista client against a mock (only `chat/completions`, key only in the Authorization header, no provider text in errors, attempt budget), the Tejas path through the provider, routing and the shared operation lock, request validation and the policy check for the second endpoint.

Measured: the offline classifier on the 20-question gold set (reviewed by Will Mobley on 2026-11-10), untuned: macro precision 0.76, macro recall 0.55, 3 of 20 empty, 5 exact. The gold classes were drafted by the assistant, then edited by the reviewer; all questions are about groundwater.

**Not verified:** any live Vista call (the job was not running); the Tejas classification call against the real endpoint; the `tejas` and `vista` scores; whether expansion or inferred context improves retrieval (5 passages per domain cannot show it); the workbench page does not yet expose the new options; of the 18 pilot links, 14 were reviewed by Will Mobley on 2026-11-10 (the 4 for `ev-gw-decision` remain `candidate`). With those, "What does MODFLOW 6 need to run?" with `expand: relations` returned `ev-gw-modflow` (named in the question) and, through relations, `ev-gw-drawdown` and `ev-gw-observations` at score 0.0, each with its path (checked against a local server; 372 tests pass).

## Generalized DSS-knowledge layer, ontology 0.2.0, Vista answers, Tapis reader (2026-11-16)

Implemented from `docs/design/2026-11-16-dss-knowledge-layer-and-vista-answers.md` (design review and team discourse applied; the user answered the five open questions the same day). Checked offline: **486 tests pass** (6 skipped: pgvector without a database); `scientific-dss policy-check` passes with the second audited network module (`tapis_jobs.py`, GET only). New tests cover: the six 0.2.0 classes and eight relations (SHACL examples, SPG projection per `guides` target, `about` still not edge-able, attribute vocabularies); the shared `dss` layer (built-in plus user-local merge, ID prefixes, no cross-layer edges or links, `layers` opt-in per request, byte-identical domain results and benchmarks with the layer loaded, `layer_hashes` moving while `corpus_hash` does not, remote backends refusing layers); `GET /guidance` (matching, ranking, inbound chain walk, candidate links ignored, same result under both built-in domains); the shared answer parser and `VistaAnswerer` (reasoning blocks, fences, prose, truncation, caps, fail-closed citations, every failure a `status: failed` row); `InferenceClient.chat` with per-call timeout and bounded attempt budget; `MODEL_PATTERN` with one organization segment; the opt-in `rank_links` ranking; the Tapis reader (host allowlist against lookalikes, no redirects, strict UUID and file names, anchored port pattern, redacted log tail, token never in output or errors) and `vista-discover`; the answer-level benchmark (`AnswerCase` rules, deterministic requests, gold-availability check, `--diff` gate, metric formulas, failed answers counted separately, allowlisted row fields, `assert_no_verbatim`, confined `--out`); and `scripts/build_knowledge_layer.py` (sha256 guard, stable IDs, junk filter, tags, links, in-repo guard, loading as the user-local part).

Measured: the offline context classifier on the reviewed 20-question groundwater gold set moved from macro precision 0.76 to **0.725** (recall 0.55 unchanged, 3 empty, 5 exact) after the six new classes and their signal words were added. Re-recorded, not tuned.

Found and fixed along the way: pypdf's text layer of real PDFs (checked on a USGS report under `data/downloads/`) has no blank lines between paragraphs, so the splitter saw one block per page; `admin._paragraphs` now breaks a block where a line ends a sentence, is shorter than 90 % of the block's typical line and is followed by a line that starts like a paragraph. This changes admin ingestion too (finer, paragraph-aligned passages); the junk filter and the 400-passage cap bound the effect.

**Not verified:** any live Vista call (no FlexServ job was running; the Tapis reader was tested against mocks only; its port pattern is written against the expected endpoint line and must be checked against a real `tapisjob.out`); the `dss` layer holds no text yet (the USGS report could not be downloaded from this session, pubs.usgs.gov refuses automated fetches, and the review and primaries need the user's access), so `experiments/benchmarks/dss-layer-answers.json` does not exist and only the draft questions are committed; `answer-eval` has run only with a fake generator; whether the paragraph heuristic behaves well on two-column publisher PDFs (it is a heuristic on character counts, not layout analysis); whether `rank_links` or the ontology improves anything (the pre-run `--diff` gate exists for that reason).

### Review and cited papers pulled and built (2026-11-16, later the same day)

`scripts/pull_references.py` (new; GET only to api.openalex.org and the open-access PDF URLs it reports) resolved the review's reference list through OpenAlex: 154 of 156 referenced works fetched with metadata; 170 citation keys parsed from the PDF, 153 attached to works by DOI or squashed-title match, 17 unmatched (old books, workshop papers, degraded entries). Open-access PDFs: **35 downloaded**, 9 open copies failed (ACM, ScienceDirect and two repositories refuse automated downloads, one rate-limited), **110 paywalled**; the DOI list is in `data/pdfs/refs/to-fetch.tsv`. Of the six pilot primaries only Gingerich and Conati 2015 has an open copy; the locus-of-control and highlighting studies are paywalled.

`scripts/build_knowledge_layer.py --record-hash` then built the user-local `dss` part from the review plus the 35 open papers. A first pass with pypdf showed two defects: pypdf ran words together in two of the sources (the review at 215 long tokens per 1000 words, one paper at 368; the rest under 11), which would have defeated token and trigram matching, and Wiley's footer boilerplate survived as passages. The script now prefers poppler's `pdftotext` when it is installed (it is on this machine; `--extractor pypdf` pins the fallback), treats page breaks as paragraph breaks, removes lines that recur on three or more pages (running headers and footers), page marks and publisher boilerplate, and skips an unreadable source instead of aborting. Second pass: **36 sources built, none skipped** (pdftotext also read the AES-locked paper that pypdf could not), 3819 raw passages, 486 dropped (mostly reference-list entries), **3333 candidate passages**; the review gives 199 paragraph-aligned passages with a median of 555 characters and no squashed words. The layer loads beside the groundwater domain; nothing is reviewed yet, so retrieval over the layer returns nothing until tags are promoted. Not verified: passage quality beyond spot checks of the review (two-column reading order in the other papers was not inspected); the heuristics can still split or merge at wrong places.

### Live Tapis and FlexServ, first contact (2026-11-16, later the same day)

With the user's Tapis JWT (`public` tenant): `vista-discover --list` returned the user's 12 FlexServ jobs with states; `vista-discover --job c1f0b981-...-007` read the running job's record (app `FlexServ-1.4.0`, exec system `vista-test-nairr`, app args as recorded) and, after the Files API path was added (the Jobs output routes refuse running jobs with `JOBS_JOB_NOT_TERMINATED`), its `tapisjob.out`, and printed `DSS_INFER_BASE_URL=https://vista.tacc.utexas.edu:60235/v1` and `DSS_INFER_MODEL=Qwen/Qwen3.5-0.8B`. The stored Bearer token from the 2026-11-10 job was rejected with 401 on every route (`infer-eval --infer-backend vista` therefore recorded 20 errors in 3.8 s, no measurement); with the token of the running job, supplied by the user, `/v1/flexserv/models/loaded` answered 200 but listed no model and chat answered 502 "backend unavailable" while the model server started. The inference evaluation and the five-call generation probe (`experiments/benchmarks/groundwater-answer-probe.json`, hybrid configuration) run once a model is loaded; results are recorded below when available. Offline diff gate on that probe: `ontology-expand-rank` and `lexical` retrieve a different top-5 from `hybrid` on 3 of 5 cases, so the configuration axis is not vacuous on even this corpus.

**Job `c1f0b981` diagnosis (2026-11-16, 15:10 UTC).** The job's `tapisjob.out` (read through the Tapis Files API; the log is ANSI-coloured, so filters must strip escape codes first) shows the FlexServ gateway 1.4.7 starting a managed Transformers backend for `Qwen/Qwen3.5-0.8B` (with `Qwen/Qwen3-Embedding-0.6B` as embedding model), the weights loading, and the warm-up completion failing with `TypeError: causal_conv1d_fn() got an unexpected keyword argument 'use_cache'` in `transformers/models/qwen3_5/modeling_qwen3_5.py` (the Gated DeltaNet linear-attention layer). The gateway logged "Failed to load managed default models after backend readiness" at 14:50:34 UTC, the backend exited, and every later request (ours and the user's browser) received 502 "backend unavailable". The job stays RUNNING while serving nothing. Conclusion: the current FlexServ image cannot run the Qwen3.5 architecture (0.8B, 27B and 35B-A3B all use it); `Qwen/Qwen3-32B` (standard attention) ran on FlexServ on 2026-11-09 and is the model to start. No inference or generation measurement was possible from this job.

### Working FlexServ configuration found (2026-11-17)

The user resubmitted last week's job (`afe1a455`, started 14:03 UTC): same app `FlexServ-1.4.0` version `1.4.0`, same `latest` image and gateway 1.4.7, same model `Qwen/Qwen3.5-0.8B`, but different app arguments (`--serving-profile decode --attn-implementation sdpa --dtype bfloat16 --continuous-batching true --cb-hybrid-cache auto --model-timeout 186400 --quantization none --trust-remote-code false --is-distributed 0 --flexserv-port 8000`). This time the backend loaded the weights, initialized continuous batching (74 GB available for the paged cache on the GH200) and passed warm-up: `/v1/flexserv/models/loaded` lists `FLEX:PRI:Qwen/Qwen3.5-0.8B` as default. The 2026-11-16 crash is therefore attributed to the argument set (`--cb-hybrid-cache off`, `flash_attention_3`, `balanced`), not to the image or the app version. `vista-discover --list` and `--job` found the job and its port (60787) through Tapis; the job's own token was read from `flexserv_access_info.txt` on the user's instruction (`--write-env`, new) and accepted (200). Logs of last week's finished jobs were not retrievable through the Jobs output routes (HTTP error), so the comparison rests on the job records' `appArgs`.

### First live Vista measurements, Qwen/Qwen3.5-0.8B (2026-11-17, job afe1a455)

- Sanity chat: `READY` in 0.4 s.
- `infer-eval --infer-backend vista`: 20 calls in 49 s (about 2.5 s each), 0 errors; macro precision **0.55**, macro recall **0.30**, 0 exact matches, 1 empty. The offline term matcher scores 0.725 / 0.55 on the same reviewed gold set; the small model returns one (usually correct) class per question. Row-level output in `work/infer-eval-vista.json` (local).
- `answer-eval --benchmark groundwater-answer-probe --configs hybrid --generator vista` (5 calls, k=5): **parse-failure rate 0.8**: 2 replies truncated at 1800 tokens (108 s and 41 s), 2 unparseable (4 s each), 1 answered with 4 claims in 7.6 s. The one answer cited 3 of the 5 retrieved passages, citation accuracy 0.33 against the single gold passage, evidence coverage 1.0, and repeated passage text verbatim (`raw_verbatim_check` flagged it; the committed results file holds no text). Results: `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3.5-0.8B-20261117T141035Z.json`; raw replies under `work/answer-eval/` (local).
- Verdict against the spec's go/no-go (at most 1 of 5 parse failures, median latency at most 120 s): **no-go for Qwen3.5-0.8B as the pilot generator**; the pipeline itself (discovery, auth, retrieval, generation, parsing, scoring, incremental rows, raw capture) ran end to end. The pilot proceeds with `Qwen/Qwen3-32B` using the working FlexServ argument set.

### Model switched in place to Qwen/Qwen3-32B (2026-11-17, job afe1a455)

On the user's request the running job was repointed instead of resubmitted: `GET /v1/models?complete=true` showed `Qwen/Qwen3-32B` in the private repository (65.5 GB); `POST /v1/flexserv/models/unload` evicted the 0.8B (GPU use 53.8 to 2.8 GB); a chat request naming the 32B triggered the load (the gateway returned 502 after its 300 s proxy timeout, but `/v1/flexserv/models/loaded` then listed the 32B; GPU use 91.1 GB with the paged cache); two sanity chats answered `READY` in 0.3 to 0.4 s. The five-call generation probe and the 20-question inference evaluation against the 32B follow in this record. The job's two-hour wall clock (queue `gh-dev`) ends about 16:03 UTC.

### Qwen/Qwen3-32B measurements (2026-11-17, job afe1a455, model switched in place)

- Generation probe (`groundwater-answer-probe`, hybrid, k=5, 5 calls): **parse-failure rate 0.0**; 4 answered, 1 correct abstention on the adversarial question ("No evidence provides a specific pumping rate..."); every gold passage cited (evidence coverage 1.0 on the four answerable cases); citation accuracy 0.56 (the model also cites related retrieved passages beyond the single gold one, which the probe's one-passage gold under-rewards); latency 7 to 33 s, mean 24 s; no verbatim copying flagged. **Go** under the spec's criteria (at most 1 of 5 failures, median latency at most 120 s). Results: `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T142859Z.json`.
- `infer-eval --infer-backend vista` (20 calls, 41 s): macro precision **0.5625**, macro recall **0.9292**, 0 errors, 0 empty, 0 exact. The 32B returns the maximum four classes almost every time, so recall is high and precision modest; the offline matcher (0.725 / 0.55) and the 0.8B (0.55 / 0.30) trade the other way.

| Generator | Parse failures (of 5) | Status correct | Evidence coverage | Mean latency | Class inference P / R |
|---|---|---|---|---|---|
| Qwen3.5-0.8B | 4 | 1 / 5 | 0.2 | 33 s (incl. truncations) | 0.55 / 0.30 |
| Qwen3-32B | 0 | 5 / 5 | 0.8 (1.0 on answerable) | 24 s | 0.56 / 0.93 |
| offline matcher | n/a | n/a | n/a | n/a | 0.725 / 0.55 |

These are five synthetic groundwater cases: a pipeline and generator check, not a scientific result.

- Five-configuration pass on the probe with the 32B (25 calls, 14:32 to 14:44 UTC; `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T143216Z.json`): every configuration parsed 5 of 5, answered 4 and abstained correctly on the adversarial case; evidence coverage 0.8 everywhere (1.0 on the four answerable cases). The synthetic groundwater corpus has only four reviewed passages, so every configuration retrieves the same four at k=5 and differs only in their order; `hybrid`, `ontology-infer` and `ontology-expand` produced identical citation sets, while `lexical` and `ontology-expand-rank`, which order the passages differently, led the model to cite more passages (citation accuracy 0.375 versus 0.5625 against the one-passage gold). Passage order in the prompt therefore measurably changes what the 32B cites; the comparison of configurations themselves needs the dss-layer benchmark, where the pool is 3333 passages and k=5 is a real cut.

### Pilot primaries added (2026-11-17)

The user fetched the five paywalled pilot primaries through institutional access (Carenini et al. 2014 CHI; Toker and Conati 2014 UMAP, sliced from the 532-page LNCS proceedings to its 12 pages with pypdf after pdftotext located it; Ziemkiewicz et al. 2011 VAST and 2013 TVCG; Crouser et al. 2020 EuroVis short paper, AES-locked for pypdf and read by pdftotext). Manifest entries carry `pilot_primary: true` and `redistributable: false`. Rebuilt with `--record-hash`: **41 sources, 3684 candidate passages, none skipped**; the layer loads beside the groundwater domain. Still none reviewed: tagging and linking for the pilot questions is the next step.

### Pilot authoring drafted (2026-11-17)

From a reading of the review and the six primary studies, the assistant drafted `knowledge/dss/tags.json` (54 passages with concept tags), `entities.json` (60 entities: 12 publications, 14 findings, 7 claims, 1 uncertainty, 7 guidances, 6 applicability conditions, 5 requirements, 5 artifacts, 3 methods; 74 typed edges) and `authored-links.json` (147 passage-to-entity links, all `candidate`), plus `experiments/benchmarks/dss-layer-answers.json` (12 cases; all 41 dss-layer gold IDs are tagged). `tests/test_dss_layer_files.py` keeps these consistent with the ontology and the benchmark schema; the `dss_layer` test fixture now isolates the committed built-in entities from the synthetic tests. A validation build into a scratch directory (reviewer recorded as `draft-unreviewed`, nothing written under `data/`) loaded 54 reviewed passages and 147 links; `answer-eval --dry-run` found every gold ID; the offline diff gate showed every configuration retrieving a different top-5 from `hybrid` on real cases (ontology-infer, -expand and -expand-rank differ on 5 of 12, lexical on all 12); `GET /guidance?phase=EvaluationChoice&class=Alternative` returned three guidances with chains of 1 to 19 entities back to publications. **Not reviewed by a person yet**: the user promotes with the build's `--reviewer` and `link-review --layer dss --all`.

### First full pilot run, Qwen/Qwen3-32B, draft gold (2026-11-17, 14:59 to 15:27 UTC)

`answer-eval --domain groundwater-subsidence --generator vista --keep-raw` against the scratch build of the dss layer (tags and links promoted under the placeholder reviewer `draft-unreviewed`; the user's review had not happened yet): 12 cases x 5 configurations = **60 calls, 0 parse failures**, mean latency 26 to 30 s per configuration. Both adversarial cases abstained in all five configurations. Results file `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T145904Z.json`; raw replies under `work/answer-eval/` (local); one lexical-configuration claim repeated passage text verbatim (flagged in the header; the committed file holds no text).

| Configuration | Answered / abstained | Status correct | Retrieval recall | Citation accuracy | Evidence coverage | Limiting coverage |
|---|---|---|---|---|---|---|
| lexical | 10 / 2 | 1.00 | 0.25 | 0.28 | 0.16 | 0.20 |
| hybrid | 10 / 2 | 1.00 | 0.27 | 0.38 | 0.25 | 0.40 |
| ontology-infer | 8 / 4 | 0.83 | 0.23 | 0.38 | 0.18 | 0.40 |
| ontology-expand | 9 / 3 | 0.92 | 0.30 | 0.46 | 0.23 | 0.40 |
| ontology-expand-rank | 10 / 2 | 1.00 | **0.37** | **0.51** | **0.30** | 0.20 |

Reading: retrieval is the bottleneck, not generation. The drafted gold lists 4 to 9 supporting passages per case while k=5, so recall is capped by construction, and on most cases the model cited what it was given (coverage tracks recall). `ontology-expand-rank` retrieved the most gold (recall 0.37 vs 0.27 for hybrid) and had the best citation accuracy; its gains were on provenance (coverage 0.50 vs 0.00 for hybrid), cross_layer (0.75 vs 0.50; the stakeholders/trade-offs case reached both the dss and the domain passage) and when-to-adapt (0.75 vs 0.25). `ontology-infer` lost on factual cases where the inferred class filter excluded the components passages (it abstained on q01) and on the cross-layer cases, where a wrong filter left only domain or only layer text. The contradiction case (q06) is the clear failure: no configuration retrieved the Carenini 2014 result passages (evidence coverage 0), and only 1 to 2 of the 5 limiting passages reached the prompt. Twelve cases cannot rank configurations statistically; these are first measurements on draft gold.

Follow-ups this run points at: raise k (or make it per-configuration) so that supporting sets of 5 to 9 can be covered; review the drafted tags so the pilot primaries' result passages carry the concept tags that the class filters select on; consider ranking link-reached evidence above depth-2 reach (the `rank_links` fusion treats both equally after depth).

### Retrieval fixes after the first pilot (2026-11-17, 15:40 UTC)

Changes (user: "do this"): `answer-eval` default k 5 → 8; `rank_links` gained a second ranking of passages linked directly to a named entity (depth 0) above depth-2 reach; new opt-in `soft_context` (inferred classes boost rather than filter) and configuration `ontology-soft-expand-rank`; the Carenini 2014 result passages (044 to 049, 051, 066) tagged `Finding`/`ScientificClaim`/`Artifact` and linked to the highlighting claim and the adaptive-highlight artifact, which gained aliases ("highlighting", "de-emphasis", "bolding", ...) so highlighting questions seed it. 498 tests pass. Offline retrieval recall of the supporting gold on the 12 cases (scratch build, draft links promoted):

| Configuration | k=5 | k=8 | q06 (contradiction) at k=8 |
|---|---|---|---|
| lexical | 0.25 | 0.28 | 0.00 |
| hybrid | 0.27 | 0.30 | 0.00 |
| ontology-infer | 0.21 | 0.26 | 0.00 |
| ontology-expand | 0.32 | 0.36 | 0.00 |
| ontology-expand-rank | 0.33 | 0.39 | 0.38 |
| ontology-soft-expand-rank | 0.33 | **0.43** | 0.38 |

Limiting-passage recall rose from 0.40 to 0.60 for every non-lexical configuration at k=8. Soft mode recovers the cross-layer case x02 that hard inference lost (0.50 vs 0.00) and matches expand-rank elsewhere. Expansion still loses to hybrid on q03 (user-modelling techniques: no entity in the question seeds the graph) and q04 (locus of control: the many LOC passages crowd the top 8), which are the next authoring targets (aliases on the method entities; finer LOC findings).

### Paired slice after the fixes, Qwen/Qwen3-32B, k=8 (2026-11-17, 15:46 to 15:58 UTC, 24 calls)

Run before the job's wall clock ended: `--configs ontology-soft-expand-rank,hybrid`, one repetition, draft gold, scratch build. Results `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T154608Z.json`.

| Run / configuration | Retrieval recall | Citation accuracy | Evidence coverage | Limiting coverage | Status correct |
|---|---|---|---|---|---|
| first pilot, k=5, hybrid | 0.27 | 0.38 | 0.25 | 0.40 | 12/12 |
| first pilot, k=5, ontology-expand-rank | 0.37 | 0.51 | 0.30 | 0.20 | 12/12 |
| after fixes, k=8, hybrid | 0.30 | 0.36 | 0.23 | 0.60 | 12/12 |
| after fixes, k=8, ontology-soft-expand-rank | **0.43** | **0.60** | 0.28 | 0.20 | 11/12 |

Delta: the retrieval fixes landed (supporting-gold recall 0.37 to 0.43 for the best configuration, 18 % relative; the contradiction case went from no Carenini result passage to 0.38 coverage) and the model's citations became more accurate (0.51 to 0.60), but evidence coverage did not follow (0.30 to 0.28): with eight passages in the prompt the 32B cites a subset of what it is given, and on two cases it did worse (x01 coverage 1.00 to 0.50; x02 abstained although the observation passage was retrieved). One repetition on 12 cases cannot separate these from noise; the three-repetition rerun needs a new job. Both runs used draft gold.

### Per-layer share of k (2026-11-17, 16:45 UTC)

Opt-in `layer_balance` added (499 tests pass): each layer with any ranked passage keeps at least one slot in the top k. Offline on the scratch build, the cross-layer case x02 goes from one gold passage (the dss one; the groundwater observation passage was crowded out by eight passages linked to the highlighting entity) to both gold passages under `ontology-soft-expand-rank-balanced`, with the promotion reported in the response; x01 already held both and is unchanged. Not yet run with the model.

A new FlexServ job (`9ace1833`, created 16:01 UTC, port 60013) came up with the 0.8B and was switched in place to `Qwen/Qwen3-32B` (unload, on-demand load, about five minutes; 91 GB in use). The three-repetition rerun (`lexical,hybrid,ontology-expand-rank,ontology-soft-expand-rank`, k=8, 144 calls, draft gold) started 16:33 UTC; results are recorded below when it completes.

### Authoring for q03 and q04 (2026-11-17, 16:55 UTC, offline)

Added a `ScientificMethod` entity for statistical and machine-learning user modelling with aliases ("model users", "classifiers", "deep learning", ...), aliases on the eye-tracking and interaction-log method entities, aliases on the locus-of-control claim ("locus of control", "internal/external locus of control"), and links from the primaries' result passages to that claim (61 entities, 75 edges, 198 links). Offline supporting-gold recall at k=8 on a second scratch build:

| Configuration | Mean | q03 | q04 | q06 | x02 |
|---|---|---|---|---|---|
| hybrid | 0.30 | 0.20 | 0.44 | 0.00 | 0.50 |
| ontology-expand-rank | 0.52 | 1.00 | 0.78 | 0.38 | 0.00 |
| ontology-soft-expand-rank | 0.56 | 1.00 | 0.78 | 0.38 | 0.50 |
| ontology-soft-expand-rank-balanced | **0.60** | 1.00 | 0.78 | 0.38 | 1.00 |

**Caveat that must travel with these numbers.** The links were authored with the benchmark questions in view, so part of the gain is the ontology delivering knowledge that was curated toward those questions. What the comparison shows is that, given reviewed links, the typed-relation path moves the right passages into the top k where text similarity does not; it does not show generalization to unseen questions. A held-out question set, written before any new authoring, is the honest next measurement. These runs are offline retrieval only; the model rerun in progress still uses the earlier scratch build.

### Three-repetition rerun after the fixes, Qwen/Qwen3-32B, k=8 (2026-11-17, 16:33 to 17:48 UTC, 144 calls)

Job `9ace1833` (port 60013), `--configs lexical,hybrid,ontology-expand-rank,ontology-soft-expand-rank --repetitions 3 --k 8 --keep-raw`, draft gold (placeholder reviewer `draft-unreviewed`), the first scratch build (before the q03/q04 authoring). **144 calls, 0 parse failures, exit 0**, 28 to 31 s mean latency. Results `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T163347Z.json`; raw replies under `work/answer-eval/` (local); log `work/pilot3-32b.log`. One lexical-configuration claim (q01) repeated passage text verbatim; the header records it and the committed file holds IDs and numbers only.

| Configuration | Answered / abstained (36 runs) | Status correct | Retrieval recall | Citation accuracy | Evidence coverage | Limiting coverage |
|---|---|---|---|---|---|---|
| lexical | 27 / 9 | 0.92 | 0.28 | 0.33 | 0.20 | 0.20 |
| hybrid | 30 / 6 | 1.00 | 0.30 | 0.35 | 0.23 | 0.53 |
| ontology-expand-rank | 27 / 9 | 0.92 | 0.39 | **0.60** | **0.32** | 0.40 |
| ontology-soft-expand-rank | 27 / 9 | 0.92 | **0.43** | 0.60 | 0.27 | 0.40 |

Delta against the first pilot (k=5, one repetition, 145904Z), same configuration where it existed:

| Configuration | Recall | Citation accuracy | Evidence coverage | Limiting coverage |
|---|---|---|---|---|
| lexical | +0.03 | +0.05 | +0.03 | 0.00 |
| hybrid | +0.03 | -0.02 | -0.02 | +0.13 |
| ontology-expand-rank | +0.02 | **+0.09** | +0.02 | **+0.20** |
| ontology-soft-expand-rank (new) | +0.06 vs expand-rank at k=5 | +0.08 | -0.04 | +0.20 |

Repetition spread: retrieval is deterministic (recall identical across the three repetitions for every configuration), and the generator varied little at temperature 0 (citation accuracy range at most 0.03, evidence coverage range at most 0.03 within a configuration). The 24-call paired slice of 15:46 UTC predicted this rerun within 0.01 on every metric for the two configurations it covered, so one repetition on this benchmark is a usable preview and the three repetitions bought confidence, not new information.

Reading, per capability (evidence coverage; citation accuracy in brackets):

- **Where the typed-relation path wins.** Provenance 0.62 [1.00] for both ontology configurations against 0.12 [0.14] lexical and 0.00 [0.00] hybrid. Contradiction (q06) 0.25 [0.80] against 0.00 for lexical and hybrid: the Carenini 2014 result passages now reach the prompt through the tagged links, and the model cites them. Applicability (q09, q11) 0.29 [0.50] for expand-rank against 0.16 [0.28] hybrid, carried by the when-to-adapt case (coverage 0.75 vs 0.25). Citation tracing [1.00] against [0.60] hybrid at the same coverage.
- **Where it loses.** Factual (q01, q03): coverage 0.10 against 0.37 hybrid. On q01 both ontology configurations retrieve 0.80 of the gold but the model cites only 0.20 of it (hybrid retrieves 0.80 and cites 0.53): the ordering puts link-reached passages first and the model cites from the top. On q03 the ontology configurations retrieve no gold at all (hybrid 0.20); this is the case the 16:55 UTC authoring addresses offline (1.00) and it has not been run with the model.
- **Wrong abstentions, all three repetitions each.** Lexical abstained on x01 (stakeholders/trade-offs: it never retrieves the dss guidance passage). Both ontology configurations abstained on x02 (observations/highlighting): expand-rank retrieved none of the gold (the eight highlighting-linked passages filled k), soft mode retrieved the dss gold passage but not the groundwater observation passage, and in both the model declined to answer a cross-layer question with half its evidence. This is the exact case `layer_balance` was added for; its live run is recorded below.
- **Hybrid's limiting coverage (0.53) is the one metric where it leads**, because the only case with limiting passages is q06 and hybrid's top 8 holds more of the review's caveat passages while holding none of the primary's result passages.

Hypothesis from the spec, restated against these numbers: ontology expansion with link ranking improves evidence and limiting coverage on citation-tracing, contradiction, provenance and cross-layer cases relative to lexical and hybrid (supported on provenance, contradiction, one of two cross-layer cases, and citation accuracy on tracing), with no loss on factual cases (**not supported**: factual coverage fell from 0.37 to 0.10). Twelve cases and draft gold; not a statistical ranking.

### Balanced configuration with the model, Qwen/Qwen3-32B, k=8 (2026-11-17, 17:49 to 18:00 UTC, 12 calls)

Run in the last minutes of job `9ace1833`: `--configs ontology-soft-expand-rank-balanced --repetitions 1 --k 8 --keep-raw`, same scratch build and draft gold as the rerun. 12 calls, 0 parse failures, 10 answered, both adversarial cases abstained, status correct 12/12. Results `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T174934Z.json`; log `work/pilot4-balanced-32b.log`. One claim on q01 repeated passage text verbatim (header; committed file holds no text).

| Configuration (same build, k=8) | Status correct | Retrieval recall | Citation accuracy | Evidence coverage | Limiting coverage |
|---|---|---|---|---|---|
| hybrid (rerun, 3 reps) | 1.00 | 0.30 | 0.35 | 0.23 | 0.53 |
| ontology-soft-expand-rank (rerun, 3 reps) | 0.92 | 0.43 | 0.60 | 0.27 | 0.40 |
| ontology-soft-expand-rank-balanced (1 rep) | **1.00** | **0.51** | **0.63** | **0.38** | 0.40 |

Per case, ten of twelve rows are identical to the soft-expand-rank repetition 1 (same retrieved IDs, same status, coverage within the generator's spread). The two that moved:

- **x02 (cross-layer, observations/highlighting): abstained → answered, recall 0.50 → 1.00, coverage 0.00 → 1.00.** `layer_balance` promoted the groundwater observation passage into the eighth slot beside the seven highlighting passages, and the model cited both gold passages. This is the effect the option was added for, now shown with the model, on one repetition.
- **q03 (factual, user-modelling techniques): recall 0.00 → 0.40, coverage 0.00 → 0.40.** This is **not** `layer_balance` (q03 is a dss-only case). The 16:55 UTC authoring edited the committed `knowledge/dss/entities.json` (user-modelling method entity and aliases), and the built-in layer is merged at load, so this run saw the new entities while the rerun (loaded at 16:33 UTC) did not. The new links were not in the scratch build, which is why q03 reached 0.40 here and 1.00 offline on the second build. The q03 gain therefore belongs to the authoring, with the circularity caveat recorded above, and this run is not a pure `layer_balance` comparison.

Two consequences for the records. First, the result header's `layer_hashes` cover passage text only; the entity graph and links are not hashed, so two runs with equal hashes can differ in retrieval, as these two did. Adding an entities-and-links hash to the header is a follow-up. Second, built-in layer files edited mid-session reach the next run without a rebuild, which is convenient for authoring and a trap for comparisons; the record of any run should name the commit or mtime of `knowledge/dss/entities.json`.

Where the day ends (all on draft gold, one scratch build, 12 cases): against hybrid at the same k, the best ontology configuration retrieves 0.51 of the supporting gold instead of 0.30, cites with 0.63 accuracy instead of 0.35, covers 0.38 of the gold evidence instead of 0.23, and abstains correctly on both adversarial cases. The open losses are factual coverage on q01 (retrieved 0.80, cited 0.20 under every ontology configuration: the model cites from the top of the list and link-reached passages rank first) and hybrid's lead on limiting coverage for the contradiction case. Not yet measured with the model: the second build with the q03/q04 links (offline recall 0.60). Not yet written: the held-out question set that would separate curated-toward-the-questions gains from generalization.

### Ranking check on the factual regression, and the size of the retrieval pool (2026-11-17, 18:30 UTC, offline)

**The factual regression is not a ranking failure.** On q01 every configuration places the same four gold passages in positions 1 to 4; only their order differs. The raw replies show why coverage fell: under the ontology configurations the model answered all five component definitions from passage 010 alone (the Figure 1 caption, which defines all five), a correct single-source answer that the evidence-coverage metric scores at 0.20; under hybrid, where 010 sat third, it spread four claims over 010 and one over 035, 033 and 013. A weight sweep that scaled the two graph rankings in the fusion (1.0, 0.75, 0.5, 0.33, 0.25) changed no factual recall, left top-3 gold placement at 0.65 to 0.67 for every weight, and lowered q13 (0.50 to 0.25) at 0.75 and 0.5 and q04 (0.78 to 0.56) at 0.33 and 0.25. The weight option was not kept. What the factual rows measure is citation style under a different passage order, and the honest fix is a gold notion of sufficiency (one passage can suffice) or the human rubric pass, not a ranking change.

**The retrieval pool is 62 passages, not 3,684.** `Retriever` searches reviewed passages only. The promoted layer has 58 reviewed dss passages (32 of the review's 199, 26 from the five primaries) and the groundwater domain 4, so every recall and coverage number above was measured against a pool of 62, of which the benchmark's gold is a large share. The 3,626 candidate passages were never retrievable. This makes the pilot an easier test than the corpus size suggests and it must travel with the numbers. Promoting the rest of the review as reviewed Evidence without concept tags (no links) would make the pool realistic and is a precondition for the held-out set below.

**Held-out question set drafted:** `experiments/benchmarks/dss-layer-answers-heldout.draft.json`, 13 cases (10 single-layer across all seven capabilities, 2 cross-layer, 1 adversarial) from review sections no existing case or authored link targets. Gold chosen by reading; no entity seeds; no links authored. Of its gold passages only those shared with the existing set are reviewed today, so running it needs the promotion above first. It has not been run, offline or with the model.

### Held-out design: questions from the review, answers from the primaries, review excluded (2026-11-17, 19:20 UTC, offline)

User direction: draw the questions from claims the review makes with a citation, but search the whole corpus minus the review, so the system has to find the primary evidence the review cites. Built: `exclude_sources` on `RetrievalRequest` and `AnswerCase` (pool filter, echoed in the response, gold gate refuses gold inside an excluded source), and `--promote-sources KEY,...|all` on the build script (every kept passage of those sources becomes reviewed Evidence without concept tags, so it is searchable by text only; `--reviewer` still required). 501 tests pass.

New held-out set `experiments/benchmarks/dss-layer-answers-heldout.draft.json`: 17 cases (14 single-layer over all seven capabilities, 2 cross-layer, 1 adversarial), each a review claim with a citation whose paper is built locally (Lallé, Toker and Conati 2021; Lee et al. 2019; Sims and Conati 2020; Gingerich and Conati 2015; Conati et al. 2015 and 2017; Toker and Conati 2014; Lallé and Conati 2019; Ziemkiewicz et al. 2013; Todi et al. 2021; Zhang et al. 2021; Metoyer et al. 2018; Zhou et al. 2023; Liu et al. 2020; Xu et al. 2020; Kim et al. 2016; Alves et al. 2020), every case excluding `dk-yanez2025`, gold chosen by reading the cited paper's passages, no entity seeds, no links authored. Three of the claims are ones where the primary says less than the review implies (Ziemkiewicz et al. found no extraversion effect on accuracy; Metoyer et al. use the SVM for statistics, not the four Ws; Lallé et al. found no main effect), which is the kind of thing the pipeline is meant to surface.

Offline supporting-gold recall at k=8 on a scratch build with every source promoted (pool 3,688 passages; the earlier runs had 62):

| Configuration | Held-out (16 scored) | Held-out top-3 | Existing benchmark (10 scored) | Existing on the 62-pool (for reference) |
|---|---|---|---|---|
| lexical | 0.11 | 0.07 | 0.00 | 0.28 |
| hybrid | 0.26 | 0.21 | 0.07 | 0.30 |
| ontology-expand-rank | 0.15 | 0.09 | **0.43** | 0.39 |
| ontology-soft-expand-rank | **0.34** | **0.29** | 0.28 | 0.43 |
| ontology-soft-expand-rank-balanced | 0.34 | 0.29 | 0.28 | 0.60 (second build) |

Reading:

- **The 62-passage pool inflated every text baseline.** On the realistic pool hybrid recall on the existing benchmark fell from 0.30 to 0.07 and lexical to 0.00. The offline text backends are toy-grade (token overlap normalized by passage length, and a 256-dimensional signed character-trigram vector): on 3,688 passages the lexical ranking is topped by short quiz items from the Mini-VLAT paper that happen to contain "what" and "which", and hybrid puts one of them above the review's own components section. A real embedding backend is the fair text baseline, and until one is used no claim about "ontology versus text search" should be read as more than "ontology versus these two offline heuristics".
- **On the existing benchmark the authored links carry the result** (expand-rank 0.43 while hybrid is 0.07): the links point at the gold. That is the circularity caveat made visible.
- **On the held-out set, where no link points at any gold passage, soft expansion still beats hybrid** (0.34 vs 0.26) and never loses on a case; the gains come from tagged passages in the cited papers that the inferred classes boost (Gingerich and Conati, Conati et al. 2017 and the domain passages). The hard class filter hurts (0.15): on an untagged pool it hides most of what text search finds. Absolute recall is low for every configuration, and the bottleneck is the text backend, not the graph.
- **The held-out set has not been run with the model**, and its gold has not been reviewed by anyone but the assistant.

### Live, job on port 60470 (2026-11-17, 22:53 UTC onward)

The new FlexServ job came up with `Qwen/Qwen3.5-0.8B` and, new since the earlier jobs, `Qwen/Qwen3-Embedding-0.6B` loaded as an embedding model. Switched to `Qwen/Qwen3-32B` in place (unload 22:54, first request 502 at the 300 s gateway timeout, loaded 23:01 UTC). The user had rebuilt the local layer with `--promote-sources all` (3,684 reviewed passages, 198 reviewed links), so the live runs below use the user's pool, not a scratch build. The held-out gold gate passed on it; the ontology configurations retrieve a different top 8 from hybrid on 11 of 17 held-out cases.

**Embeddings probe (Step 8 of the plan, outstanding since 2026-11-16).** `POST /v1/embeddings` with `Qwen/Qwen3-Embedding-0.6B` returned 1024-dimensional vectors for two short sentences in 1.2 s (17 prompt tokens; cosine 0.39 between two unrelated sentences). FlexServ serves embeddings. This is the candidate real text baseline for the pool-size problem recorded at 18:30 UTC; using it would mean a `vista` embedding backend through the audited `inference.py` client, which is a policy change (the OpenAI-compatible provider's host allowlist does not include Vista) and needs the user's approval before any code.

### Held-out set live, Qwen/Qwen3-32B, review excluded, user's promoted pool (2026-11-17, 23:01 to 23:22 UTC, 34 calls)

`--benchmark dss-layer-answers-heldout.draft --configs hybrid,ontology-soft-expand-rank --repetitions 1 --k 8` on job port 60470. 34 calls; one parse-level failure per configuration (p06: the model cited an ID that was not in its eight passages, counted as `unretrieved_citation`); one hybrid claim on p02 repeated passage text verbatim (header; the committed file holds no text). Results `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T230131Z.json` (its header's `benchmark` field is null; the stem is recorded from the next run on).

| Configuration (17 cases) | Answered / abstained / failed | Status correct | Retrieval recall | Citation accuracy | Evidence coverage |
|---|---|---|---|---|---|
| hybrid | 12 / 4 / 1 | 13/17 | 0.28 | 0.29 | 0.20 |
| ontology-soft-expand-rank | 12 / 4 / 1 | 13/17 | **0.35** | **0.42** | **0.26** |

Both configurations abstained wrongly on p08 (reinforcement learning: one of five gold passages retrieved) and p11 (Liu et al. scope: none retrieved); soft expansion also abstained on p01 (Lallé et al. main effect: none retrieved) where hybrid answered with no gold cited. Soft expansion answered p14 and both cross-layer cases where hybrid retrieved no gold. The adversarial case abstained under both. Citation accuracy on the contradiction cases was 0.75 against 0.38.

Reading: on questions whose gold passages carry no authored link, the ontology path still retrieves more of the gold than the offline hybrid (0.35 vs 0.28) and the model cites more accurately from it, through class boosts on tagged passages in the cited papers. Absolute numbers are low for both because the pool is 3,684 passages and the offline text signals are weak; the real-embedding measurements below are the fair comparison.

### Real embeddings from the job: offline recall on the user's pool (2026-11-17, 23:10 UTC)

The `vista` backend built this evening (user: "this is fine"), `Qwen/Qwen3-Embedding-0.6B`, 3,688 passages embedded once in 1 min 51 s (116 calls) and cached under `data/vectors/` (80 MB, no text). Supporting-gold recall at k=8; `vector-vista` is the embedding alone, `hybrid-vista` fuses it with token overlap as the offline hybrid does:

| Configuration | Held-out (16 scored) | Held-out top-3 | Existing benchmark (10 scored) |
|---|---|---|---|
| hybrid (offline) | 0.26 | 0.21 | 0.07 |
| hybrid-vista | 0.33 | 0.21 | 0.08 |
| **vector-vista** | **0.45** | **0.33** | 0.22 |
| ontology-soft-expand-rank (offline) | 0.34 | 0.22 | 0.56 |
| ontology-soft-expand-rank-vista | 0.37 | 0.25 | 0.57 |
| ontology-soft-expand-rank-vector-vista | 0.27 | 0.16 | **0.58** |

Three findings, in order of weight:

1. **The token-overlap ranking was the problem, not the vector.** The embedding alone ranks q01's gold at four of the top five and p02's at three of the top eight; fused with the length-normalized word-overlap ranking (equal weight in the reciprocal-rank fusion) both fall to one. A query instruction prefix changed nothing. Hence `fusion: vector`. The offline hybrid results above and earlier in this file carry this handicap.
2. **On the held-out set, real embeddings alone are the best retriever (0.45), and the ontology path on top of them hurts (0.27).** With one text ranking instead of two, the two graph rankings and the class boost outvote it, and on questions whose gold has no links that pushes tagged-but-wrong passages up. The ontology path helps when it knows (existing benchmark, 0.58 vs 0.22, links authored toward the gold) and hurts when it does not. That is the generalization result the held-out set was written to expose, and it says the fusion weights, not the graph, need to depend on how strong the text signal is.
3. **On the existing benchmark the links still carry the result** (0.58 vs 0.22 for the embedding alone), as the circularity caveat predicted.

Not yet run with the model: `vector-vista` and `ontology-soft-expand-rank-vista` on the held-out set (queued for this job after the existing-benchmark run). Not done: any fusion-weight tuning, which would need yet another held-out split to be honest.

### Recall curve with real embeddings (2026-11-17, 23:27 UTC, offline from the cached vectors)

Vector-only ranking (`vector-vista`), supporting-gold recall at k, and where the gold passages sit in the ranking:

| Benchmark | @8 | @16 | @32 | @64 | @128 | Median gold rank | Gold beyond 128 |
|---|---|---|---|---|---|---|---|
| held-out (16) | 0.45 | 0.62 | 0.71 | 0.76 | 0.85 | 11 | 13 % |
| existing (10) | 0.22 | 0.27 | 0.31 | 0.40 | 0.53 | 120 | 48 % |

For comparison at the request cap: offline hybrid 0.26 / 0.36 / 0.36 at 8 / 16 / 20 on the held-out set; `ontology-soft-expand-rank-vista` 0.37 / 0.46 / 0.49 (held-out) and 0.57 / 0.71 / 0.78 (existing).

Reading: on the held-out set the embedding finds the gold, just not in the top 8. Nearly two thirds of the gold is in the top 16 and three quarters in the top 32, with the median gold passage at rank 11; the misses that remain (p01 at 71 and 404, p11 at 26 and 129, the domain passage of x06 at 2,490) are questions phrased in the review's words that the primary never uses, or a second-layer passage a single query cannot also reach. A reranker over the top 32 is therefore the right lever for this set, and neighbor expansion would recover several adjacent gold passages at ranks 9 to 15. On the existing benchmark the embedding does not find the gold at any useful depth (median rank 120, half beyond 128): those gold passages were chosen through the ontology's links, not for textual similarity to the question (q15 provenance ranks 448 to 3,414), which is why the link path dominates there and why reranking would not rescue a text-only pipeline on it.

### Existing benchmark live on the realistic pool, Qwen/Qwen3-32B (2026-11-17, 23:15 to 23:33 UTC, 36 calls)

`--configs hybrid,ontology-expand-rank,ontology-soft-expand-rank --repetitions 1 --k 8` on the user's promoted pool (3,684 passages; earlier runs had 62). Results `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261117T231552Z.json`; 0 parse failures; one hybrid claim on q01 verbatim (header).

| Configuration | Status correct | Retrieval recall | Citation accuracy | Evidence coverage | vs the 62-pool rerun |
|---|---|---|---|---|---|
| hybrid | 9/12 | 0.06 | 0.13 | 0.04 | recall -0.24, coverage -0.18 |
| ontology-expand-rank | 10/12 | 0.48 | 0.58 | 0.33 | recall +0.09, coverage flat |
| ontology-soft-expand-rank | 10/12 | 0.47 | 0.57 | 0.33 | recall +0.04, coverage +0.06 |

The offline hybrid collapses on the realistic pool exactly as the offline measurement predicted (0.07), and abstains wrongly on both cross-layer cases; the link-driven configurations hold or improve, because the links point at the gold (the circularity caveat). Both ontology configurations still abstain wrongly on x02.

**A benchmark error surfaced by the larger pool.** The adversarial case `adv02-interval-seconds` ("What is the optimal adaptation interval in seconds?") was written as a false premise against the 62-passage pool and abstained there in every run. On the full pool all three configurations answered it, citing the primary Cagiltay et al. 2022 (`ev-dk-ref-cagm22-048`: "the 90 second interval proved to be the most appropriate"), with a gap statement that nothing defines an optimal interval in general. The passage says what the model says, so this is a correct, hedged answer scored as a wrong status: the premise is only false on a small corpus. The case must be rewritten or relabelled (expected answered, that passage supporting) before the next run; its three rows are the only wrong-status rows for the ontology configurations here besides x02.

### Retrieval strategies measured (2026-11-17 23:33 UTC to 2026-11-18 00:05 UTC)

Full write-up: `docs/reports/2026-11-18-retrieval-strategies.md`. Built: `route_sources` (paper-first routing from source metadata; authors added to the manifest from the OpenAlex records, copied into source records by the build, layer rebuilt), `neighbors` (three seeds, half weight), `strategies.py` (`decompose`, `iterate`, `rerank`; one chat call per question), `--retrieval-only`, request `k` cap 20 to 64. 511 tests pass.

Held-out supporting-gold recall at k=8 with real embeddings: embedding alone 0.45; routing 0.45 (routed to a gold paper 16/16); neighbors 0.48 (offline sweep); decomposition 0.32; iterative 0.45 (follow-up almost never issued, inferred from 0.8 s latency); rerank of 32 candidates 0.58; routing then rerank **0.67**. Existing benchmark: embedding 0.22, rerank 0.25, links 0.57 (gold chosen through links). Live generation with the embedding alone on the held-out set: recall 0.48, citation accuracy 0.47, coverage 0.42, 16/17 status correct; the ontology path on top of it 0.37 / 0.44 / 0.30. Reranked retrieval not yet run through generation.

### Generation on reranked retrieval, and an out-of-memory incident (2026-11-18, 00:07 to 00:25 UTC)

`--configs vector-vista-route3-rerank32,vector-vista-rerank32 --generator vista` on the held-out set (`...-vista-Qwen_Qwen3-32B-20261118T000728Z.json`). The first configuration completed 15 of 17 cases before the endpoint failed; the second got none. Cause: while this run held the GPU I started loading further embedding models for the model comparison (bge-m3 loaded and measured; e5-mistral-7b-instruct then pushed the card past its 95 GiB), the gateway's continuous-batching worker for the 32B died with CUDA out-of-memory, and every later chat call failed in 0.1 s (`endpoint_error`). Unloads were refused with 409 while inference was active, so the memory could not be freed in time. The decision to load models beside a running generation was mine and was wrong; the rule from now on is one GPU-heavy activity per job at a time. Recovery (unload and reload of the 32B) was started at 00:24 UTC.

Paired on the 15 completed cases, routing then rerank against the embedding alone (run of 23:33 UTC):

| Metric | vector-vista (embedding alone) | vector-vista-route3-rerank32 |
|---|---|---|
| Retrieval recall | 0.45 | **0.68** |
| Citation accuracy | 0.45 | **0.53** |
| Evidence coverage | 0.37 | **0.57** |

The citing followed the retrieval: coverage rose by as much as recall did, so the model used what the reranker surfaced. The two missing rows (x06, adv04) are endpoint failures, not model answers. One claim on p02 repeated passage text verbatim (header).

**Embedding models.** bge-m3 (1024 dims, pool embedded in 106 s): held-out recall at 8 / 16 / 32 / 64 = 0.41 / 0.55 / 0.67 / 0.77, median gold rank 13; slightly below the Qwen 0.6B (0.45 / 0.62 / 0.71 / 0.76). e5-mistral-7b-instruct and the fetched Qwen3-Embedding-8B (15 GB, downloaded into the job's private repository at 00:17 UTC) could not be measured on this job: both loads hit the out-of-memory state above. They need a job where the 32B is not loaded, or are loaded one at a time with the generator unloaded.

**Cross-encoder rerank: not measured.** `--retrieval-only --configs vector-vista,vector-vista-xrerank32,vector-vista-xrerank64,vector-vista-route3-xrerank64` (`...-retrieval-dss-layer-answers-heldout.draft-20261118T002136Z.json`): every rerank call fell back to the baseline order (17 of 17 per configuration; first call 10 s, later ones 0.07 s), so the three configurations reproduce the embedding-alone recall of 0.45 exactly. The reranker could not load into the out-of-memory state left by the incident above. The code path is built and tested against a mocked route; its first real measurement needs a fresh job. **The job ended at about 00:25 UTC** (connection refused), before the 32B could be reloaded, so the second generation configuration (`vector-vista-rerank32`) and the two failed rows of the first were not rerun.

What the next job should do, in this order and one GPU-heavy thing at a time: load an embedding model alone and run the recall curve (e5-mistral-7b-instruct and the fetched Qwen/Qwen3-Embedding-8B, which sits in the job's private repository); unload it; load the bge reranker and run the `xrerank` configurations against the cached 0.6B vectors; unload; load the 32B and run generation on the chosen retrieval path. Never load a second large model beside a running generation.

## 2026-11-18, 02:40 UTC: embedding-model curves on a fresh job (port 60543)

The new FlexServ job came up with `Qwen/Qwen3.5-0.8B` and `Qwen/Qwen3-Embedding-0.6B`; the private repository still held `intfloat/e5-mistral-7b-instruct`, `Qwen/Qwen3-Embedding-8B`, `BAAI/bge-reranker-v2-m3` and `Qwen/Qwen3-32B`. Following the rule recorded above, the 0.8B was unloaded first (GPU 2.6 GB used) and one embedding model was loaded at a time, each unloaded before the next.

Held-out set (16 scored cases, review excluded, vector-only ranking over the 3,688-passage pool), recall at k = 8 / 16 / 32 / 64 and the median rank of the gold passages:

| Embedding model | dims | pool embed time | recall@8 | @16 | @32 | @64 | median gold rank |
|---|---|---|---|---|---|---|---|
| Qwen/Qwen3-Embedding-0.6B (baseline) | 1024 | (cached) | 0.45 | 0.62 | 0.71 | 0.76 | 11 |
| BAAI/bge-m3 (00:18 UTC, previous job) | 1024 | 106 s | 0.41 | 0.55 | 0.67 | 0.77 | 13 |
| intfloat/e5-mistral-7b-instruct | 4096 | 246 s | 0.29 | 0.33 | 0.39 | 0.47 | 80 |
| Qwen/Qwen3-Embedding-8B | 4096 | 239 s | 0.46 | 0.59 | 0.74 | 0.82 | 10 |

Reading: the 8B Qwen embedder ties the 0.6B at k=8 and pulls ahead only in the wider candidate windows a reranker would consume (+0.03 at 32, +0.06 at 64). e5-mistral is far behind; its model card expects an instruction prefix on the query side, which the embed path does not add (see next paragraph), so this number is the model as served, not the model at its best. Neither result changes the earlier conclusion that the rank of the gold passage, not the embedder, is the lever.

**Query instruction prefix (both Qwen embedders, cached passage vectors, only the query embedding changed).** Prefixing the query with `Instruct: Given a research question, retrieve passages from scientific papers that answer it\nQuery: ` lowered recall at every k for both models: 0.6B 0.45 to 0.39 at k=8 (median rank 11 to 13); 8B 0.46 to 0.41 (10 to 13.5). Raw queries stay. Scratch scripts `embed_curves.py` and `query_instruct.py` (session scratchpad; no text leaves the machine except to the user's own job); passage vectors cached under `data/vectors/` (ids and numbers only).

## 2026-11-18, 02:50 UTC: cross-encoder rerank measured (same job)

`BAAI/bge-reranker-v2-m3` loaded on demand through `/v1/rerank` beside the resident embedders (GPU 21 GB used with the 8B embedder, reranker included). `--retrieval-only --configs vector-vista,vector-vista-xrerank32,vector-vista-xrerank64,vector-vista-route3-xrerank64` on the held-out set, 17 rerank calls per configuration, 0 fallbacks, 0 parse failures (the reranker returns scores, nothing to parse). Results files: `...-retrieval-dss-layer-answers-heldout.draft-20261118T024746Z.json` (candidates from Qwen3-Embedding-8B, `DSS_INFER_EMBEDDING_MODEL` overridden for the run) and `...-20261118T024912Z.json` (candidates from the 0.6B).

Recall at k = 8 (16 scored cases) and mean rerank latency per question:

| Configuration | 0.6B candidates | 8B candidates | listwise 32B rerank (00:00 UTC, 0.6B) |
|---|---|---|---|
| vector-vista (embedding alone) | 0.45 | 0.46 | 0.45 |
| xrerank, 32 candidates | 0.575 (0.11 s) | 0.572 (1.1 s, includes the model load) | rerank32 0.575 (tens of seconds) |
| xrerank, 64 candidates | 0.556 (0.15 s) | 0.588 (0.16 s) | not run |
| route3 + xrerank, 64 candidates | 0.622 (0.19 s) | 0.65 (0.15 s) | route3+rerank32 0.666 |

Reading: the cross-encoder recovers almost all of what the listwise 32B rerank recovered (0.575 vs 0.575 without routing; 0.62 to 0.65 vs 0.67 with routing) in a fifth of a second instead of a generator call, and it needs no generator at all, so it can run while the 32B is unloaded or busy. The wider 64-candidate window only pays off when the candidates come from the 8B embedder (whose recall@64 is 0.82 vs 0.76); over the 0.6B it is slightly worse than 32. The 8B embedder (about 17 GB resident) does not fit beside the loaded 32B (91 GB with its cache), so the generation run that follows uses the 0.6B candidates with routing and the 64-candidate cross-encoder (0.62).

## 2026-11-18, 03:35 UTC: generation on the reranked retrieval paths (same job, all 17 rows)

`Qwen/Qwen3-32B` was loaded last (the 8B embedder unloaded first; first request 502 at the 300 s gateway timeout, listed after 430 s; GPU 91.3 GB used with the reranker and the 0.6B embedder resident; nothing else was loaded afterwards). `answer-eval --benchmark dss-layer-answers-heldout.draft --generator vista --keep-raw --configs vector-vista-route3-xrerank64,vector-vista-rerank32,vector-vista-route3-rerank32`: 51 generator calls plus 34 listwise rerank calls, **17 of 17 rows per configuration, 0 endpoint failures, 0 parse failures**. Results `experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261118T025743Z.json`; raw replies under `work/answer-eval/` (local). One claim on p02 (cross-encoder configuration) repeats passage text verbatim (header flag; the committed file holds no text).

Held-out set, k = 8, one repetition, all 17 rows (the earlier baselines from the 23:33 UTC file are on the same rows):

| Configuration | retrieval recall | citation accuracy | evidence coverage | adv04 (false premise) | mean latency |
|---|---|---|---|---|---|
| vector-vista (23:33 UTC baseline) | 0.48 | 0.47 | 0.42 | answered (wrong) | |
| ontology-soft-expand-rank-vista (baseline) | 0.37 | 0.44 | 0.30 | answered (wrong) | |
| vector-vista-route3-xrerank64 (cross-encoder, no extra generator call) | 0.59 | 0.47 | 0.50 | abstained | 30.8 s |
| vector-vista-rerank32 (listwise 32B) | 0.60 | 0.44 | 0.42 | abstained | 34.8 s |
| vector-vista-route3-rerank32 (listwise 32B) | 0.61 | 0.49 | 0.51 | abstained | 34.5 s |
| vector-vista-route3-rerank32 (00:07 UTC run, 15 of 17 rows) | 0.68 | 0.53 | 0.57 | failed (endpoint) | |

Reading. All three reranked paths lift retrieval recall by 0.11 to 0.13 over the embedding baseline and evidence coverage by up to 0.09, and all three abstain on the false-premise case the baselines answered, so the status-correct rate is 1.0 for every configuration (0.94 and 0.88 before). The cross-encoder path matches the listwise paths on every answer metric without spending a generator call per question. The routed listwise rerank scored lower than its 00:07 UTC run (0.61 vs 0.68 recall); the listwise rerank is a model reply and varies between runs even at temperature 0, and the earlier figure excluded two rows, so the two runs bracket it rather than contradict each other. Citation accuracy did not rise with recall in this run (0.47 to 0.49 against 0.47), unlike the 00:07 run; with one repetition on 17 questions that difference is inside the run-to-run spread. Per capability (same file, `by_capability`): the cross-encoder path is strongest on applicability, provenance and cross-layer coverage; the listwise paths on factual coverage; contradiction coverage stays at or below 0.5 for all, and limiting coverage is 0 to 0.17 everywhere, so the contradiction and limiting-evidence questions remain the weak spot regardless of reranker.

Not run: repetitions (one each), and the 8B-embedder candidates through generation (the 8B does not fit beside the 32B). The job remains up with the 32B loaded.

## 2026-11-18, 04:10 UTC: correction, the shared-layer links were never promoted

The 23:33 UTC record above says the user's rebuilt layer had "198 reviewed links". That was wrong: `data/knowledge/dss/links.json` holds 198 links with status `candidate`, and `EntityGraph.linked_evidence` uses reviewed links only. Every ontology-mode run on the user's pool (the held-out runs from 23:00 UTC on and the existing-benchmark run on the realistic pool) therefore had no passage-to-entity link signal in the dss layer. What those configurations did use: the class tags on 62 passages (through the offline class inference, as a hard filter in `ontology-expand-rank` and a boost in `ontology-soft-expand-rank`) and entity label/alias matches in the question (9 of 16 held-out questions hit a seed). The typed edges of the 0.2.0 chain (`cites`, `reports`, `findingSupports`, `contradicts`, `justifies`, `appliesUnder`, `derivesRequirement`, `guides`; 75 edges) are walked by `GET /guidance` only; retrieval expansion walks the six domain relations and reaches nothing in the dss layer. The ontology-path numbers on the held-out set are therefore a measurement of tag filtering plus alias matching, not of the graph. Promoting the links (`link-review --layer dss --all --reviewer <handle>`) and rerunning the offline retrieval diff is the next step before any claim about the ontology path.

## 2026-11-18, 04:40 UTC: links promoted, expansion walks the evidence chain, offline remeasure

User: "go ahead and do it". `link-review --layer dss --all --status reviewed --reviewer wmobley` promoted all 198 shared-layer links (`data/knowledge/dss/links.json`, dated 2026-11-18). `EntityGraph.expand` now walks the eight evidence-chain relations (`CHAIN_EXPANSION_RELATIONS`) in both directions beside the six domain relations forward; `walk` accepts `direction="both"`; an entity reached both ways keeps its shorter path. Test updated (`test_walk_inbound_assembles_the_evidence_chain_and_expand_walks_it_both_ways`), `docs/ontology.md` updated; 513 passed, 6 skipped.

Offline supporting-gold recall at k = 8 (no model calls; 3,688-passage pool), before (links candidate, chain not walked, table of 23:00 UTC) and after:

| Configuration | held-out before | held-out after | existing before | existing after |
|---|---|---|---|---|
| lexical | 0.11 | 0.11 | 0.00 | 0.00 |
| hybrid | 0.26 | 0.26 | 0.07 | 0.07 |
| ontology-expand-rank | 0.15 | 0.15 | 0.43 | **0.57** |
| ontology-soft-expand-rank | 0.34 | 0.34 | 0.28 | **0.56** |

Why the held-out set did not move, measured: the graph reaches passages on the held-out questions (9 of 16 seed an entity; 30 link-reached passages appear in the top 8 across the 16 cases), but the authored links cover 58 passages and the held-out gold lists 52 passages of which **2 are linked and 3 are tagged**. On the existing benchmark all 41 gold passages are linked and tagged. The ontology path therefore helps exactly where the layer has been authored and cannot help where it has not; this is a coverage problem of the authored links, not a ranking problem, and it is why the earlier "ontology hurts on held-out" reading was wrong in its diagnosis: the graph was not failing, it was absent. The ontology-path numbers from the held-out live runs (23:33 UTC, hybrid-vista and soft-vista) stand as measurements of the tag boost alone.

What this implies for the design: passage-level links scale with authoring effort (58 of 3,688 after two days). The graph does hold 12 Publication entities, each a whole source, and `cites`/`reports` edges to them; bridging a reached Publication to its source (all its passages, as `route_sources` already does from metadata) would let the graph reach entire papers rather than hand-linked passages. Not built; proposed to the user.

## 2026-11-18, 14:30 UTC: publications for every source, the source bridge, paper-level gold, question drafting (job on port 60095)

User: "lets do what we can until i can download the other files". Design spec for the larger plan: `docs/design/2026-11-18-graph-population-and-review-benchmarks.md` (In Review).

- `scripts/publications_from_manifest.py --write`: 33 Publication entities added (every manifest source now has one, origin `manifest_2026-11-18`), `attributes.source` set on 9 existing ones, 32 `cites` edges from the review. Three authored publications (oyc15, slc20, blic21) are papers the corpus does not hold and keep no source.
- `Retriever._bridge_publications`: every reviewed passage of a reached Publication's source becomes eligible (`via` kind `publication-source`), ranked one step below direct links; `Publication.attributes.source` validated. Tests added (`tests/test_layers.py`).
- Offline recall at k=8 after the bridge: held-out unchanged (0.15 hard filter, 0.34 soft); existing 0.56 / 0.56. Diagnosis on three held-out cases: the bridge fires (p06: all eight results come from the Lallé and Conati 2019 paper through the bridge, gold ranks 4/12/23/37 inside it), so eligibility is solved and the remaining problem is ranking inside a 60- to 80-passage paper with the offline text scores. The combination to measure is bridge plus real embeddings plus the cross-encoder; configuration `ontology-soft-expand-rank-vector-vista-xrerank64` added, not yet run (the reranker is not loaded beside the 32B on this job; it runs after the generator is unloaded). On p01 the question names Toker and Conati 2014 while the gold sits in Lallé et al. 2021: the graph follows the named paper, as it should; that gold list needs the user's review.
- Paper-level gold: `AnswerCase.expected_sources`, gate in `check_gold`, `source_recall` and `source_citation_accuracy` in rows and summaries (`tests/test_answer_eval.py`). 516 tests pass.
- `scripts/draft_questions_from_review.py`: one 32B call per citing paragraph of the review (67 eligible of 199 passages; about 8 s per call on the 32B loaded at 14:05 UTC, 91 GB with the 0.6B embedder). Output `experiments/benchmarks/dss-layer-answers-yanez-paragraphs.draft.json`: question, two-sentence reference answer (in `rubric`), capability, `expected_sources` = cited papers held, review excluded; provenance block with the passage id and the cited keys not held; no passage text. Awaiting the user's review before use.

## 2026-11-18, 15:45 UTC: corpus tripled, questions drafted from 57 review paragraphs

- **Cited works pulled.** OpenAlex gave open-access copies of 15 of the Walling review's 223 cited works and none of the Yanez review's 124 missing ones. The user's Zotero (collection "Review Rag Experiment", 263 items imported through the local connector port with each item's reference key in a note) then fetched PDFs through institutional access: 78 of the Yanez review's missing works and 48 of Walling's so far (`data/pdfs/refs/`, `data/pdfs/DSS/refs/`). `scripts/add_manifest_sources.py --write` added the 78 to `knowledge/dss/manifest.json` (metadata and sha256 only; 120 sources).
- **Layer rebuilt** with `--promote-sources all --reviewer wmobley` and the promoted links passed back in as `--links` (so the 198 reviewed links survive): 118 sources, **10,048 reviewed passages** (from 3,688), 198 reviewed links. Skipped: `ref-ell18` (a book, 697 passages over the 400 limit). The 0.6B vectors for the new passages were embedded into the cache. Gold gates for both passage-level benchmarks still pass (existing passage ids are unchanged).
- **Offline recall at k=8 on the 10,048 pool** (held-out / existing): lexical 0.08 / 0.00, hybrid 0.19 / 0.01, ontology-expand-rank 0.10 / 0.57, ontology-soft-expand-rank 0.27 / 0.58. The text baselines fell with the pool size as expected (held-out hybrid 0.26 to 0.19); the ontology path on the existing benchmark is pool-independent because its gold is the linked passages.
- **Drafted question set.** `scripts/draft_questions_from_review.py` on the 32B: 58 eligible paragraphs (300+ characters, at least one cited work held), **57 cases**, 1 failure (one request hung and exhausted the retry budget; the model itself answered a probe in 3.8 s throughout), 9.2 s mean per paragraph. Capabilities as labelled by the model: factual 36, citation_tracing 11, applicability 8, requirement_translation 2. Gold papers per case: one for 39 cases, two for 11, three or more for 7. Draft: `experiments/benchmarks/dss-layer-answers-yanez-paragraphs.draft.json`; review sheet `…draft-review.md` (one row per question with reference answer and gold papers). **Not reviewed**; the user is building a review UI in another session.
- **Offline paper-level recall at k=8** on the 57 drafted cases (10,048 pool, review excluded): lexical 0.25, hybrid 0.31, ontology-expand-rank 0.27, ontology-soft-expand-rank 0.32 (`experiments/results/groundwater-subsidence-retrieval-dss-layer-answers-yanez-paragraphs.draft-20261118T154008Z.json`). Embedding-backed configurations are running.

## 2026-11-18, 16:40 UTC: job 60095 ended; embedding runs on the enlarged pool; Walling test corpus built

- **Job end.** The job on port 60095 stopped answering at about 16:00 UTC (connection refused; two-hour wall clock). The listwise-rerank configuration on the drafted set ran last and lost the endpoint: 55 of 57 rerank calls fell back in 0.5 s, so its row (`source_recall` 0.26) is invalid and is not reported; one drafting request had hung for ten minutes earlier while a probe answered in 3.8 s.
- **Held-out set on the 10,048-passage pool** (`...retrieval-dss-layer-answers-heldout.draft-2026111815...`): vector-vista 0.40 (0.45 on 3,688), ontology-soft-expand-rank-vector-vista 0.28, vector-vista-route3-rerank32 0.43 (0.67 on 3,688; 17 rerank calls, 12 s each, completed before the job ended). Tripling the corpus with 78 papers from the same literature costs the embedding path 0.05 and the routed listwise rerank 0.24: routing to three of 118 sources is much harder than three of 42, and 32 candidates from 10,048 passages hold fewer gold passages. Candidate windows and routing breadth must scale with the corpus; to be revisited with the cross-encoder, which can afford 64 or 128 candidates.
- **Drafted set (57 cases, paper-level gold) on the same pool**: lexical 0.25, hybrid 0.31, ontology-expand-rank 0.27, ontology-soft-expand-rank 0.32 (offline); vector-vista 0.39, ontology-soft-expand-rank-vector-vista 0.32 (`...-yanez-paragraphs.draft-20261118T155420Z.json`, source recall at k=8).
- **Walling test corpus.** Layer `edss` (`knowledge/edss/manifest.json`, layer built into `data/knowledge/edss`, no hand-authored entities, tags or links): the review plus 48 cited works pulled so far (15 open access, 33 through the user's Zotero), 5,513 reviewed passages; `ref-ceccaroni2001` skipped (PDF too long). `scripts/add_manifest_sources.py --refs-dir` keeps its PDFs under `data/pdfs/DSS/refs/`. The drafting script gained `--citations author-year --references <parsed list>` (tests in `tests/test_draft_questions.py`). 529 tests pass. Question drafting for Walling waits for the remaining downloads and a new job.

## 2026-11-18, 17:30 UTC: the build's junk filter was dropping citation-rich prose; conservative cleaning for the test corpus

Tracing why the built Walling review carried only 33 passages with citations when a direct extraction showed 68: after header stripping the body splits into 92 passages of which 71 cite, and `is_junk` then drops 37 of those 71 as **citation-dense** (four or more years in under 1,500 characters), a rule written for reference-list entries that fires on every author-year prose paragraph with four citations. The running-header stripper also removes short recurring lines such as a wrapped "2010)." because digits are ignored when counting recurrence. Neither affects the bracket-style Yanez review (no years in its citations), which is why it went unnoticed.

Fix: `scripts/build_knowledge_layer.py --cleaning conservative` (default `legacy` keeps every earlier build byte-identical): a recurring line is a running line only with at least 12 letters, and a passage is citation-dense only when its years look like reference entries ("Smith, J., 2011. Title", two or more). Test added. The `edss` layer is built with `--extractor pypdf --cleaning conservative` (recorded in its manifest's `build` block): the review now yields **194 passages, 68 citing, 38 eligible for question drafting** (at least one of the 48 held papers cited, 300+ characters), 18 of them citing two or more held papers, and 45 of the 48 held papers are reached; 5,476 reviewed passages in the layer.

Implication for the `dss` layer: it was built with the legacy rules, so its author-year primaries have lost some citation-rich body paragraphs. Rebuilding it conservatively would renumber passages in every affected source and invalidate the 52 held-out gold ids and the 198 reviewed links, so the layer stays on legacy cleaning until a remap by passage text is written. Recorded as an open question in the design spec.

## 2026-11-18, 18:30 UTC: review page reworked (user request)

The per-item review page (`/review`, module `review.py`, first built in another session) was changed on the user's request: it no longer needs the admin token (the routes moved from the admin router to a loopback-only router, `/review/...`, guarded by the same trusted-localhost and same-origin checks; paid and corpus-changing admin operations keep the token); the draft files appear as tabs with question, accepted, rejected and remaining counts and the first unfinished file opens by default; each question is a two-column card, question and reference answer with the decision buttons on the left and the passages on the right. For paper-level questions the right column shows the review paragraph the question was drafted from (labelled with the review's title) and, for each gold paper, its three passages that best match the question text (offline lexical plus hashed-vector score, no model call), each labelled with the paper's title and passage id. Reviewer handle is kept in the browser's local storage. Tests updated (`tests/test_review.py`: loopback works without a token, a non-local host gets 403, matched passages carry titles); 531 tests pass. The server on port 8091 was restarted with the new code.

## 2026-11-18, 19:00 UTC: job 60643; cross-encoder measured on the 10k pool; Walling questions drafted

Job on port 60643 came up with `Qwen/Qwen3.5-0.8B` and the 0.6B embedder. Order followed: embedder work first, reranker second, the 32B last. The 0.8B default model held 51 GB of preallocated cache and was unloaded before the 32B load (GPU 3.9 GB used with the 0.6B embedder and the reranker; 91.2 GB with the 32B loaded beside them, 541 s to list).

- **edss embedded.** 5,476 reviewed passages of the Walling test layer into the 0.6B cache in 41 s (172 calls; cache now 15,528 rows, IDs and numbers only).
- **CLI bug found and fixed.** `answer-eval --retrieval-only` ignored `--dry-run` (the retrieval branch exited before the dry-run check), so a "dry run" of the cross-encoder configurations was a real run of 51 rerank calls. The plan and dry-run check now precede the retrieval-only branch; regression test in `tests/test_answer_eval.py`.
- **Held-out set (16 scored cases, passage gold) on the 10,048 pool**, `BAAI/bge-reranker-v2-m3` through `/v1/rerank` on the 0.6B candidates, 0 fallbacks, about 0.1 s per call (`...retrieval-dss-layer-answers-heldout.draft-20261118T183108Z.json`, `...183405Z.json`):

  | configuration | recall@8 | top-3 | earlier on this pool |
  |---|---|---|---|
  | vector-vista (embedding alone) | 0.40 | 0.26 | |
  | vector-vista-xrerank64 | **0.49** | 0.28 | listwise 32B route3-rerank32: 0.43 |
  | vector-vista-route3-xrerank64 | 0.44 | 0.27 | |
  | vector-vista-route6-xrerank64 (new) | 0.47 | 0.34 | |
  | ontology-soft-expand-rank-vector-vista-xrerank64 | 0.48 | 0.30 | same path without reranker: 0.28 |

  The cross-encoder over 64 candidates recovers more than the listwise 32B did on this pool and beats the 3,688-pool embedding baseline (0.45). Routing still costs recall on 118 sources (three sources 0.44, six 0.47, none 0.49): the routing step picks wrong papers more often than it removes noise. The ontology path gains 0.20 from the reranker: its candidate pool (graph-reached passages plus embedding) is rich but badly ordered, and the reranker fixes the order.
- **Drafted Yanez set (57 cases, paper-level gold), same pool, review excluded** (`...retrieval-dss-layer-answers-yanez-paragraphs.draft-20261118T183503Z.json`): vector-vista 0.39, vector-vista-xrerank64 0.44, route3 0.24, route6 0.29, ontology-soft-expand-rank-vector-vista-xrerank64 **0.45** (offline hybrid 0.31 and soft-expand 0.32 from the previous run). Same ordering as the held-out set; routing hurts more on paper-level gold because a wrong route excludes the gold paper entirely. A first run of this set died when the 0.8B unload made the embeddings route answer 503 for a moment (an embedding error aborts a retrieval-only run instead of being recorded; rerun completed).
- **Walling questions drafted** on the 32B: `scripts/draft_questions_from_review.py --review dk-walling2020 --manifest knowledge/edss/manifest.json --citations author-year --references data/pdfs/DSS/references.json`, 38 eligible paragraphs, 38 drafted, 0 failures, 9.6 s mean per paragraph; capabilities as labelled: factual 29, requirement_translation 5, citation_tracing 3, applicability 1; gold papers per case: one for 20, two for 8, three or more for 10; 45 distinct gold papers. One case (`w-084`) cited only `dk-ref-ceccaroni2001`, which is in the manifest but was skipped at build (PDF over the passage limit), so the gold gate refused the file; the script now counts as held only papers present in the built layer, the case was dropped and recorded under `failures` (**37 cases**). Case ids take their prefix from the review key (`w-`), the review page defaults each draft file to the layer its cases search (`edss` here), and the new file is listed at `/review` with the review's title on the drafted-from passages. Draft: `experiments/benchmarks/edss-layer-answers-walling-paragraphs.draft.json`, **not reviewed**.
- **Walling draft, offline retrieval, paper-level recall at k=8 on the edss pool (5,476 passages, review excluded)** (`...retrieval-edss-layer-answers-walling-paragraphs.draft-20261118T185532Z.json`): lexical 0.27, hybrid 0.42, ontology-expand-rank 0.42, ontology-soft-expand-rank 0.39. No hand-authored entities or links exist for this layer, so the ontology configurations run on class tags and the automatic Publication bridge only. Model-backed configurations follow once the generation run below releases the GPU.
- **Generation on the held-out set, 10,048 pool, 32B, k=8, one repetition** (`experiments/results/groundwater-subsidence-vista-Qwen_Qwen3-32B-20261118T185407Z.json`, 34 calls, raw replies under `work/answer-eval/`; one claim on p01 repeats passage text verbatim, kept local). Both reranked paths abstain correctly on the false-premise case adv04; the ontology path had one unparseable reply (p14).

  | Configuration | retrieval recall | citation accuracy | evidence coverage | status correct | mean latency |
  |---|---|---|---|---|---|
  | vector-vista-xrerank64 | 0.52 | 0.32 | 0.38 | 17/17 | 33.0 s |
  | ontology-soft-expand-rank-vector-vista-xrerank64 | 0.53 | 0.35 | 0.41 | 16/17 | 33.5 s |
  | (3,688 pool, 02:57 UTC) vector-vista-route3-xrerank64 | 0.59 | 0.47 | 0.50 | 17/17 | 30.8 s |

  Reading: on the pool tripled with papers from the same literature, the same reranked path keeps most of its retrieval recall (0.59 to 0.52) but loses more on what the model cites (citation accuracy 0.47 to 0.32, coverage 0.50 to 0.38): the eight passages in the prompt now include more near-duplicates from non-gold papers of the same literature, and the 32B cites those. The ontology candidates are slightly better on every answer metric than the embedding candidates. One repetition on 17 questions; the 02:57 run showed the generator's spread is within 0.03 at temperature 0, so the drop is the pool, not noise.
- **Walling draft, model-backed retrieval, same pool** (`...retrieval-edss-layer-answers-walling-paragraphs.draft-20261118T191355Z.json`, 37 cases, paper recall at k=8): vector-vista **0.54**, vector-vista-xrerank64 0.52, ontology-soft-expand-rank-vector-vista-xrerank64 0.52 (offline hybrid 0.42). On this smaller, single-literature pool the cross-encoder does not add to the embedding, unlike on the 10k pool; the gold here is unreviewed and the questions are mostly broad "factual" ones whose cited papers are a fraction of the paragraph's citations (see the drafting problem below), so these are first numbers, not a ranking.
- **Generation on the 57 drafted Yanez questions, 32B, ontology candidates plus cross-encoder, k=8** (`groundwater-subsidence-vista-Qwen_Qwen3-32B-20261118T191446Z.json`, 57 calls, 32.8 s mean, 0 parse failures): 55 answered, 2 abstained on answerable questions (status correct 0.965); paper recall 0.45; **source citation accuracy 0.21** (the share of cited passages that come from a gold paper). The model answers almost everything and cites mostly non-gold papers from the same literature; with paper-level gold that is the honest reading of "cites the wrong paper", and it is the number the reviewed set and the Tejas judge will have to move. The passage-level `citation_accuracy` reads 0.0 for these cases because they have no passage gold; it should read none (fixed below). One claim on y-005 repeats passage text verbatim (kept local).
- **Review outcome and reviewed-set numbers.** The user accepted 56 of the 57 Yanez paragraph questions in the review page (no edits; exported to `experiments/benchmarks/dss-layer-answers-yanez-paragraphs.json`). Offline paper recall at k=8 on the 56 (`...retrieval-dss-layer-answers-yanez-paragraphs-20261118T194144Z.json`): lexical 0.26, hybrid 0.32, ontology-expand-rank 0.27, ontology-soft-expand-rank 0.33, within 0.01 of the draft numbers as expected from a one-case change. Model-backed configurations on the reviewed set are running.
- **Drafting problem found by the review.** Checking cases against their paragraphs: every citation key resolves to the right paper, but the gold is only the *held* subset of a paragraph's citations (a Walling paragraph citing fifteen application papers has three as gold), some questions are the review's questions rather than the cited paper's ("is there a comprehensive literature review that…"), and adjacent paragraphs citing the same works yield duplicate questions. The paper-level recall numbers above are measured against that gold. Two responses: (1) `scripts/verify_gold_papers.py` asks the 32B, per gold paper, whether the paper's six best passages (cached embedding similarity merged with the review page's offline match) answer the question, and records supported / partial / not_supported with the supporting passage ids in the draft's provenance; the review page shows the verdict beside each gold paper, lists the supporting passages first, counts flagged cases (no gold paper supported) and can filter to them. Trial on two pairs: one partial with four supporting passages, one not supported, 6 to 12 s per call. The verifier is the drafting model's family, so it screens; it does not decide. (2) A second drafting pass that writes the question from the held papers (titles and citing sentence) rather than the whole paragraph is proposed, not run.
- **Review-page matching fix (user report: "best match" passages much shorter than the paragraph).** The offline match divided word overlap by passage length, so fragments won. It now scores coverage of the question's terms weighted by rarity within the paper, plus the trigram cosine, and scales passages under 400 characters down; on the Yanez set the median matched passage went to about 1,000 characters with none under 200. Stopword-only questions fall back to all terms.
- **Gold-paper check run** (`scripts/verify_gold_papers.py`, 32B, 6 passages per paper, 51 calls, 0 failures, about 8 s each). Yanez draft: only one case was still undecided (its paper not supported). Walling draft, 50 (case, paper) pairs of the then-undecided cases: **supported 20, partial 16, not supported 14**; 7 of 37 cases have no supported gold paper and are flagged on the review page (examples: a question asking for a specific percentage the cited review does not state; a question about elicitation-setting biases the cited paper does not discuss). Mean 1.3 supporting passages per supported or partial pair; these ids are passage-level evidence the paper-level cases did not have. The user had already decided 34 of the 37 Walling cases (30 accepted, 4 rejected) before the check ran, so the badges mostly annotate accepted cases; the flagged ones are worth a second look. Verdicts come from the drafting model's family and are recorded as a screening aid.
- **Reviewed Yanez set (56 accepted cases), model-backed, paper recall at k=8** (`...retrieval-dss-layer-answers-yanez-paragraphs-20261118T195349Z.json`, 0 fallbacks): vector-vista 0.40, vector-vista-xrerank64 0.45, ontology-soft-expand-rank-vector-vista-xrerank64 **0.46**. The reviewed numbers match the draft numbers within 0.01; the development set is now human-accepted gold, and the ordering embedding < embedding+cross-encoder ≤ ontology candidates+cross-encoder holds on it.
- **Generation on the test corpus: 33 accepted Walling questions, 32B, ontology candidates plus cross-encoder, k=8** (`groundwater-subsidence-vista-Qwen_Qwen3-32B-20261118T195543Z.json`, 33 calls, 34.5 s mean, 0 parse failures; raw replies local; one claim on w-004 repeats passage text verbatim): 31 answered, 2 abstained on answerable questions (status correct 0.94); paper recall 0.49; **source citation accuracy 0.30** (Yanez development set: 0.21); 18 of 33 answers cite at least one gold paper. The test corpus is smaller (49 papers) and its questions broader, so this is not a like-for-like comparison with Yanez; it is the first end-to-end number on held-out gold the model never drafted questions for, and the same picture holds: retrieval reaches about half the gold papers, and the model cites neighbouring papers more often than the gold ones. Answer correctness against the reference answers is not yet scored (Tejas judge pending).

## 2026-11-18, 20:30 UTC: job 60643 ended; answers judged against the reviewed reference answers

The job stopped answering at about 20:21 UTC (two-hour wall clock); every GPU step planned for it had completed. `scripts/judge_answers.py` (new; `tests/test_judge_answers.py`) then scored the three generation runs on Tejas (`gpt-oss-120b`, strict JSON schema, one call per answered question, about 1.5 s apart): the judge sees the question, the reviewer-accepted reference answer and the model's claims joined into one answer, and returns agrees / partially_agrees / disagrees. Claims repeating eight or more consecutive words of a corpus passage are withheld from the judge (passages never leave the user's job), which cost the judged answers some content: **22 of the Walling run's claims and 48 of the Yanez run's were withheld** (the 32B copies passage sentences into claims often), so some answers were judged incomplete. Agreement rate = agrees + half of partially_agrees over judged answers.

| run | judged | agrees | partial | disagrees | agreement | notes |
|---|---|---|---|---|---|---|
| Walling test, 33 accepted questions (`judge-...195543Z-20261118T202121Z.json`) | 31 | 9 | 19 | 3 | **0.60** | 2 abstentions not judged; applicability 0/1, requirement_translation 2 agree 3 partial |
| Yanez development, 57 drafted (`judge-...191446Z-20261118T202406Z.json`) | 52 | 20 | 21 | 11 | **0.59** | 2 abstained, 1 empty after withholding, 2 judge failures; factual 10/12/9, citation_tracing 4/6/1, applicability 4/3/1 |
| Held-out 17, vector-vista-xrerank64 (`judge-...185407Z-20261118T202626Z.json`) | 15 | 6 | 7 | 2 | **0.63** | judged against the plain-language rewrite's reference answers (the original draft file was replaced by the other session; one case has no reference there); 39 claims withheld across both paths |
| Held-out 17, ontology-soft-expand-rank-vector-vista-xrerank64 (same file) | 14 | 6 | 7 | 1 | **0.68** | one answer empty after withholding; same per-capability pattern as the embedding path, one fewer disagreement (citation_tracing) |

Reading: on both corpora about one answer in three agrees with the human-accepted reference and about one in ten contradicts it; the large partial share is the model answering more broadly than the reference (the questions are broad too, see the drafting note above) and the withheld verbatim claims. Judge verdicts come from a different model family than the generator. These are single-pass numbers on 31 and 52 answers; a second repetition of generation and a human spot-check of a dozen judge verdicts are the next checks before reading differences below 0.1.

## 2026-11-18, 21:40 UTC: card-first retrieval built offline (design spec section D.1 and D.2), awaiting the next job

Built and unit-tested, no live run yet (the job had ended): `src/scientific_dss_kag/cards.py` (cards file per layer under the user-local layer directory, card text, embeddable card docs), `scripts/draft_paper_cards.py` (one 32B call per paper over its opening, closing and section-headed passages, at most 24,000 characters; summary, 3 to 6 findings tied to passage ids, method/setting, 10 keywords; resumable; candidates until reviewed), the `cards` strategy in `strategies.py` (embedding order over the layer's cards, one cross-encoder call over at most 128 of them, keep the top P papers, rerank their passages, optional per-source cap), `RetrievalRequest.only_sources` and `k` up to 128, configurations `cards10-xrerank64`, `cards15-xrerank64`, their `-cap2` variants, `vector-vista-xrerank64-cap2`, `hybrid-vista-xrerank128[-cap2]`, and `card_recall` in retrieval rows and summaries. Tests: `tests/test_cards.py`, additions to `tests/test_strategies.py`; 544 pass. Next job, in this order: recall-at-k diagnostic (embedder only), `draft_paper_cards.py --layer dss` and `--layer edss` (about 170 calls, roughly an hour), then `answer-eval --retrieval-only` with the card configurations on the reviewed Yanez set and the accepted Walling set, reading `card_recall` first.

## 2026-11-18, 23:20 UTC: job 60724; where the gold papers sit in the embedding ranking

New FlexServ job (Tapis `515a3208-…-007`, queued 20:17, running 23:18 UTC; endpoint and token pulled by `vista-discover --write-env`). The backend answered its admin routes within a minute of RUNNING; the first embeddings call returned 502 for about a minute while the 0.6B loaded on demand, and the default `Qwen/Qwen3.5-0.8B` loaded itself alongside it (53 GB used), so it was unloaded again before the 32B.

**Paper recall at k for the embedding ranking alone** (query embedding per case against the cached passage vectors of the layer pool, excluded sources removed; scratch script, no results file): the share of gold papers whose first passage appears within the top k.

| benchmark | cases | gold papers | k=8 | 16 | 32 | 64 | 128 | 256 | first gold passage rank: quartiles | beyond 256 |
|---|---|---|---|---|---|---|---|---|---|---|
| Yanez reviewed (pool 9,853) | 56 | 85 | 0.40 | 0.46 | 0.53 | 0.63 | 0.73 | 0.82 | 7 / 55 / 203 | 16 of 85 |
| Walling accepted (pool 5,286) | 33 | 63 | 0.51 | 0.61 | 0.70 | 0.74 | 0.81 | 0.91 | 4 / 13 / 109 | 9 of 63 |

Reading: the embedder does find most gold papers, just not in the first eight passages. Half the Yanez gold papers have their best passage past rank 55; widening the candidate pool to 128 or 256 passages brings 73 to 82 percent of them within reach, which is what the card-first and `hybrid-vista-xrerank128` configurations exploit. About a fifth of the Yanez gold papers (16 of 85) have no passage in the top 256, so those are a ceiling for any strategy that starts from the question embedding; the hypothetical-passage rewrite (spec D.3) is aimed at them. Walling is easier on every measure, consistent with its smaller, single-literature pool.

## 2026-11-19, 00:00 to 01:15 UTC: paper cards drafted and tested live; what compaction can and cannot do

**Cards written** (`scripts/draft_paper_cards.py`, 32B, 25 to 40 s per paper, 0 failures): 48 Walling-layer cards (23:30 to 00:02) and 117 Yanez-layer cards (00:02 to 01:11), under the user-local layer directories, never committed. Two defects found and fixed: the script read source titles with `getattr` on dict records, so every card carried its source id as title (the prompt lost the title; `cards.json` titles patched from the source records afterwards, lookup fixed); and the answer-eval strategy client's attempt budget counted one call per case while a cards configuration spends two, so on the first Walling run every rerank after the third configuration failed instantly and silently fell back to embedding order (the reranker itself answered a direct probe in 0.3 s). The budget now counts two calls per cards configuration and strategy records carry the exception class under `error`, so a failed rerank is visible in `strategy_detail`.

**Walling, 33 accepted questions, paper recall at k=8** (`...retrieval-edss-layer-answers-walling-paragraphs-20261119T000054Z.json` for the first three rows, `...20261119T011149Z.json` for the rerun of the three that had lost their rerank calls; 0 failures in the rows reported):

| configuration | card recall (gold papers among the kept papers) | paper recall at 8 |
|---|---|---|
| vector-vista (embedding alone, 18 Nov) | – | 0.54 |
| vector-vista-xrerank64-cap2 | – | **0.55** |
| hybrid-vista-xrerank128 | – | 0.51 |
| cards10-xrerank64 | 0.69 | 0.43 |
| cards15-xrerank64 | 0.79 | 0.47 |
| cards10-xrerank64-cap2 | 0.69 | 0.49 |
| cards15-xrerank64-cap2 | 0.72 | 0.49 |

Reading: the card stage does what it was built for (keeping 15 papers by card holds 72 to 79 percent of the gold papers, against 0.74 for the passage embedding at 64 candidates), but the final eight passages come from 3.8 distinct papers on average, so paper recall at 8 cannot exceed what four papers cover; card-first retrieval ends at 0.43 to 0.49, below the embedding alone. The per-paper cap of 2 adds about 0.05. From the recorded card order, the card stage's recall if only the top N papers were kept: N=1 0.24, 2 0.33, 4 0.49, 5 0.58, 8 0.67, 10 0.69, 15 0.79: the card ranker is useful but not sharp. Two configurations with one passage per paper (`cards10-xrerank64-cap1`, `cards15-xrerank64-cap1`) were added so the final eight hold eight papers; they run on the next job. The cross-encoder over cards made the shortlist slightly worse than embedding order (0.72 against 0.85 at 15 papers on the run where the passage stage had failed and the card stage was embedding-only).

**Twelve ways to rank papers, by how many papers must be kept to reach the gold paper** (scratch comparison, query embeddings on the job, passage vectors from the local cache, ids and numbers only kept): card text in four forms (full card, summary only, findings only, keywords only), the first 1,500 characters as an abstract proxy, the centroid of the paper's passage vectors, the best passage, the mean of the best three passages, BM25 over card text and over the full text, and the cross-encoder over cards and over lead text. Walling (63 gold papers): every embedding method reaches 0.60 to 0.65 at 8 papers and 0.71 to 0.75 at 15; the two-sentence summary alone is best at 3 to 5 papers (0.44 / 0.56, median gold rank 4) and the passage centroid, which needs no model call, matches the full card (0.65 against 0.60 at 8); BM25 trails by 0.1 to 0.2. Yanez (85 gold papers, 121 papers): every method sits at 0.29 to 0.36 at 8 papers and 0.39 to 0.54 at 15, median gold rank 14 to 27; the cross-encoder over full cards is best at 15 and 20 papers (0.54 / 0.62), the abstract proxy and keywords beat the summary, and BM25 over the full text is as good as any embedding. Conclusion: the form of the compacted text moves paper ranking by a few hundredths and shorter text is slightly better; an LLM summary does not beat the raw passage vectors; the Yanez gold papers are hard to reach under every representation of the paper, which points at the questions and gold rather than the index. SPECTER2 (citation-trained paper embeddings, run on the CPU) is the one remaining representation with a different signal; it was being set up at the time of writing.

**SPECTER2** (user approval 01:10 UTC; `allenai/specter2_base` with the `allenai/specter2` proximity adapter for papers and `allenai/specter2_adhoc_query` adapter for questions, CLS vector, cosine; PyTorch 2.15 and the `adapters` library in a scratch virtual environment, CPU, 4 and 10 s per set; nothing left the machine but the model download). Paper text was title plus the 1,500-character lead, title plus card summary, or title plus card keywords. Walling: 0.46 to 0.54 at 8 papers and 0.65 to 0.73 at 15, below every 0.6B text embedding (0.60 to 0.65 / 0.71 to 0.75). Yanez: title plus lead with the ad-hoc query adapter is the best single method at 8 and 10 papers (0.42 / 0.44 against 0.33 to 0.36 / 0.38 for the 0.6B) but falls behind at 15 and 20 (0.51 / 0.53 against 0.47 / 0.55); the proximity adapter on the query side is worse everywhere. Reading: the citation-trained signal is different (it finds some Yanez papers the text embedding misses) but not stronger, and on the smaller Walling pool it is clearly weaker; a rank fusion of the two could be tried on a later job, as a modest gain at the 8-to-10-paper mark on Yanez only. SPECTER2 is not adopted into the service; the scratch environment can be deleted.

**Yanez reviewed set, 56 questions, paper recall at k=8, same six configurations** (`...retrieval-dss-layer-answers-yanez-paragraphs-20261119T011135Z.json`, 0 failures, finished 01:15 UTC, minutes before the job's cutoff). Reference from 18 Nov: vector-vista 0.40, vector-vista-xrerank64 0.45, ontology-soft-expand-rank-vector-vista-xrerank64 0.46.

| configuration | card recall | paper recall at 8 |
|---|---|---|
| vector-vista-xrerank64-cap2 | – | **0.45** |
| hybrid-vista-xrerank128 | – | 0.42 |
| cards10-xrerank64 | 0.47 | 0.35 |
| cards15-xrerank64 | 0.56 | 0.39 |
| cards10-xrerank64-cap2 | 0.47 | 0.36 |
| cards15-xrerank64-cap2 | 0.56 | 0.40 |

Reading: on the development set the card stage keeps only 47 to 56 percent of the gold papers in a 10- or 15-paper shortlist, and card-first retrieval ends 0.05 to 0.10 below the plain reranked path; the per-paper cap of 2 costs nothing on the reranked path and gains nothing. Card-first retrieval is therefore not adopted as the default on either corpus. The cards themselves stay as candidate graph records and retrieval aids for the review page, and the one-passage-per-paper variants remain to be measured.

## 2026-11-19, 02:50 to 03:46 UTC: job 2a3d9379 (port 60742); the gold check on every question, hold-outs, and the per-paper cap as the lever

Job `2a3d9379-83a8-4485-8598-66d2fa694dec-007` reached RUNNING at 02:50 UTC after 2 h 40 min in the queue. Sequence as planned: the default `Qwen/Qwen3.5-0.8B` unloaded (the first attempt at 02:50 hit the backend's 502 window, a side loop caught it a minute later), embedder warmed, `Qwen/Qwen3-32B` listed after 493 s, 91.0 GB used with the 32B and the 0.6B before the reranker. A runbook defect cost nothing but ten minutes: zsh does not word-split an unquoted command variable, so the sweep lines ran as one unknown program; replaced with a shell function.

**Gold check on every accepted question** (`scripts/verify_gold_papers.py --all`, 32B, six passages per paper, 0 failures). Yanez, 57 questions, 83 (question, paper) pairs: 37 supported, 20 partial, 26 not supported; 13 questions have no gold paper the model could tie to the review's claim from the held text (y-015, y-040, y-054, y-064, y-069, y-089, y-092, y-123, y-140, y-171, y-172, y-173, y-174; eleven of them single-gold). Walling, 33 accepted questions, 63 pairs: 23 supported, 24 partial, 16 not supported; 7 questions with nothing supportable (w-010, w-039, w-055, w-062, w-076, w-082, w-085). Papers that fail repeatedly are the broad ones cited for background (ltc21 3 of 12 pairs, mzjs18 4 of 7).

**Hold-outs (user decision, 03:20 UTC).** A new review decision `hold` keeps a question out of the exported set without rejecting it; the export lists held questions under `held_out` with the reason, and `answer-eval` copies that list into every results header. The 13 Yanez and 7 Walling questions above are held with the reason "gold check found no held passage of any gold paper that supports the review claim". Exported sets are now **Yanez 44** and **Walling 26** questions. The hold is reversible (`reset`); the questions can be redrafted from the papers themselves later. The gold check is model screening, not a human judgement, so the hold-out list stays visible in the results rather than silently shrinking the sets.

**Rescoring against supportable gold.** On the 56-question Yanez set as it stood, the reranked vector path scored 0.45 on all gold and 0.62 on the 33 questions whose gold the check supported (0.64 with soft ontology expansion); hybrid without reranking stayed at 0.32 either way. About half of the Yanez shortfall was gold that the held text cannot support.

**Retrieval sweep, paper recall, every file rescored on the current 26 and 44 questions** (files `...-2026111{8,9}T*.json`; the `hypo-*` configurations are the question rewrite of spec section D.3, one 32B call per question, cached across configurations, 0 parse failures; the rewrite changed the retrieved set in 29 of 33 Walling questions).

| configuration | k | Walling (26) | Yanez (44) | mean |
|---|---|---|---|---|
| vector-vista-xrerank64 | 8 | 0.48 | 0.50 | 0.49 |
| vector-vista-xrerank64-cap2 | 8 | 0.56 | 0.50 | 0.53 |
| vector-vista-xrerank64-cap1 | 8 | 0.59 | 0.52 | 0.56 |
| hypo-vista-xrerank64 | 8 | 0.48 | 0.51 | 0.50 |
| hypo-vista-xrerank64-cap2 | 8 | 0.56 | 0.51 | 0.54 |
| **hypo-vista-xrerank64-cap1** | 8 | 0.61 | 0.53 | **0.57** |
| cards15-xrerank64-cap1 | 8 | 0.51 | 0.50 | 0.51 |
| hybrid-vista-xrerank128 | 8 | 0.51 | 0.46 | 0.49 |
| vector-vista-xrerank64 | 12 | 0.50 | 0.54 | 0.52 |
| vector-vista-xrerank64-cap2 | 12 | 0.60 | 0.55 | 0.57 |
| **vector-vista-xrerank64-cap1** | 12 | 0.70 | 0.57 | **0.63** |
| cards15-xrerank64-cap1 | 12 | 0.57 | 0.58 | 0.58 |

Reading. (1) The per-paper cap is the lever: at k=8 cap 1 adds 0.06 to 0.07 on Walling and 0.01 to 0.02 on Yanez over no cap, and it is the cap, not the candidate pool, that spreads the final list across papers (uncapped lists spanned about 3.8 papers). (2) The question rewrite is close to neutral on its own (0.50 vs 0.49) and adds about 0.01 on top of cap 1; it is kept as an option, not a default, because it costs a 32B call per question. (3) k=12 with cap 1 is the best retrieval seen on either corpus (0.70 / 0.57), at the price of fifty percent more context for the generator; the rewrite was not run at k=12 (stopped for time). (4) Card-first retrieval with cap 1 recovers at k=12 (0.58 mean, best single Yanez number 0.58) but is still below the plain cap-1 path there; it is not adopted. **Generation path chosen for this job: `hypo-vista-xrerank64-cap1`, k=8** (highest k=8 mean; the k=12 rule requires the same configuration to gain 0.05, and the rewrite has no k=12 run). Generation started 03:46 UTC: one repetition, Walling then Yanez, raw replies kept locally; judged against the reviewed reference answers afterwards (next section).

## 2026-11-19, 03:46 to 04:46 UTC: generation on the chosen path and the judge; retrieval gains did not move judged answer quality

`answer-eval --generator vista --configs hypo-vista-xrerank64-cap1 --k 8 --repetitions 1 --keep-raw` on both exported sets (Walling 26, 03:46 to 04:07 UTC; Yanez 44, 04:07 to 04:43 UTC), 32B at about 35 to 37 s per answer including the rewrite call, 70 of 70 answered, 0 parse failures, 0 abstentions. Results `groundwater-subsidence-vista-Qwen_Qwen3-32B-20261119T034603Z.json` (Walling) and `...-20261119T040749Z.json` (Yanez); both headers carry the `held_out` list. The verbatim check flagged one claim per set (w-004, y-006) that repeats passage text; those files stay uncommitted until the claims are stripped. Judged with `scripts/judge_answers.py` on Tejas against the reviewed reference answers (`judge-...-20261119T040942Z.json`, `judge-...-20261119T044547Z.json`), one answer per set withheld as `no_answer`.

| set, questions | run | retrieval path (k=8) | paper recall | agrees / partial / disagrees | agreement |
|---|---|---|---|---|---|
| Walling, 26 | 18 Nov | ontology-soft + xrerank64 | 0.49 | 8 / 17 / 1 | 0.64 |
| Walling, 26 | 19 Nov | rewrite + xrerank64 cap 1 | 0.61 | 9 / 14 / 2 | 0.64 |
| Yanez, 44 | 18 Nov | ontology-soft + xrerank64 | 0.50 | 19 / 18 / 5 | 0.67 |
| Yanez, 44 | 19 Nov | rewrite + xrerank64 cap 1 | 0.53 | 22 / 13 / 8 | 0.66 |

The 18 Nov rows are the earlier judge files rescored on the questions kept today (agreement = agrees + half of partial, over judged answers). Reading: a 0.12 gain in paper recall on Walling and 0.03 on Yanez produced no change in judged agreement; the 19 Nov Yanez answers are more often fully right and more often wrong (22 agrees and 8 disagrees against 19 and 5). With one repetition and 26 or 44 questions, differences under about 0.08 are inside the noise, so the honest statement is: the cap-1 path retrieves more of the gold papers and the 32B's answers are judged the same. Source citation accuracy stayed low (0.20 Walling, 0.14 Yanez): the model cites a passage of the right paper less often than it retrieves one. Next job: the same path at k=12 (the best retrieval seen, 0.70 / 0.57) against k=8 with two repetitions, so that a generation difference, if any, can be seen; and a look at why cited passages miss the gold papers the context contains.

## 2026-11-19, 11:55 UTC: why source citation accuracy is low (offline, no job)

Per-row analysis of the two 19 Nov generation files (and the 18 Nov ones) with the scratch script `cite_analysis.py`: for each answered question, which retrieved passages come from a gold paper, and which passages the answer cites.

| set | k | path | cited per answer (of 8) | gold passages in context, per answer | gold passages cited / in context | non-gold cited / in context | citation accuracy | gold share of context |
|---|---|---|---|---|---|---|---|---|
| Walling, 26 | 8 | rewrite + cap 1 | 4.3 | 1.15 | 20 / 30 = 0.67 | 0.52 | 0.20 | 0.14 |
| Yanez, 44 | 8 | rewrite + cap 1 | 4.8 | 0.61 | 22 / 27 = 0.81 | 0.58 | 0.14 | 0.08 |
| Walling, 26 | 8 | ontology-soft (18 Nov) | 4.3 | 2.27 | 34 / 59 = 0.58 | — | 0.31 | 0.28 |
| Yanez, 55 | 8 | ontology-soft (18 Nov) | 4.7 | 1.53 | 52 / 84 = 0.62 | — | 0.21 | 0.19 |

Reading: the metric is bounded by the share of the context that is gold, not by the model. With the per-paper cap at 1, each of the 8 passages is from a different paper and a question has 1.6 to 2.1 gold papers, so even an answer that cited only gold passages could not exceed about 0.2 to 0.25; the answers cite 4 to 5 passages and cite a gold passage more often than a non-gold one (0.67 against 0.52 on Walling, 0.81 against 0.58 on Yanez), so the 32B is selecting in the right direction. The 18 Nov path scored higher on this metric only because, without the cap, it held two or three passages of the same gold paper. `source_citation_accuracy` therefore tracks retrieval precision under the cap and is not a generation quality signal; the ratio to report for the generator is gold passages cited over gold passages in context (0.67 / 0.81), and the gap to close remains retrieval recall: in 4 of 26 and 5 of 44 answers a gold paper was in the context and went uncited, against 25 of 55 (Walling) and 42 of 69 (Yanez) gold-paper slots that never reached the context (the Yanez macro recall of 0.53 hides a micro recall of 0.39: questions with several gold papers lose most of them).

A third job (`e2f32f93`, queued 11:49 UTC) was cancelled by the user before it started; its runbook (the same path at k=12 with two repetitions on both sets, then a second k=8 repetition, each file judged on Tejas as it lands) is ready for the next job.

## 2026-11-19, 16:32 to 18:32 UTC: job 488cc895 (gh-dev, port 60049); k=12 against k=8 on the cap-1 rewrite path, and why the line is flat

Submitted on `gh-dev` (2 h) and `gh` (6 h) at once; the `gh-dev` job started first (queued 15:35, RUNNING 16:32 UTC). First
failure of the day was not the node: the laptop sat on a campus network that drops outbound connections on high ports (port
22 and 8443 reachable, 60049 and last night's 60742 not, to TACC and to a port-echo service alike), so the backend check hung
until the user moved to the VPN at 16:48. Then 0.8B unloaded, embedder warm, 32B listed after 541 s, generation from 16:57.

`answer-eval --generator vista --configs hypo-vista-xrerank64-cap1 --k 12 --keep-raw`: Walling with two repetitions (16:57 to
17:44, results `groundwater-subsidence-vista-Qwen_Qwen3-32B-20261119T165749Z.json`, judge `...-20261119T174621Z.json`), then
Yanez with one repetition instead of the planned two, because at about 48 s per answer the 88-answer stage would not have
finished before the node died (17:45 to 18:20, results `...-20261119T174416Z.json`, judge `...-20261119T182223Z.json`).
The runbook was stopped between the stages and restarted with the shorter plan; partial rows of a killed run land in the
`.rows.jsonl` file, but a complete one-repetition file was preferred.

| set, questions | path | paper recall | agrees / partial / disagrees | agreement | parse failures |
|---|---|---|---|---|---|
| Walling, 26 | k=8 (job 2a3d9379) | 0.61 | 9 / 14 / 2 | 0.64 | 0 of 26 |
| Walling, 26 | k=12, rep 1 | 0.71 | 7 / 14 / 1 | 0.64 | 3 of 26 |
| Walling, 26 | k=12, rep 2 | 0.71 | 8 / 14 / 2 | 0.63 | 3 of 26 |
| Yanez, 44 | k=8 (job 2a3d9379) | 0.53 | 22 / 13 / 8 | 0.66 | 0 of 44 |
| Yanez, 44 | k=12, rep 1 | 0.57 | 20 / 15 / 6 | 0.67 | 1 of 44 |

Agreement = agrees + half of partial, over judged answers (parse failures and the verbatim-withheld answer are `no_answer`).
The two Walling repetitions gave the same verdict on 24 of 26 questions, so generation noise at temperature 0 is small; the
Yanez k=12 verdicts match the k=8 verdicts on 33 of 44 questions, with 4 improved and 5 worse. Ten more points of paper
recall on Walling and four on Yanez did not move judged quality, which closes the k question: **k=12 is not adopted for
generation** (same agreement, longer prompts, about 3 s more per answer) and cap 1 at k=8 stays the path. Latency 39 s
(Walling) and 36 s (Yanez) per answer including the rewrite call; k=12 contexts peaked at 11.7k characters, under the 24k cap.

**Parse failures at k=12 were a schema artefact.** Six Walling rows and one Yanez row failed: one 180 s timeout and six
`unparseable`. The run does not keep failed reply text, so the three Walling questions that failed in both repetitions were
re-asked on the node after the Yanez run with the identical prompt (scratch `probe_failed.py`): all three replies were
complete JSON answers with five cited claims each (270 to 290 completion tokens, finish `stop`) that left out the empty `gaps`
and `uncertainties` lists, which the pydantic schema required. The 32B drops the empty keys only with the longer k=12
context. `GeneratedAnswer.gaps` and `.uncertainties` now default to empty lists (the strict OpenAI JSON schema in
`answer_schema` is hand-written and still requires them, so that path is unchanged); with the fix, six of the seven failures
would have parsed. The results files above stand as measured.

**Why the line is flat, from the judge's reasons.** Partial verdicts are overwhelmingly omissions ("covers X and Y but omits
Z, W"): the reference answers are the review's own lists and each primary paper supports one or two items. Wrong-facet
answers account for about 8 of the 44 Yanez verdicts. A keyword check of the 12 Walling omission verdicts against the
retrieved and cited passages (scratch) split them evenly: 5 omitted items were in a passage the answer *cited* (trust, LCA and
cost-benefit, MADM, linguistic uncertainty, output uncertainty), 1 was retrieved and not cited (feedback), 6 were never
retrieved but exist elsewhere in the corpus (4 to 49 passages each). So half the gap is the generator leaving out items it was
given and half is retrieval never bringing them in; neither lever alone can close it. Built in response (design spec D.4,
Standard tier, skeptic and architect reviewed): the `facets` retrieval strategy (question typing plus per-facet reranked pools
with reserved slots for the original question, cached in `work/question-facets.json`) and the `--prompt-variant exhaustive`
generator instruction, kept independent for a 2x2 on the next job (`job4_runbook.sh`, gh node, 6 h): retrieval {hypo cap 1,
facets} x prompt {default, exhaustive} at k=12, one repetition per cell on both sets, judged per file, read on
enumeration-shaped questions first. Source citation accuracy (0.23 Walling, 0.14 Yanez at k=12) is bounded by the gold share
of the context under cap 1 (11:55 section above) and is not read as a generation signal.

Not verified: `facets` live (built and tested offline against a fake chat and reranker only); the exhaustive prompt's parse
rate at 8 claims; the typing's accuracy (to be spot-checked from the cache file after the first retrieval-only run).

## 2026-11-20, 04:05 to 06:03 UTC: job eb331be3 (gh-dev, port in `work/vista-eb331be3.env`); the 2x2 answered early, and the ceiling is the benchmark

Queue history first, because it cost a node: a `gh-dev` job (828db0b4) submitted at 17:26 on the 19th ran from 21:22 to 23:25
UTC unused, because the Tapis token had expired at 20:02 and the watcher was pinned to one job id. Since then the user's TACC
credentials sit in the git-ignored, owner-only `.env`; a scratch script requests a 4-hour token with the password grant when
the current one has under 20 minutes left, and the watcher polls the whole job list and takes any FlexServ job that reaches
RUNNING. Job eb331be3 started at 04:05 UTC; a second bug surfaced at once: `vista-discover --write-env` writes only the
endpoint, model and key, so the per-job env file lacked the embedding and reranker names and the embedder warm-up failed. Fixed
in the env file, defaulted in the runbooks and appended by the watcher for later nodes; relaunched 04:09, 32B listed 04:13.

**Retrieval-only, k=12, facets against the rewrite path** (`...retrieval-edss-...-20261120T041354Z.json`, `...retrieval-dss-...-20261120T042429Z.json`; 70 typings cached in `work/question-facets.json`, 0 errors):

| set | facets paper recall | rewrite path | gold slots found by both / union | only facets / only rewrite |
|---|---|---|---|---|
| Walling, 26 | 0.67 | 0.71 | 34 and 35 of 55 / 37 | 2 / 3 |
| Yanez, 44 | 0.54 | 0.55 | 29 and 29 of 69 / 30 | 1 / 1 |

Shapes assigned by the 32B: Walling 23 enumeration, 2 comparison, 1 applicability; Yanez 23 enumeration, 10 specific, 5
applicability, 5 comparison, 1 definition. The facet questions are category paraphrases of the whole question ("what analytical
methods", "what modeling approaches", "what participatory methods"; for a "three main questions" prompt, "what is the first /
second / third main question"), not the items the references list, so they reach the same papers as the question itself.
Facet retrieval is therefore **not pursued**; the strategy stays in the code as measured.

**Generation, k=12, cap-1 rewrite path, prompt variants.** The first `exhaustive` variant appended an instruction but left the
base prompt's "at most 5 brief claims" in place, and the 32B returned exactly 5 claims on every answer, as it does with the
default prompt (every default answer in every file so far has 5 claims). `exhaustive8` lifts the base limit to 8 as well.

| set | prompt | answered | claims per answer | passages cited | judge agrees / partial / disagrees | agreement | default on the same questions |
|---|---|---|---|---|---|---|---|
| Walling, 26 | exhaustive (5-claim cap kept) | 26 / 26 | 5.0 | 4.3 | 7 / 15 / 2 | 0.60 | 0.64 (16 of 26 verdicts identical) |
| Yanez, 44 | exhaustive8 | 44 / 44 | 7.4 | 6.3 | 22 / 14 / 8 | 0.66 | 0.67 (33 of 41 identical, 4 better, 4 worse) |
| Walling, 26 | exhaustive8 | 17 of 26 before the node ended | 7.9 | – | not judged (raw text is written at the end of a run) | – | – |

Results `groundwater-subsidence-vista-Qwen_Qwen3-32B-20261120T044120Z.json` (judge `...-20261120T050249Z.json`) and
`...-20261120T050330Z.json` (judge `...-20261120T054815Z.json`); the partial Walling run is `...-20261120T054604Z.rows.jsonl`.
On the 20 Yanez questions typed enumeration, agreement is 0.625 under both prompts, with one partial converting to agree. The
extra claims are other things the passages support, not the reference's missing items. No parse failure in 87 k=12 answers after
the empty-list default (the `GeneratedAnswer` fix from job 488cc895), against 7 in 96 before it. Latency 44 to 46 s per answer
with 8 claims, against 36 to 39 with 5.

**Reading.** Every arm tried on these two sets leaves judged agreement between 0.60 and 0.67: k 8 or 12, per-paper cap, question
rewrite, facet retrieval, 5 or 8 claims. Paper recall moved from 0.49 to 0.71 and claim count from 5 to 8 without the verdicts
following, and verdicts on the same question are stable across repetitions (24 of 26) and across arms (33 of 41). The omission
verdicts come from reference answers that are the review author's synthesis of several papers, and neither more passages nor
more claims make an answer from primary papers reproduce that list. The ceiling is the benchmark's reference standard, not the
pipeline. Two consequences, approved as the plan on the 20th: (1) sentence-level questions drafted from the citing sentences
(`draft_questions_from_review.py --mode held-papers`): on this node the drafts started as it died (Yanez 89 citing sentences
eligible after skipping the 44 accepted paragraphs, Walling only 8) and are first in the extras list for the next node;
(2) score correctness of what an answer states separately from coverage of the reference's list, instead of one agreement
number. The plain cap-1 arm without the rewrite (can the rewrite call be dropped) is second in the extras list.

Housekeeping: the results and judge JSON files hold no model text (checked across all nine generation files: no row carries a
string over 60 characters), so the `raw_verbatim_check` header note concerns only the git-ignored raw files under `work/` and the
results files are committable as they are.

## 2026-11-20, 12:00 UTC: what each retrieval channel finds on its own (offline run, no job)

`answer-eval --retrieval-only --k 12` for the offline channels (`lexical` token overlap, `hybrid` trigram-hash fusion,
`ontology-expand`, `ontology-soft-expand-rank`; files `...retrieval-*-20261120T1*.json`) set beside the top 12 of the
Vista channels already measured at k=12 (vector cap 1 from the 19th, rewrite and facets from job eb331be3). Per channel: gold
paper slots whose paper has a passage in that channel's top 12, and the slots no other channel reaches (scratch
`channel_contribution.py`).

| set | lexical | hybrid | ontology-expand | vector + reranker, cap 1 | rewrite | facets | union of all |
|---|---|---|---|---|---|---|---|
| Walling, 55 slots | 0.27 (3 unique) | 0.38 | 0.38 | 0.62 | 0.64 | 0.62 (1) | **0.76** |
| Yanez, 69 slots | 0.29 (5 unique) | 0.29 (1) | 0.25 (1) | 0.45 (3) | 0.42 | 0.42 (1) | **0.62** |

Offline text and graph channels together: 0.47 Walling, 0.48 Yanez; neural channels together: 0.67 and 0.48. Slots only the
offline channels reach: 5 Walling, 10 Yanez; only the neural channels: 16 and 10. Reading: on Yanez the lexical channel finds
gold the embedding misses as often as the reverse, so the candidate pool should be the fusion of both before the cross-encoder
(the earlier `hybrid-vista-xrerank128` without a cap scored below the vector pool, so the test is the fused 128-pool with cap 1:
`hybrid-vista-xrerank128-cap1`, added). The ontology expansion adds one unique slot on Yanez and none on Walling at k=12, so the
graph is not yet an independent evidence channel on these sets. The union, 0.76 and 0.62, is the ceiling a perfect fusion of
the measured channels could reach at k=12; the embedder's own curve reaches 0.82 and 0.91 only at 256 candidates.

## 2026-11-20, 12:52 to 13:10 UTC: job 1d451256 (gh, 6 h, port in `work/vista-1d451256.env`); the 8B embedder and the wide pool, measured on the current sets

The gh job started after 21 h 30 min in the queue. Embedder stage first (one GPU-heavy thing at a time): Qwen3-Embedding-8B
loaded (16.8 GB with the reranker), the passages its cache lacked embedded (the cache went from 3,688 to 15,334 passage vectors;
query vectors are now persisted too, `data/vectors/vista-<model>.queries.json`, hashes and numbers only, so a vector-path
configuration can later run with the 8B unloaded), retrieval-only on both sets, then the 8B unloaded and the 0.6B run on the same
wide pools. Files `...retrieval-*-20261120T125359Z/125746Z/125851Z/130535Z` (8B) and `...-20261120T130[79]*` (0.6B). 0 rerank
errors. Paper recall, one passage per paper:

| set, k | pool fed to the cross-encoder | 0.6B | 8B |
|---|---|---|---|
| Walling, 8 | 64 vector | 0.59 to 0.61 (19 Nov) | 0.62 |
| Walling, 8 | 128 vector + lexical fused | – | 0.56 |
| Walling, 12 | 64 vector | 0.70 (19 Nov) | 0.71 |
| Walling, 12 | 128 vector | 0.70 | **0.75** |
| Walling, 12 | 128 fused | 0.69 | 0.67 |
| Yanez, 8 | 64 vector | 0.52 to 0.53 (19 Nov) | 0.54 |
| Yanez, 8 | 128 fused | – | 0.56 |
| Yanez, 12 | 64 vector | 0.57 (19 Nov) | 0.61 |
| Yanez, 12 | 128 vector | 0.57 | 0.63 |
| Yanez, 12 | 128 fused | 0.63 | **0.65** |

Reading. (1) The 8B is a steady +0.01 to +0.04 over the 0.6B on the same pool, and it is the only component so far whose
gain grows with the pool: 64 to 128 vector candidates adds 0.04 on Walling with the 8B and nothing with the 0.6B. (2) Lexical
fusion into the pool is set-dependent exactly as the channel analysis (12:00 section) predicted: Yanez had lexical-only gold and
gains 0.02 to 0.06 from the fused pool with either embedder; Walling had almost none and loses 0.03 to 0.08. (3) Best retrieval
seen per set: Walling 0.75 (8B, 128 vector, k=12), Yanez 0.65 (8B, 128 fused, k=12); at the adopted k=8, 0.62 and 0.56. The
generation arm with 8B retrieval from cached vectors (`vector-vista-xrerank64-cap1`, k=8, both sets) runs in this node's
extras beside the same arm with the 0.6B, so the embedder's effect on judged answers is isolated.

## 2026-11-20, 13:17 to 16:35 UTC: jobs 1d451256 and 9d83b0ad; the rewrite dropped, the 8B neutral on generation, and the sentence-level benchmark moves

Two nodes ran the shared extras list with claim markers (each item once): the gh job 1d451256 (half b, 6 h) and the dev job
9d83b0ad (half c, 13:21 to 15:21 UTC). All k=8 unless stated; judge `gpt-oss-120b` on Tejas; agreement = agrees + half of
partial over judged answers.

**Paragraph sets, generation arms** (results `...-20261120T1332*`, `T1344*`, `T1348*`, `T1401*`, `T1415*`, `T1428*`, `T1432*`, `T1456*`, `T1507*`):

| arm | Walling, 26 | Yanez, 44 |
|---|---|---|
| rewrite + cap 1 (19 Nov) | 0.64 | 0.66 |
| plain cap 1, no rewrite, 0.6B | 0.60 (23 of 26 verdicts as the rewrite path) | 0.67 (31 of 44) |
| plain cap 1, 8B retrieval from cached vectors | 0.64 (22 of 26 as the 0.6B arm) | 0.66 |
| rewrite + cap 1, k=12, two repetitions | 0.64 / 0.63 | 0.67 / 0.68 (34 of 44 identical) |
| facets + default prompt, k=12 | 0.65 | 0.61 |

Decisions from these rows: the **question rewrite is dropped** (it costs one 32B call per question and moves neither recall nor
agreement on either set); the **8B embedder is not adopted for generation paths** (+0.02 to +0.03 paper recall, no change in
agreement); the Yanez **noise floor** is about 0.01 in agreement between repetitions with 10 of 44 verdicts flipping, so arm
differences under about 0.05 are noise. The paragraph sets show no movement from retrieval or prompt changes; they are kept and tracked (user decision, 20 Nov) because they test synthesis across papers.

**Sentence-level Yanez set** (`dss-layer-answers-yanez-sentences.json`, 84 questions accepted by the user on the 20th from the
89 drafted by `draft_questions_from_review.py --mode held-papers`, 5 rejected, one reference answer edited; 68 questions with
one gold paper, 16 with two to eleven). Retrieval-only (`...retrieval-dss-layer-answers-yanez-sentences-20261120T154247Z.json`):

| path, k=8 | all 84 | single-paper (68) | multi-paper (16) |
|---|---|---|---|
| plain cap 1 | 0.61 (right paper for 48 of 68) | 0.71 | 0.18 |
| fused 128 pool, cap 1 | 0.62 | 0.72 | 0.17 |
| no cap | 0.58 | 0.69 | 0.09 |

Generation with plain cap 1 (`...-20261120T154610Z.json`: 78 answered, 5 abstained, 1 failed, 32 s per answer; judge
`judge-...-20261120T154610Z-*.json`):

| subset | agrees / partial / disagrees | agreement |
|---|---|---|
| all 84 | 46 / 17 / 14 | **0.71** |
| single-paper questions | 40 / 11 / 10 | **0.75** |
| multi-paper questions | 6 / 6 / 4 | 0.56 |
| single-paper, right paper in the top 8 | 34 / 6 / 4 | **0.84** |
| single-paper, right paper missed | 6 / 5 / 6 | 0.50 |

Reading: the same pipeline that sat at 0.60 to 0.67 on paragraph questions scores 0.75 on single-paper questions, and on this
benchmark retrieval reaches the verdicts: 0.84 when the right paper is retrieved against 0.50 when it is not. The 0.80 judge
target proposed in section D is within reach on retrieved single-paper questions; the gap is retrieval recall (0.71) and the
multi-paper questions, which retrieve poorly (0.17) and judge at 0.56. Next on the gh node: the fused 128 pool through
generation, a repetition of plain cap 1, and the 8 unreviewed Walling sentence questions. FP8 (Qwen3-32B-FP8) could not load on
job 5bcc9423 because the jobs run with `--quantization none`; the load endpoint ignores a quantization field. Job 79802ead was
submitted with `--quantization checkpoint` and the FP8 model as the job's model, to test co-residency with the 8B embedder.

Review page (2026-11-20): each question now shows its gold papers with their citation keys, and the source paragraph with every
citation key marked as gold for the question, held but not gold, or not held (bracket and author-year styles, resolved against
the layer manifests); `tests/test_review.py` covers both styles.

## 2026-11-20, 17:17 to 18:32 UTC: the question rewrite on the sentence set, and passages embedded with their paper's context (option 1)

**Rewrite on the reviewed sentence set** (`...-20261120T171745Z.json`, judge `...-171745Z-*.json`), against plain one passage per
paper (`...-154610Z`): right paper found on single-paper questions 0.71 both; agreement 0.67 against 0.71 overall, 0.70 against
0.75 on single-paper questions, 0.77 against 0.84 where the right paper was found. The rewrite costs one answer-model call per
question and does not help on either benchmark: **dropped from the default path**. The fused 128-candidate pool
(`...-163213Z`) also matched the plain path (0.70 overall, 0.81 where found).

**Option 1, passages embedded with their paper's context** (`answer-eval --embed-context`, user-approved): each passage embedded
as "title, card summary, passage" (`card`) or "title, passage" (`title`) with the small embedder, separate vector caches
(`data/vectors/vista-Qwen-Qwen3-Embedding-0.6B.ctx-*.json`), queries unchanged; retrieval only, top 8, one passage per paper
(`...retrieval-*-20261120T1826*`, `T1829*`, `T1830*`, `T1831*`):

| benchmark | plain passage | title + card summary + passage | title + passage |
|---|---|---|---|
| sentence set, single-paper questions | 0.71 (48 of 68) | 0.68 (46) | 0.72 (49) |
| Walling paragraphs | 0.59 | **0.40** | – |
| Yanez paragraphs | 0.52 | **0.37** | – |

Reading: the card summary prefix is harmful everywhere, by 0.15 to 0.19 on the paragraph sets: the same 400-character summary on
every passage of a paper makes that paper's passages near-identical to the embedder, so the passage that answers the question no
longer stands out. The title prefix is neutral (one question). Option 1 is **not adopted**; the code stays as measured.
Consequence for option 2 (one model-written summary per paragraph): the summaries differ per paragraph, so they do not share text
the way the card prefix did, and they should be searched as a second vector per passage beside the passage itself, never
prefixed or substituted, so that a summary can only add a match.

## 2026-11-20, 17:40 to 19:40 UTC: job 79802ead; the compressed (8-bit) answer model on this server

Job submitted with `--model-name Qwen/Qwen3-32B-FP8 --quantization checkpoint` (the FlexServ jobs otherwise run with
`--quantization none`, which refuses pre-compressed checkpoints; the load endpoint ignores a quantization field). The model
loaded and answered. Graphics-card memory, as reported by `/v1/flexserv/resources`:

| models resident | memory used of 95.6 GB |
|---|---|
| full 16-bit answer model, reranker, small embedder (earlier jobs) | 91 to 93 GB |
| compressed answer model, small embedder | 87.7 GB |
| compressed answer model, small and large embedders | 95.5 GB |
| plus the reranker | out of memory: the answer worker died, the large embedder returned out-of-memory |
| after recovery: compressed answer model, reranker, small embedder | 84.1 GB |

The weights halve (about 33 GB against 66) but the server sizes the answer cache to the free space, so the saving does not
leave room for the large embedder beside the reranker. Recovery: the large embedder unloaded once the stuck reranker load
cleared, then the answer model unloaded and reloaded fresh (about 15 minutes; a cancel deadline was set at the user's request
and not needed).

Answers on the reviewed sentence set, one passage per paper, top 8, small embedder (`...-Qwen_Qwen3-32B-FP8-20261120T175923Z.json`,
judge `...-175923Z-20261120T194005Z.json`): about 42 s per answer against 32 s for the full model; after question 51 the server
answered every request in 0.03 s with an endpoint error until the run ended, so 36 answers (33 answered, 3 abstained) exist. On the
31 questions judged for both models: compressed 0.66 (16 / 9 / 6) against full 0.74 (19 / 8 / 4), 21 of 31 verdicts identical. The
Walling run started at 19:38 failed entirely as the node ended. Reading: on this server the compressed model is slower, saves
almost no memory and judged lower on a small sample; it is **not adopted**. The lever for co-residency is the job's cache
reservation (serving profile), not the weight format.

`answer-eval` change from this job: claim text is written as each answer completes, and a run that stops part-way still writes a
results file with a `partial` header so the judge can score it (`tests/test_answer_eval.py`).

## 2026-11-21, 12:44 to 13:49 UTC: job 7dd61670; per-paragraph summaries as a second search entry (option 2), small fair pool

Pool: 48 papers of the `dss` layer (16 whose gold paper the default search used to miss, 16 it used to find, 16 unrelated), 3,923
passages, the 49 reviewed single-paper sentence questions whose gold paper is in the pool (seed 20261120). Every passage got a
one-sentence general summary from `scripts/draft_passage_summaries.py` (413 calls in 26 minutes, 3,921 written, 522 empty for
headings and fragments, 2 failed). The summaries were written by the compressed 8-bit 32-billion-parameter model, because this job
was a resubmit of the compressed-model probe and its quantization setting refused the full-size model (the first runbook pass
therefore failed every call; the refused load also held memory until the compressed model was unloaded and reloaded). All arms use
the same summaries, so the comparison is fair. Search path in every arm: small embedder, cross-encoder, one passage per paper,
top 8. Summary text and vectors stay under `data/`.

Correction (14:02 UTC): the first scripts asked the cross-encoder for its top 8 only and left the rest of the candidates in
search order, which understated every arm slightly. The table below is the rerun with the cross-encoder ranking all candidates.

| arm | gold paper among the candidates (missed / found) | gold paper in the top 8: all | missed (29) | found (20) |
|---|---|---|---|---|
| plain, top 64 candidates (today's default) | 0.76 / 1.00 | 0.84 | 0.72 | 1.00 |
| plain, top 96 candidates | | 0.82 | 0.69 | 1.00 |
| each passage scored by the better of passage and summary, top 64 | | 0.71 | 0.52 | 1.00 |
| same, summary also shown to the cross-encoder | | 0.71 | 0.52 | 1.00 |
| plain top 64 plus up to 32 passages found only through summaries | 0.83 / 1.00 | 0.80 | 0.66 | 1.00 |
| plain top 64, cross-encoder, then the answer model scores the best passage of the top 20 papers (0 to 3) and the 8 highest are kept | gold in top 20: 0.76 / 1.00 | 0.80 | 0.66 | 1.00 |

Reading: summaries help the first stage. The gold paper's median rank among papers on the missed questions moves from 10 to 7,
and adding summary-found passages puts the gold paper among the candidates more often (0.76 to 0.83). But every arm that
lengthens or changes the candidate list ends lower in the top 8, plain 96 included: the papers newly pulled in are weak matches
the cross-encoder does not lift, while the extra candidates push out others. Today's cross-encoder already keeps the gold paper
in the top 8 in 41 of the 42 questions where it is in the top 20 papers, so re-scoring has almost no room on this pool. Having the
answer model re-score (the compressed model, 11 s per question, no parse failures) changed two questions, both for the worse: it
scored the gold paper's best-ranked passage 0. The remaining loss is the 7 missed questions whose gold paper never reaches the
candidates by any route tested. Option 2 is **not adopted**, the full-pool summary run is not planned, and answer-model
re-scoring is not adopted. Scripts and per-question rows: scratchpad `summary_eval_full.py`, `summary_eval_union_full.py`,
`llm_rescore_eval.py` (ids and numbers only).

## 2026-11-21, 14:28 to 14:40 UTC: job 030b114b; shorter pieces and blended ranking, same fair pool

Shorter pieces: each passage split at sentence ends into pieces of about 350 characters (7,462 pieces from 2,476 passages, mean
258 characters; passages already short stay whole), embedded with the small embedder (vectors under `data/vectors/`). A passage is
scored by its best piece, or by the better of its best piece and itself; the cross-encoder ranks all 64 candidates.

| arm | gold paper among 64 candidates | median paper rank, missed | top 8: all | missed (29) | found (20) |
|---|---|---|---|---|---|
| whole passages (default) | 0.86 | 10 | 0.84 | 0.72 | 1.00 |
| best piece decides, cross-encoder on the passage | 0.92 | 5 | 0.80 | 0.66 | 1.00 |
| best piece decides, cross-encoder on the piece | 0.92 | 5 | 0.78 | 0.62 | 1.00 |
| better of piece and passage, cross-encoder on the passage | 0.92 | 5 | 0.82 | 0.69 | 1.00 |
| better of piece and passage, cross-encoder on the piece | 0.92 | 5 | 0.78 | 0.62 | 1.00 |

Blended ranking: the cross-encoder order mixed with the first-stage order by reciprocal-rank fusion (first-stage weight 0, half or
equal). Whole passages: 0.84, 0.80, 0.80. Better of piece and passage: 0.82, 0.82, 0.82.

Reading: shorter pieces give the largest first-stage gain of any test (gold paper among the candidates 0.86 to 0.92, median
paper rank on missed questions halved), but the final top 8 does not improve under any re-scoring, and blending the first-stage
order back in does not help. Five questions change between arms, within the noise of 29 questions. Across the summaries,
answer-model re-scoring, longer candidate lists, shorter pieces and blending, nothing beats the default on this pool. Not adopted.
Several of the questions still missed are generic enough that many papers answer them ("What is the term commonly used to describe
user characteristics...", "How did the system implemented by the authors intervene..."); the benchmark does not record the
paragraph each question was written from. Scripts and rows: scratchpad `pieces_eval.py`, `blend_eval.py`.

## 2026-11-21, 14:48 to 15:13 UTC: job 030b114b; search, read, then targeted follow-up questions (paragraph sets)

Approved by the user as the next step for paragraph-level questions. Per question: the default search (small embedder, top 64,
cross-encoder, one passage per paper, top 12); the 32-billion-parameter model reads the question and 350-character excerpts with
paper titles and writes 3 to 5 follow-up questions, each naming one specific concept, method, measure or finding (no category
questions, no paper or author names); each follow-up searched the same way (top 4); merged to 12 (first 6 of the first pass,
follow-up results round-robin, rest of the first pass). Ceiling arm: follow-ups written from the reference answer. Script:
scratchpad `followup_eval.py`; follow-up questions in git-ignored `work/followup-questions.json`; 5 follow-ups per question, none
missing.

| set | paper recall in 12: first pass | with follow-ups | ceiling | without the 12 limit: follow-ups | ceiling |
|---|---|---|---|---|---|
| Walling, 26 | 0.70 | 0.73 | 0.71 | 0.78 | 0.77 |
| Yanez, 44 | 0.57 | 0.55 | 0.69 | 0.69 | 0.76 |

The follow-ups are specific (for "what factors influence how users experience visualizations": visual working memory, perceptual
speed, spatial ability, locus of control), unlike the category paraphrases of the earlier facets strategy, except on "list of
domains" questions. They reach new gold papers: 6 of 55 on Walling and 9 of 69 on Yanez that the first 12 lacked. But they also
bring 102 and 266 new non-gold papers, and within 12 slots the new gold papers displace about as many first-pass gold papers
(keeping 6, 8 or 10 first-pass papers before the follow-ups gives 0.70 to 0.73 and 0.55 to 0.57). Reading: targeted questions
find the missing papers; the limit is choosing which candidates to keep. The ceiling on Yanez (0.69 in 12) shows what better
follow-ups plus the same merge would reach. Next, proposed to the user: judge each first-pass paper useful or not, dig into the
useful ones and search only for new papers in place of the rest.

## 2026-11-21, 15:20 to 15:30 UTC: job 030b114b; judge the first search, dig into useful papers, replace the rest (A/B)

Per question: the default first search (top 12, one passage per paper); the 32-billion-parameter model judges each paper from its
350-character excerpt and title as useful / partly / not (told to be strict), says what is still missing and writes 3 to 5
specific follow-ups aimed at it. Kept = "yes"; for each kept paper the cross-encoder pulls 2 more passages from that paper (A).
Follow-ups search for papers not in the first 12 (B); the new papers fill the dropped slots, "partly" papers refill first if the
second round runs short. Measured per gold paper as the user defined it. Script: scratchpad `ab_eval.py`; judgments in git-ignored
`work/ab-judgments.json`. 4 questions failed three times on server errors and are left out (Walling 23 of 26, Yanez 43 of 44);
5 judging replies were unusable and kept everything.

| step | Walling (23 questions, 48 gold papers) | Yanez (43 questions, 67 gold papers) |
|---|---|---|
| 1. gold paper in the first 12 | 29 (recall 0.72) | 31 (recall 0.58) |
| 2. judged useful and kept / wrongly dropped | 19 / 11 | 23 / 8 |
| non-gold papers dropped | 111 of 206 (54%) | 220 of 485 (45%) |
| extra passages from kept papers (from gold papers) | 232 (38) | 576 (46) |
| 3. gold missing after the first search | 19 | 36 |
| found by the second round at all / within the freed slots | 8 / 5 | 11 / 6 |
| 4. recall after the second round | **0.60** (first 0.72) | **0.52** (first 0.58) |

Reading: judging from one excerpt barely separates gold from non-gold papers (it drops about a third of gold papers against about
half of the others), so replacement loses more gold papers (19) than the second round brings in (11). The second round finds
fewer than half of the missing gold papers even without the slot limit. Not adopted in this form. What did work: targeted
follow-ups that only add papers (no 12 limit) reached 0.78 and 0.69 in the previous section.

## 2026-11-21, 16:38 to 17:55 UTC: job 1a3ec019; section context for judging, then answers from the extended context

**Judging with section context** (scratchpad `ab_section_eval.py`, `ab_section_fill.py`): same A/B procedure as above, but the
judge sees each paper's two-sentence card summary and the matched passage with two passages on each side (about 2,000 to 3,200
characters; real section headings are recoverable in only 15 of 165 papers). 13 questions failed under four-way parallel load and
were rerun two at a time; Walling 24 of 26, Yanez 44 of 44.

| step | Walling (24 questions, 51 gold papers) | Yanez (44 questions, 69 gold papers) |
|---|---|---|
| gold in the first 12 | 31 (recall 0.68) | 31 (recall 0.57) |
| kept / wrongly dropped | 26 / 5 | 30 / 1 |
| non-gold dropped | 138 of 215 | 166 of 497 |
| missing after the first search; found by the second round / within freed slots | 20; 8 / 5 | 38; 17 / 3 |
| recall after the second round (12-paper limit) | 0.72 | 0.61 |

With more context the judge almost never drops a gold paper (6 in 113, against 19 in 113 with 350-character excerpts), and
recall rises instead of falling. On Yanez the judge keeps about 8 of 12 papers, so few slots open.

**Answers from the extended context** (scratchpad `answer_followup.py`, user-approved): papers judged useful (or all 12 when none
is), up to 8 new papers from the follow-ups (no 12-paper limit), one passage per paper first and then up to 2 more passages per
kept paper while the context fits the 24,000-character limit. Same 32-billion-parameter model and default answer prompt; judged on
Tejas. Results `groundwater-subsidence-vista-Qwen_Qwen3-32B-20261121T173214Z.json` (Yanez) and `...-20261121T174601Z.json`
(Walling), judge files `judge-...-20261121T1732*`/`T1746*`.

| set | paper recall: default / extended | passages per answer | agrees / partial / disagrees | agreement | default runs, same questions |
|---|---|---|---|---|---|
| Walling, 26 | 0.68 / **0.75** | 22.5 | 9 / 17 / 0 | **0.67** | 0.60 and 0.64 (5 better, 2 to 3 worse) |
| Yanez, 44 | 0.57 / **0.71** | 26.3 | 22 / 15 / 6 (1 abstained) | **0.69** | 0.66 and 0.67 (6 to 7 better, 6 to 7 worse) |

Reading: the largest paper-recall gain on the paragraph sets so far (+0.07 and +0.14). Agreement is at the top of the 0.59 to
0.69 range every arm has landed in, but on Yanez the per-question change (6 to 7 better, 6 to 7 worse) is exactly what two default
runs show against each other, so it is noise; on Walling 5 better against 2 to 3 worse is suggestive, not established. Partial
verdicts citing a missing item: 21 of 32 (extended) against 24 of 48 (two default runs). The earlier finding stands: the
paragraph references are the review's own synthesis, so recall gains show up only weakly in agreement. Not yet in the code; the
pipeline costs about 1 judging call, 5 follow-up searches and up to 12 within-paper re-scorings per question.

## 2026-11-21, 23:01 to 23:55 UTC: job d98c3e61; the extended search on the single-paper (sentence) questions

Same pipeline as the 16:38 to 17:55 section (judge each paper from its section and card summary, two more passages per kept
paper, up to 8 new papers from follow-up questions), started from the top 8 with one passage per paper so the first search
matches the default sentence run (`...-20261120T154610Z`). Results `...-20261121T234640Z.json`, judge
`judge-...-20261121T234640Z-*.json`; 84 questions, 79 answered (4 abstained, 1 cited a passage it was not given), 20 passages per
answer on average (17.6 on single-paper questions: 3.3 kept papers, 7.8 added).

| run | right paper found (68 single-paper questions) | agreement, all | single-paper | right paper found | right paper missed | multi-paper (recall) |
|---|---|---|---|---|---|---|
| default, one passage per paper (`154610Z`) | 48 (0.71) | 0.71 | 0.75 | 0.84 (44) | 0.50 (17) | 0.56 (0.18) |
| fused 128 pool (`163213Z`) | 49 (0.72) | 0.70 | 0.72 | 0.81 (47) | 0.47 (17) | 0.63 (0.17) |
| question rewrite (`171745Z`) | 48 (0.71) | 0.67 | 0.70 | 0.77 (45) | 0.53 (17) | 0.56 (0.25) |
| **extended search** (`234640Z`) | **54 (0.79)** | 0.73 | 0.75 | 0.82 (53) | 0.40 (10) | 0.63 (0.29) |

Reading: the extended search finds the right paper on 6 more single-paper questions and loses none, and multi-paper recall rises
from 0.18 to 0.29. Agreement does not follow: single-paper agreement stays at 0.75. Of the 6 newly found questions, 3 already
agreed without the paper, 1 improved, 1 got worse, 1 stayed wrong. Where both runs found the paper (43 questions), agreement is
0.84 against 0.83 (5 better, 7 worse): the larger context (about 18 passages against 8) neither helps nor clearly hurts. Question
by question the extended run moves 13 up and 13 down against the default, more churn than the fused pool (7 up, 8 down). Not
adopted as the default; the search gain is real, the answer gain is not shown.

**Split variant, same job, 00:05 to 00:45 UTC** (`...-20261122T003908Z.json`, judge `judge-...-20261122T003908Z-*.json`): the same
extended search picks the papers, but the answer model gets one passage per kept or new paper (11.4 passages on single-paper
questions against 17.6), to test whether the extra passages cancel the recall gain. Right paper found 54 of 68 again (none lost
against the default). Agreement 0.68 overall, 0.73 single-paper, 0.81 where found, 0.33 where missed, multi-paper 0.50; 7
abstained, 1 cited a passage it was not given. Against the default 7 up and 13 down; against the 20-passage run 8 up and 14 down.
The 6 newly found questions keep the default's verdicts exactly (3 agree, 1 partial, 2 disagree). Reading: context size is not
what cancels the recall gain. The questions the extended search newly recovers were either already answered correctly without
their paper or stay wrong with it, so on single-paper questions recall beyond 0.71 does not move agreement. Not adopted.

**Why found-but-wrong single-paper answers stay wrong (read 2026-11-22, no model calls).** The 12 single-paper questions whose
right paper was found in at least two of the three runs above (`154610Z`, `234640Z`, `003908Z`) but that fell short of agreement
in at least two. For each, the gold paper's passages were searched for the reference answer's key fact, and the passages handed to
the answer model were checked against them (scratchpad `stuck_check.py`; ids only here):

| cause | questions | what happened |
|---|---|---|
| right paper, wrong passage | y2-053-1, y2-060-1, y2-075-1, y2-103-2, y2-166-1, (y2-105-1) | the fact sits in one methods or results passage (e.g. "backward stepwise linear regression", 1 of 106 passages; "mixed effect model", 1 of 102; clustering on season and time of connection) that never reached the model in any run, including after the two extra within-paper passages; y2-105-1 got it only in the 20-passage run |
| passage given, answer drifts | y2-094-2, y2-117-1, y2-053-2 | the fact was in context; the answer mixed in claims from other papers (opposing locus-of-control findings, responsive-visualization papers) or dropped the definition in the larger-context runs (y2-117-1 agreed with 8 passages, partial with 18 and 11) |
| judge miss | y2-102-1 | the default answer states the reference finding almost word for word (colored boxes vs radar graph by perceptual speed) and was still marked partial |
| reference not from the paper | y2-015-1 | the paper's own text gives 2008 to 2020 (expanded to earlier work); the reference's 1987 to 2020 comes from the review's sentence, so the model's answer follows the paper |
| unclear | y2-102-2 | perceptual-speed passages given; the "combination is most accurate" result passage was not identified |

Reading: half of the stuck questions fail at the passage level, not the paper level. The paper is found, but the specific methods
or results detail is in a passage that neither the first search nor the within-paper re-scoring ranks near the top, because the
question's words (e.g. "learning curves") are not in that passage. Paper recall is therefore the wrong target past about 0.7 on
single-paper questions; the next measure is whether the passage holding the fact reaches the model.

## 2026-11-22: which passage holds the fact (passage-level gold for single-paper questions, marked on Tejas)

User decision (2026-11-22): Tejas is a TACC system and may see passages; it was kept out only to save calls and tokens. For each
of the 68 single-paper Yanez sentence questions, a local word-overlap shortlist of the 10 best-matching passages of the right paper
(the shortlist held the key fact for all 10 questions checked by hand above) went to gpt-oss-120b on Tejas with the question and
reference answer, one call each (about 2,000 tokens of passages per call): which passages state the reference's facts, which
support it in part, and which facts no passage states. Scratchpad `mark_passages.py`; ids only in
`work/passage-marks-dss-layer-answers-yanez-sentences.json` (draft, not yet reviewed). 65 of 68 marked (3 failed after retries);
60 have at least one passage stating the fact (2.3 on average), 5 only partly, none with nothing.

On the 60, against the five sentence runs (`scratchpad passage_recall.py`):

| run | right paper found | fact passage given to the model | agreement: fact given | paper found, fact not given | paper missed |
|---|---|---|---|---|---|
| default, 8 passages (`154610Z`) | 45 | 29 | 0.87 (27) | 0.75 (14) | 0.54 (13) |
| fused 128 pool (`163213Z`) | 45 | 29 | 0.86 (28) | 0.73 (15) | 0.50 (14) |
| question rewrite (`171745Z`) | 45 | 30 | 0.82 (28) | 0.61 (14) | 0.58 (13) |
| extended, ~18 passages (`234640Z`) | 50 | **40** | 0.90 (39) | 0.50 (10) | 0.50 (7) |
| extended, one per paper (`003908Z`) | 50 | 30 | 0.89 (28) | 0.65 (17) | 0.42 (6) |

Reading: whether the fact's passage reaches the model separates the verdicts far more sharply than whether the paper does (about
0.87 to 0.90 with it, 0.5 to 0.75 without). The default gives it on only 29 of 60. The extended search with its two extra
within-paper passages raises that to 40 and loses none; of the 11 newly given, 2 move from abstained to agrees, 1 from disagrees
to agrees, 6 already agreed, 2 get worse. The averages used so far leave abstentions out, which hides part of that: counting no
answer as 0, single-paper agreement is 0.67 default, 0.68 fused, 0.65 rewrite, 0.70 extended (~18), 0.62 extended one per paper.
So the extended search's extra passages do carry the fact more often; the answer gain is small (+0.03) because most newly covered
questions were already answered right from neighbouring text. Target from here: fact-passage recall (29 -> 40 of 60), with
abstentions scored.

## 2026-11-22, 13:30 to 13:36 UTC: job ad3d5668; picking the right passage inside the right paper

Gold: the Tejas-marked fact passages above (60 single-paper Yanez questions, 2.3 per question). Each right paper's passages ranked
by each strategy (scratchpad `within_paper_eval.py`; papers over 128 passages re-scored in chunks; the model-written paragraphs
are in git-ignored `work/within-paper-detail-queries.json`). A: right paper given, a fact passage among the top n. B: end to end,
the default first search (`...-20261120T154610Z`, right paper found 45 of 60, its passage states the fact on 29) plus the next m
passages of the right paper.

| ranking inside the paper | top 1 | top 2 | top 3 | top 5 | B: +1 | +2 | +4 |
|---|---|---|---|---|---|---|---|
| re-scorer with the question (the current extra-passage step) | 0.65 | 0.82 | 0.88 | 0.93 | 37 | 40 | **43** |
| word overlap with the question (biased: the marking shortlist was word overlap) | 0.43 | 0.65 | 0.75 | 0.83 | 38 | 40 | 40 |
| fusion of the two | 0.55 | 0.87 | 0.90 | 0.93 | 38 | 40 | 42 |
| re-scorer with a model-written answer paragraph | 0.38 | 0.48 | 0.55 | 0.63 | 35 | 36 | 36 |
| re-scorer with question plus that paragraph | 0.30 | 0.35 | 0.48 | 0.50 | 32 | 33 | 36 |
| fusion re-scorer question + answer paragraph | 0.55 | 0.75 | 0.75 | 0.85 | 37 | 38 | 42 |
| passages next to the first-found one | 0.64 | 0.64 | 0.67 | 0.69 | 29 | 30 | 31 |

Reading: inside the right paper the existing re-scorer with the plain question already ranks a fact passage first on 0.65, in the
top 3 on 0.88 and in the top 5 on 0.93. Model-written answer paragraphs make it worse (the invented specifics pull toward the
wrong passages), and neighbouring passages barely help (facts are rarely next to the matched passage). End to end, four extra
re-scored passages from the right paper reach 43 of the 45 questions whose paper is found. So passage choice inside a found paper
is close to solved by going deeper (top 5 rather than top 3 per paper); the remaining loss is the 15 questions whose paper the
first search misses, where the extended search's follow-ups found 5 more.

## 2026-11-22, 13:45 to 14:25 UTC: job ad3d5668; the extended search with 4 extra passages per kept paper

Same pipeline as `...-20261121T234640Z` (top 8, judge each paper from its section, follow-ups add up to 8 new papers), with 4
extra passages per kept paper instead of 2, re-scored over every passage of the paper (the earlier step saw only the first 128)
and added one per paper in turn so the 24,000-character limit trims evenly. Results `...-20261122T141913Z.json`, judge
`judge-...-20261122T141913Z-*.json`; 84 questions, 80 answered, 24.1 passages per answer. Agreement here counts no answer as 0;
fact passage = a Tejas-marked passage stating the reference's fact reached the model (60 single-paper questions).

| run | right paper | fact passage given | agreement, all | single-paper | fact given | fact not given | no answer | passages |
|---|---|---|---|---|---|---|---|---|
| default (`154610Z`) | 45 | 29 | 0.65 | 0.67 | 0.81 | 0.56 | 7 | 8 |
| extended, 2 extra (`234640Z`) | 50 | 40 | 0.68 | 0.70 | 0.88 | 0.42 | 6 | 20 |
| extended, one per paper (`003908Z`) | 50 | 30 | 0.60 | 0.62 | 0.83 | 0.45 | 10 | 12 |
| **extended, 4 extra (`141913Z`)** | 49 | **43** | **0.72** | **0.74** | 0.85 | 0.56 | 6 | 24 |

Question by question against the default (no answer = 0): 12 better, 7 worse; two default runs differ by about 7 up and 8 down.
Reading: fact-passage recall rises from 29 to 43 of 60 and agreement follows it, +0.07 overall and on single-paper questions, the
largest gain of any variant so far and above the run-to-run spread, though from one run. Candidate for the default path, pending
a repeat and the paragraph sets.

**Repeat and paragraph sets, same job, 14:24 to 15:37 UTC.** Repeat of the 4-extra run on the sentence set
(`...-20261122T150013Z`, judge `...-150013Z-*`): right paper 47 of 60, fact passage 43 of 60 again, agreement (no answer = 0) 0.67
overall and 0.70 single-paper (run 1: 0.72 and 0.74); against the default 10 better and 8 worse; run 1 against the repeat 2
better and 6 worse. Over the two runs the gain over the default is about +0.04 overall and +0.05 single-paper (0.695 / 0.72 against
0.65 / 0.67), and the run-to-run spread of the same pipeline is about 0.05, so run 1's +0.07 was partly luck. Fact-passage recall is
stable at 43 of 60; agreement where the fact passage was given varies between runs (0.85 and 0.79), which is answer and judge
noise.

The job hit its two-hour limit at about 15:18 during the paragraph run: 31 of 44 Yanez paragraph questions finished
(`...-20261122T152256Z`, judge `...-152256Z-*`; two of them failed with endpoint errors as the job ended), Walling none. On the 29
cleanly finished questions, agreement (no answer = 0): default runs 0.59 and 0.59, extended 2 extra 0.67, extended 4 extra 0.67;
paper recall 0.55 to 0.59 default against 0.75. Not a full set; Walling paragraphs still to run.

## 2026-11-22, 15:41 to 17:22 UTC: job ef4ec041; paragraph sets finished, and a third default run

Extended search with 4 extra passages per kept paper (first search top 12, as the earlier paragraph runs of the extended search):
the 15 Yanez paragraph questions missing or cut by the end of job ad3d5668 (`...-20261122T160151Z`) merged with the 29 clean ones
from `...-152256Z`; all 26 Walling (`...-161729Z`). A third default run, top 8 with one passage per paper as before, on both sets
(Walling `...-163425Z`, Yanez `...-165037Z`; a first attempt ran under the vector-borne-disease domain because `DSS_DOMAIN` was
unset and was stopped: `vector-borne-disease-...-161732Z.json` is not comparable). All judged on Tejas (`judge-...-<stem>-*`).
Agreement counts no answer as 0 (answered-only in brackets):

| run | Walling (26) | paper recall | Yanez (44) | paper recall |
|---|---|---|---|---|
| default 1 (`133231Z` / `134857Z`) | 0.56 (0.60) | 0.59 | 0.64 (0.67) | 0.52 |
| default 2 (`134447Z` / `140134Z`) | 0.63 (0.63) | 0.62 | 0.62 (0.65) | 0.54 |
| default 3 (`163425Z` / `165037Z`) | 0.60 (0.65) | 0.59 | 0.62 (0.65) | 0.52 |
| extended, 2 extra (`174601Z` / `173214Z`) | 0.67 (0.67) | 0.75 | 0.67 (0.69) | 0.71 |
| extended, 4 extra (`161729Z` / `152256Z`+`160151Z`) | 0.62 (0.64) | 0.67 | 0.70 (0.76) | 0.70 |

Question by question, extended 4 extra against default 1 / default 2: Walling 6 better 3 worse / 5 and 5; Yanez 12 and 8 / 12 and
6. Default runs against each other: Walling 3 and 1, 2 and 0, 2 and 2; Yanez 7 and 8, 2 and 5, 5 and 7.

Reading across all three benchmarks (agreement with no answer = 0): mean of the default runs against mean of the extended runs is
0.65 against 0.69 on the sentence set, 0.60 against 0.645 on Walling paragraphs and 0.63 against 0.685 on Yanez paragraphs: about
+0.05 everywhere, with every extended run at or above every default run except one Walling pair (0.62 against 0.63). The
same-pipeline spread is about 0.05, so no single run shows it, but the direction is consistent over seven extended and seven
default runs. 2 and 4 extra passages per kept paper are indistinguishable on paragraphs; 4 gives more fact passages on the
sentence set (43 against 40 of 60). Recommended as the default search path.

## 2026-11-22: search models on a processor (search-models image, Linux in Docker on an Apple-silicon laptop)

Image `Dockerfile.search-models` with processor-only PyTorch 2.15.0 and sentence-transformers 6.3.0 (user-approved), models
built in (5.0 GB). Public text only for the speed test (built-in corpora, passages cut to 1,200 characters):

| work | 2 cores | 4 cores | 16 cores |
|---|---|---|---|
| embed one question (Qwen3-Embedding-0.6B) | 0.64 s | 0.30 s | 0.15 s |
| re-score 64 passages (bge-reranker-v2-m3) | 94 s | 38 s | 12 s |
| re-score about 750 passages (one in-depth question) | 19 min | 7.3 min | 2.4 min |
| embed 32 passages | 7.4 min | 3.7 min | 68 s |
| peak memory | 3.4 GB | 3.4 GB | 3.5 GB |

Re-scorer options on the 60 Yanez single-paper questions with Tejas-marked fact passages (16 cores; cached question and
passage vectors from the earlier Vista runs; scratchpad `eval_rescorers.py`, ids and numbers only). "Inside the paper": a fact
passage among the re-scorer's top 1 / 3 / 5 of the right paper's passages. "With 4 extra": first search plus 4 re-scored
passages of the right paper.

| re-scorer | passages per second | right paper found | fact passage, first search | inside the paper 1 / 3 / 5 | fact passage, with 4 extra |
|---|---|---|---|---|---|
| bge-reranker-v2-m3, full (568M parameters) | 7.3 | 45 | 29 | 0.67 / 0.88 / 0.93 | 43 |
| the same, 8-bit (PyTorch dynamic quantization of linear layers) | 8.2 | 46 | 32 | 0.65 / 0.88 / 0.93 | 44 |
| cross-encoder/ms-marco-MiniLM-L-6-v2 (23M) | 173 | 46 | 31 | 0.62 / 0.80 / 0.88 | 42 |
| (earlier, full re-scorer on the Vista GPU) | | 45 | 29 | 0.65 / 0.88 / 0.93 | 43 |

Reading: the full re-scorer on a processor reproduces the Vista numbers. 8-bit loses nothing but gains only about 12% speed
here (the Arm quantized kernels); on an x86 pod it is usually faster and should be re-measured there. The small re-scorer is
about 24 times faster (a plain question's 64 passages in about 0.4 s, an in-depth question's ~750 in about 4 s) and loses a
little inside the paper (top 3: 0.80 against 0.88) but reaches the fact passage end to end on 42 of 60 against 43. Answer
agreement with the small re-scorer is not yet measured.

## 2026-11-22, 23:00 to 23:30 UTC: the service's path end to end, without Vista (phase 0 a and b together)

Search on a processor in the search-models image (16 cores): the small re-scorer cross-encoder/ms-marco-MiniLM-L-6-v2, the
small embedder with question and passage vectors from the cache of the earlier Vista runs. Answers and in-depth paper judging
on Tejas (`Qwen3-32B`, Tejas's name for the model; `Qwen/Qwen3-32B` is rejected there). Judge gpt-oss-120b on Tejas. 84 Yanez
single-paper questions, plain (`...-tejas-Qwen3-32B-20261122T230143Z`, 341 s, about 4 s a question) and in-depth
(`...-20261122T232427Z`, 1,363 s, about 16 s a question), one question at a time (three at once stalled the container's shared
models). About 420 Tejas calls. Agreement counts no answer as 0.

| run | right paper (of 60) | fact passage given (of 60) | agreement, all | single-paper | fact given | no answer |
|---|---|---|---|---|---|---|
| default on Vista, full re-scorer (`154610Z`) | 45 | 29 | 0.65 | 0.67 | 0.81 | 7 |
| in-depth on Vista, runs 1 and 2 (`141913Z`, `150013Z`) | 49 / 47 | 43 / 43 | 0.72 / 0.67 | 0.74 / 0.70 | 0.85 / 0.79 | 6 / 5 |
| **plain, Tejas + small re-scorer** | 46 | 31 | **0.67** | 0.69 | 0.81 | 5 |
| **in-depth, Tejas + small re-scorer** | 51 | 41 | **0.70** | 0.71 | 0.80 | 3 |

Question by question: plain on this path against the Vista default 8 better and 7 worse; in-depth against plain on this path 11
better and 6 worse; in-depth against Vista in-depth run 2, 14 better and 10 worse. Reading: the deployable path (answers on
Tejas, search on a processor with the small re-scorer) matches the Vista-measured numbers within run-to-run spread (plain 0.67
against 0.65, in-depth 0.70 against 0.67 to 0.72), which passes the spec's phase 0 criterion (within 0.03), and in-depth still
leads plain by about the same margin (+0.03 here). Plain needs no GPU at question time and answers in seconds.


## 2026-11-30: the service stack end to end, locally (branch `deploy-prep`)

`compose.service.yaml` on this laptop: database on MINT's `postgres-pgvector` image (migrations and grants applied), the
search-models container (small embedder, small re-scorer), the query service with real Tapis sign-in on `portals`, answers
from Tejas (`Qwen3-32B`). Project `gw-team` with domains `gw` (groundwater, dss and edss layers, 15,529 passages) and `vbd`;
a second project `other-team` the signed-in user does not belong to.

| check | result |
|---|---|
| no token / bad token on `/domains` | 401 / 401 |
| signed-in user sees own project's domains | `gw`, `vbd` only |
| non-member on another project's domain (5 GET routes and ask) | 404 on all |
| question text or token in the query service logs | 0 lines |
| plain question, `gw` (vectors seeded) | answered in 5.1 s, 3 claims, 8 citations |
| in-depth question, `gw` (vectors seeded) | answered in 15.3 s, 5 claims, 23 citations (target: at most 30 s) |
| first question on `gw` without seeded vectors | timed out after 10 min (whole corpus embedded on the processor) |
| query service memory with `gw`'s vector cache | killed at 1 GB while loading; ~800 MB steady with a higher limit |

Seeding: 15,528 of 15,529 passage vectors copied from the Vista cache `vista-Qwen-Qwen3-Embedding-0.6B.json` (same model the
phase 0 test used for passages). One question each, not a benchmark run.


## 2026-11-30: first deployment on Tapis Pods (`portals`)

Pods `dsskagdb` (MINT `postgres-pgvector:sha-1d23b2c`), `dsskagsearch` and `dsskagapi` (images `sha-4954863`), created with
`deploy/tapis/register_pods.py --pods db search api --apply`. Roles, migrations and grants applied from the laptop through
`dsskagdb.pods.portals.tapis.io:443`. Loaded: project `gw-team`, synthetic domain `vbd` (5 passages); no layer with paper text.

| check (live, `https://dsskagapi.pods.portals.tapis.io`) | result |
|---|---|
| `/health` | 200 |
| no token / bad token | 401 / 401 |
| signed-in user's projects and domains | `gw-team` admin; `vbd` only |
| non-member on another project's domain (5 GET routes and ask) | 404 on all (test project deleted afterwards) |
| search pod without / with a wrong shared secret | 401 / 401 |
| question text or token in api and search pod logs | 0 |
| plain question, first after search pod start | answered, 53.8 s (models loading) |
| in-depth question | answered, 33.5 s (target 30 s; mostly Tejas judging) |
| plain question, warm | answered, 4.4 s |


## 2026-11-30: the `dss-viz` domain live (DSS presentation and visualization)

Layer `dss` (Yanez review and its cited papers: 10,048 passages, 117 papers) imported into project `gw-team` only (not
shared; user approved storing processed paper text). Domain `dss-viz` created through `POST /domains` with layers `["dss"]`;
its passage vectors seeded from the Vista cache (10,048 of 10,048) and uploaded to `dsskagvectors` (229 MB, 11.6 s). Images
`sha-00e5e33`. One question each, not a benchmark run.

| question | mode | result |
|---|---|---|
| How should a decision support system display uncertainty to stakeholders? | plain, first after start | answered, 47.7 s, 4 claims, 8 papers cited |
| the same | in depth | answered, 112.8 s, 5 claims, 18 citations from 10 papers |
| What makes stakeholders trust a decision support tool? | plain | answered, 21.0 s, 5 claims, 8 papers |
| vbd: How does climate affect mosquito habitat suitability? | plain | answered, 5.7 s, 4 citations |

Found: a domain whose `domain.json` declares no `layers` loads every layer visible to its project, so importing `dss` into
`gw-team` silently attached it to `vbd` (10,053 passages, refused as not prepared). Fixed for `vbd` by declaring `layers: []`.
Before this fix, an unprepared domain embedded its whole corpus inside the question and jammed the search-models pod for all
domains; it is now refused at once (`index_not_ready`).


## 2026-11-30: first FlexServ run of the decomposition test (job 0de0f481, partial)

Job 0de0f481 (FlexServ-1.4.0, 2 h): the default Qwen3.5-0.8B and the 0.6B embedder unloaded, bge-reranker-v2-m3 and the
0.6B embedder loaded, Qwen/Qwen3-32B loaded last (first request 502 at the 300 s gateway timeout, listed about 10 min after
the request). `scripts/eval_decomposition.py --review yanez --generator vista --search vista`, judge gpt-oss-120b on Tejas.
Results `experiments/results/decomposition-yanez-20261130T222023Z.json` and `...T231637Z.json` (ids and scores only).

Coverage (judge verdicts against the reviewed reference answers of each research question's linked paragraph questions;
repetition 1 only):

| | y1 | y2 | y3 | y4 | y5 | y6 | y7 |
|---|---|---|---|---|---|---|---|
| plain | 0.60 | 0.21 | 0.32 | 0.50 | 0.38 | 0.38 | 0.00 |
| in depth | failed (uncited text) | 0.21 | 0.43 | 0.50 | 0.38 | 0.63 | 0.00 |
| decompose | failed | 0.00 | failed | 0.50 | failed | failed | not run |
| plan alignment | 0.83 | 0.00 | 0.38 | 0.67 | 0.67 | 1.00 | |

Gold-paper recall where decompose answered: y2 0.21 (plain 0.14), y4 0.22 (plain 0.11).

What went wrong, and the fixes (commit ad23b23 and after):
- 4 of 6 composed answers failed as unparseable: Qwen3-32B wrote the requested blank-line paragraph breaks as raw line breaks
  inside the JSON string. `parse_synthesis` now accepts them (json strict=False), which also protects the service.
- The run stopped twice on the client's request allowance (600 per client instance, answers, embeds, reranks and retries all
  count). One decomposed question exhausted it in the rerun, far more than the ~47 requests expected; the cause (retries on
  long 32B replies or uncached passage embeddings) is not known. The script now makes a fresh client per question and records
  each answer's request count (`vista_requests`).
- Decomposed answers took 4.5 to 7 min each; parts are now answered side by side (`--workers 5`).

Reading: one repetition, with most decomposed answers failed, says nothing yet about the adoption rule. In depth matched or
beat plain on every question it answered. The decomposition plans matched the review's own sub-questions well on 4 of 6.


## 2026-12-01: decomposition test, both repetitions (jobs 0de0f481 and 7eb53838)

Job 7eb53838 (models swapped as before; all three answering). Decompose repetition 1 with the axis planner, parts answered
side by side, a fresh client per question (results `...20261201T014649Z.json`), then repetition 2 of all three arms
(`...20261201T021036Z.json`); plain and in-depth repetition 1 from job 0de0f481 (`...20261130T222023Z.json`). Judge
gpt-oss-120b on Tejas; 7 Yanez research questions.

| arm | answered | coverage when answered | coverage, failures as 0 | gold recall | time per answer |
|---|---|---|---|---|---|
| plain | 14 / 14 | 0.35 | 0.35 | 0.08 | 40 s |
| in depth | 13 / 14 | 0.37 | 0.35 | 0.08 | 73 s |
| decompose | 9 / 14 | 0.36 | 0.23 | 0.09 when answered | 181 s |

Per question, coverage repetition 1 / 2 (F failed):

| | y1 | y2 | y3 | y4 | y5 | y6 | y7 |
|---|---|---|---|---|---|---|---|
| plain | .60/.60 | .21/.21 | .32/.36 | .50/.50 | .38/.38 | .38/.50 | 0/0 |
| in depth | F/.70 | .21/.21 | .43/.43 | .50/.25 | .38/.50 | .63/.63 | 0/0 |
| decompose | F/F | .42/.29 | F/.32 | .75/.75 | F/.25 | F/.50 | 0/0 |

On the 9 question-repetitions where decompose answered: +0.07 coverage over plain and +0.06 over in depth on the same cell,
carried by y2 and y4 (worse on y3 and y5, equal on y6 and y7). y7 has one linked paragraph question and scores 0 everywhere.
Vista requests per decomposed question 27 to 47 (the earlier exhaustion did not recur).

All five decompose failures were `compose_unparseable`: the saved reply for y1 (repetition 2) is a valid answer longer than
6,000 characters, rejected by the 4,000-character written-answer limit and reported as unparseable. Fixed: an over-long
answer now fails with its own code (`too_long`); a composed answer may run to 9,000 characters; the compose prompt asks for
two to four sentences per part. Not adopted yet: the five failed cells need a rerun before decompose has a fair comparison.

### Decompose rerun with the length fix (job 7eb53838, 2026-12-01)

Decompose only, 2 repetitions × 7 Yanez questions, axis planner, parts in parallel (`decomposition-yanez-20261201T024902Z.json`).
Compared with the plain and in-depth runs above.

| arm | answered | coverage | gold recall | time per answer |
|---|---|---|---|---|
| plain | 15 / 15 | 0.36 | 0.08 | 40 s |
| in depth | 13 / 14 | 0.37 | 0.08 | 73 s |
| decompose | 14 / 14 | 0.31 | 0.14 | 143 s |

Per question, mean coverage (plain / in depth / decompose): y1 .57/.70/.30, y2 .21/.21/.32, y3 .34/.43/.20,
y4 .50/.38/.62, y5 .38/.44/.25, y6 .44/.62/.50, y7 0/0/0. Averaged per question, decompose is 0.03 below plain
(3 better, 3 worse) and 0.08 below in depth (2 better, 4 worse). Every decomposed answer succeeded (27 Vista requests each).
Gold-paper recall rises from 0.08 to 0.14: splitting the question reaches more of the review's own papers, but the
composed answer covers fewer of the reviewed points. Decision: decompose is not adopted; the gate was +0.05 over both.

### Planning from the paper summary cards (explorer spec, planning test on Walling, 2026-12-01)

Tejas planner and judge, 13 Walling research questions (tuning set), `plans-walling-20261201T125258Z.json`. `notes` reads the findings of 15
papers' summary cards; `retrieved` = the papers whose cards best match the question, `oracle` = the review's own cited
papers, `random` = 15 random papers. `axis_evidence` reran at the 3,000-token budget as a control.

| planner | readable | quality | parts on the question's axis | distinct | covers | parts citing a review paper | review papers given |
|---|---|---|---|---|---|---|---|
| axis (question only) | 13 / 13 | **0.75** | **0.95** | 0.38 | 0.90 | – | – |
| axis_evidence (passage lines) | 9 / 13 | 0.57 | 0.80 | 0.27 | 0.63 | – | – |
| notes, retrieved | 13 / 13 | 0.56 | 0.66 | 0.23 | 0.80 | 0.42 | 0.43 |
| notes, oracle | 13 / 13 | 0.61 | 0.72 | 0.43 | 0.67 | 0.94 | 1.00 |
| notes, random | 13 / 13 | 0.56 | 0.63 | 0.39 | 0.67 | 0.38 | 0.50 |

Reading: by the rule fixed in the spec before the run, the notes add nothing to the breakdown: retrieved papers plan no
better than random ones (quality 0.56 both; parts citing a review paper 0.42 against 0.38). Reading notes first pulls
parts off the question's axis (0.95 down to 0.63–0.72), even with the review's own papers, which is the failure the
review predicted: plans follow whatever papers they are shown. Cards keep plans readable (13 of 13) where passage lines
do not (4 of 13 unreadable again at 3,000 tokens, so the budget was not the cause). Per-question scores swing widely
(n=13, one judge pass); the gap on the axis is large enough to act on. Yanez (held out) not run: the decision rule
already applies and no prompt was tuned.

### Cards attached to each part (explorer spec, no generation calls, 2026-12-01)

`scripts/eval_attach.py`: for each part of the saved `axis` plans, the layer's paper summary cards ranked against the part
question as the explorer will (one embedding pass, one rerank call per part, deployed search-models pod); a hit when the
attached papers include one of the research question's cited papers. Random = the expected rate for the same number
of random papers.

| review | parts scored | 5 attached | random 5 | 15 attached | random 15 |
|---|---|---|---|---|---|
| Walling (`attach-walling-20261201T133314Z.json`, 13 plans) | 48 of 63 | **0.58** | 0.35 | **0.85** | 0.65 |
| Yanez (`attach-yanez-20261201T134911Z.json`, 5 plans) | 25 | 0.52 | 0.50 | 0.84 | 0.74 |

Reading: on Walling the attached cards clearly beat chance. On Yanez the test is weak: each research question cites up to
59 of the 116 papers, so random papers already hit half the time, and 5 attached cards barely beat that. 15 beat it by
0.10. Parts are scored against the whole research question's papers, not per part, which favours random. The attached
cards are therefore shown as "papers whose notes match this part", never as the evidence, as the spec says. Slow on the
pod (about 20 minutes for 88 parts) because each part re-embedded every card; the service will embed the cards once.

### Explorer deployed (2026-12-01): attaching cards was slow; fixed

Deployed `sha-33293f0` to `dsskagapi` (migration 004 and grants applied; 117 `dss` and 48 `edss` cards on the shared
layers). Live check on `dss-viz`: planning in 7 s (5 parts); attaching cards to a part returned relevant papers but took
240–260 s every time. Cause, measured on the search-models pod: embedding 16 cards took 270 s (the embedder runs on the
CPU in bf16), so each attach hit the 120 s client timeout twice, fell back to re-scoring the cards, and never cached the
card vectors. Re-scoring alone is fast once the pod is free: 117 cards at full length 14.6 s, 32 cards 2.6 s. Fix: the
explorer re-scores the cards directly with no embedding step (at most 128 cards, which covers both layers, so the ranking
is the one the attached-cards check measured); a failed re-score is reported instead of falling back to an arbitrary
order. Not yet verified live.

### Paper descriptors, phase 1a (2026-12-01): metadata and study design drafted; spot-check sheets ready

Spec `docs/design/2026-12-01-corpus-overview-and-quality-grades.md`, branch `corpus-overview`.
- **Metadata from OpenAlex by DOI** (`scripts/fetch_paper_metadata.py`): 117/117 `dss` and 48/48 `edss` works found; venue
  for 114 and 48, author countries for 113 and 47. Before this, `corpus.json` venue was a document type for most papers
  and affiliation text appeared in the opening of only 77/118 and 41/48 papers. No near-duplicate venue names.
- **Study design** (`scripts/draft_card_descriptors.py --fields design`, Tejas Qwen3-32B, one call per paper): 165/165
  drafted, 0 failures, 1.5–7 s per call. `dss`: controlled experiment 61, system or tool paper 34, review 8, observational
  or field study 7, theory or position paper 4, qualitative 2, case study 1. `edss`: review 25, system or tool paper 12,
  case study 5, theory or position paper 4, observational 1, modelling 1.
- **Stability**: a second model run on the 40-paper spot-check sample gave the same design for 40/40 papers.
- **Spot-check sample** (`scripts/spot_check_descriptors.py sample --field design`, seed 7): 40 papers (23 `dss`, 17 `edss`)
  over 13 layer × design strata, blind sheets for two reviewers and a consensus sheet in `work/spot-check-design/`.
  Agreement against people: pending (reviewers fill the sheets, then `score --field design --apply`).

### Paper overview deployed (2026-12-01)

PR #26 merged (`b3e7d69`); `dsskagapi` updated from `sha-aa79fd3` to `sha-b3e7d69` (PUT image + restart), AVAILABLE;
`/health` 200; the served `ExplorationPage` chunk contains the new panel. Cards with OpenAlex metadata and drafted design
not yet uploaded (live database write, run by the user); design stays hidden until the spot-check passes.

### Label spot-check in the Review tab (2026-12-01, branch `label-review`)

Spec revision 3. Migration 005 (`label_checks`, `label_reviews`) applied cleanly to the local test PostgreSQL; the store
round trip passes there and in memory. Route tests cover blind review (no model or other reviewer's value until both have
submitted), a refused third review, settling, the live report, show refused until complete and passing, Explore returning
`design` only after show, and a re-draft making the decision stale. Python 792 passed / 10 skipped; interface 44/44.
Second design run on all 165 cards (`--rerun`): 165/165 identical to the first run (two calls stalled on Tejas for
29 and 75 minutes despite the 300 s timeout, then succeeded on retry in 3-8 s).

### Label spot-check deployed (2026-12-01)

PR #27 merged (`25cdae6`); migration 005 and grants applied by the user; `dsskagapi` updated from `sha-b3e7d69` to
`sha-25cdae6`, AVAILABLE. `/health` 200; `GET /domains/dss-viz/labels/design` without sign-in returns 401 (route present;
an unknown route returns 404); the served `ReviewPage` chunk contains the "Labels to check" section. Card upload and a
signed-in check pending.

### Design check with one reviewer deployed (2026-12-01)

PR #28 merged (`cb3d047`); `dsskagapi` updated from `sha-25cdae6` to `sha-cb3d047`, AVAILABLE. `/health` 200; the labels
route answers 401 without sign-in; the served `ReviewPage` chunk carries the one-reviewer text.
