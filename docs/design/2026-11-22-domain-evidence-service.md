# Domain evidence service: ingestion, benchmarking and cited answers on Tapis Pods

**Status:** Implementing. First release deployed on Tapis Pods (`portals`) 2026-11-30: database, search-models and query service pods, synthetic domain only; the groundwater domain waits for UT Libraries' terms. Deviations and open gaps under Decisions.

Terms used throughout, defined once:
- **TACC**: the Texas Advanced Computing Center. **Vista**: its GPU cluster. **Tejas**: TACC's shared model endpoint
  (OpenAI-compatible; Qwen3-32B, gpt-oss-120b and one embedding model, E5-Mistral-7B-Instruct).
- **Tapis**: TACC's platform for jobs, sign-in and containers. **Tapis Pods**: long-running containers with a web address.
  **Tapis volume**: storage that survives pod restarts. **Tapis jobs**: batch runs on clusters such as Vista. **Tenant**: a
  separate Tapis installation with its own users (`portals` for DSO services, `public` for the Vista jobs run so far).
- **FlexServ**: a Tapis app that starts a model server on a Vista GPU node for the length of a job.
- **Sign-in**: Tapis OAuth2, the standard sign-in flow on the `portals` tenant used by every DSO service.
- **Re-scorer**: a model that reorders search hits by reading the question and each passage together (bge-reranker-v2-m3).
- **Small embedder**: Qwen3-Embedding-0.6B, the model that turns questions and passages into search vectors (1024 numbers).
- **PostgreSQL with pgvector**: a database with vector search.
- **DSO pattern**: how the TACC decision-support group already deploys (FastAPI services and React/Vite web interfaces on Tapis
  Pods, images from allowlisted public GitHub container paths). **MINT pattern**: MINT's PostgreSQL pod on a Tapis volume.
  **Subside pattern**: Subside's way of running jobs that outlive a browser sign-in (refresh token kept encrypted by the
  service, a bounded per-run token for the job).

## Objective

Turn the research testbed into a deployed service where a project team builds a domain from a review paper and the papers it
cites, the system measures itself on questions drafted from that review, and team members ask cited questions of the domains
they belong to. Preprocessing runs on Vista through Tapis jobs; answering runs through Tejas; everything long-running runs on
Tapis Pods.

**Non-goals:** a shared corpus across projects; answering on Vista in production; changing the benchmark method (judge model,
agreement measure, review exclusion) beyond what is stated here; replacing the local testbed, which keeps working from files.

## User need

- **Primary users** [ASSUMPTION — confirm]: researchers in a project team who need cited, checkable answers from the literature
  of their field (first teams: the groundwater-subsidence and decision-support groups behind the two existing domains).
- **Secondary users:** a project admin who builds and publishes domains; two reviewers per project who check drafted questions.
- **Job to be done:** pick a domain my team built, ask a question, get an answer whose every claim cites a passage I can read,
  and know how far that domain can be trusted.
- **Current pain:** building a domain today takes a person running a dozen scripts by hand on one laptop, a manually started
  Vista job and hand-tracked results; one domain is loaded per server start; nobody else can use it.
- **Definition of success** [ASSUMPTION — confirm]: a project admin builds a new domain from a review without running scripts;
  its benchmark is drafted by one model, checked by another, reviewed by two people and scored before publication; team members
  get answers at no worse agreement than the testbed's best measured path (about 0.69 on the single-paper set, no answer
  counted as 0); nobody outside the project sees its passages.

## Current code/system summary

- `scientific-dss-kag` is a local FastAPI testbed (`api.py`, port 8091 locally, no production URL). One domain is chosen at
  start with `DSS_DOMAIN` (default `vector-borne-disease`), and `domain.py` states it is "never from request input": a deliberate
  security rule this design reverses (see Decisions). Corpora, passage text, paper cards and vector caches live in files under
  `DSS_DATA_DIR` (git-ignored, copyrighted). No user sign-in; model-spending routes accept localhost only; the admin surface
  needs `DSS_ADMIN_TOKEN` plus localhost.
- Ingestion pieces exist as scripts: `pull_references.py`, `build_knowledge_layer.py` (PDF extraction, passage splitting),
  `draft_paper_cards.py`, `draft_passage_summaries.py`, `draft_questions_from_review.py`, `verify_gold_papers.py`,
  `judge_answers.py`, the review page (`/review`, one reviewer's decisions per question) and `scientific-dss answer-eval`.
- Model access: `inference.py` (Vista FlexServ: chat, embeddings, re-scoring; endpoint and token change per job; found by
  `scientific-dss vista-discover` through read-only Tapis job reads, `tapis_jobs.py`, on the `public` tenant),
  `openai_provider.py` and `gateway.py` (Tejas, host allowlist, rate cap).
- **Best measured search** (verification log 2026-11-21 to 2026-11-22). It lives only in experiment scripts, not in the repo.
  - **Default path** (configuration `vector-vista-xrerank64-cap1`): the small embedder returns 64 candidates, the re-scorer
    orders them, one passage is kept per paper, and the top 8 papers go to the answer.
  - **Extended search:** the same first search to 8 papers (12 for paragraph questions). The answer model then judges each paper
    from its section and summary and writes follow-up questions, in one call. The re-scorer adds 4 passages from each kept
    paper. The follow-up questions' searches add up to 8 new papers.
  - **Result:** about +0.05 agreement over the default on all three benchmarks (0.65 → 0.69 on single-paper questions, 0.60 →
    0.645 on Walling paragraphs, 0.63 → 0.685 on Yanez paragraphs), consistent over 7 extended against 7 default runs.
  - **These numbers do not yet apply to a deployed path.** Every answer was generated on Vista. At least one comparison run used
    the compressed 8-bit model, and none ran on Tejas.
- Embedding models measured on 2026-11-18 (passage recall at top 8, held-out set): the small embedder 0.45, Qwen3-Embedding-8B
  0.46, bge-m3 0.41, **E5-Mistral 0.29** (run without its query prefix, which may close part of the gap). Tejas serves only
  E5-Mistral; the Qwen embedders run only on Vista today.
- `vector_store.py` writes vectors to PostgreSQL with pgvector; at 4096 dimensions no approximate index exists, so search is an
  exact scan (verification log, 2026-11-07).
- DSO practice (DSO-Architecture docs): the patterns defined above; new pod images need administrator approval, which blocked
  a DSO pilot on 2026-11-18.

## Proposed design

### Components

```
                 Browser ── web interface pod (React/Vite)
                        │  sign-in (portals tenant)
                        ▼
   ┌──────────────────── Query service pod (FastAPI) ─────────────────┐
   │ sign-in check · project check · domains · search · answer ·      │
   │ review · admin                                                   │
   └───┬───────────────┬────────────────────┬─────────────────┬───────┘
       ▼               ▼                    ▼                 ▼
  PostgreSQL +    Search-models pod     Tejas              Ingestion worker pod
  pgvector pod    (processor only):     paper judging,          │ Tapis jobs
  on a Tapis      small embedder for    follow-ups,             ▼
  volume          questions; re-scorer  answers, draft     Vista job (FlexServ):
                                        checks, judging    cards, corpus vectors,
                                                           question drafts,
                                                           benchmark answers
```

| Component | Runs on | Holds or does |
|---|---|---|
| Web interface | Pod (DSO pattern) | Domain picker with each domain's score; ask; cited answers with passages; domain admin; question review |
| Query service | Pod (FastAPI; grows from `api.py`) | Checks the sign-in token and project membership on every request; runs search and answers; review and admin routes. The only component that returns passage text to people |
| Database | Pod, MINT pattern | Projects, members, domains, sources, passages, cards, vectors, questions, reference answers, passage marks, reviews, benchmark runs, jobs |
| Search-models pod | Pod, processor only, about 6 GB of memory (estimate: 4 for the re-scorer, 2 for the small embedder) | Two internal routes: embed a question with the small embedder; re-score passages. Models built into the image, one worker with a queue. Reachable only from the query service and the worker |
| Ingestion worker | Pod (query service image, worker entry point) | Runs pipelines from a job table: PDF extraction and splitting on the processor, Vista job submission and endpoint discovery, model steps against that job, job cancel |
| Vista job | Tapis job, FlexServ app | Paper cards, corpus vectors with the small embedder, question drafts, benchmark answers when Tejas is not used |
| Tejas | TACC endpoint, through `gateway.py` caps | Paper judging and follow-ups, answers, the second-model draft check, passage marking, benchmark judging |

Embedding questions in our own pod keeps the search that was measured: the corpus and the questions are embedded by the same
small embedder, and its 1024-dimension vectors allow pgvector's approximate index, so search does not need an exact scan.

### Domain lifecycle

1. **Create** (project admin): name, project, base review (PDF upload), optional extra papers.
2. **Gather papers:** the worker reads the review's reference list (`pull_references.py`) and lists the papers needed; members
   upload PDFs obtained through their library access. Papers are stored only under that project.
3. **Process** (Vista job): passages extracted and split on the worker, then on the job: paper cards, corpus vectors, and draft
   questions with reference answers from the review's sentences and paragraphs (model A, Qwen3-32B).
4. **Check drafts** (Tejas, model B, gpt-oss-120b): is each question answerable from its cited paper; which passages state the
   reference's facts (the passage marking of 2026-11-22). Drafts where no passage states the fact are flagged (the "1987 to 2020"
   case, where the reference came from the review, not the paper).
5. **Review** (two people): each accepts, edits or rejects every question independently; disagreements are listed for the pair,
   and the project admin settles any left. Only questions both accept enter the benchmark.
6. **Benchmark:** the extended search answers every accepted question with the base review excluded from search; Tejas judges.
   Stored scores: paper recall, passage recall, agreement with no answer counted as 0, per question type. The headline score is
   the single-paper set; paragraph questions top out near 0.7 because their references are the review's own synthesis.
7. **Publish** (project admin decides): the domain appears in its members' picker with its score and date. Re-run after adding
   papers or changing the search.

### Answering a question

1. The web interface sends the question, domain(s) and mode (plain or in-depth) with the user's sign-in token.
2. The query service checks the token and that the user belongs to each domain's project.
3. **Plain:**
   - The search-models pod embeds the question.
   - pgvector returns the top 64 passages.
   - The re-scorer orders them, keeping one passage per paper, and the top 8 go forward.
   - Tejas answers with citations.
   - Cost: 1 Tejas call and 64 re-scored passages.
4. **In-depth (the extended search):**
   - Plain step 3 down to the top 8 papers.
   - One Tejas call judges each paper and writes 3 to 5 follow-up questions.
   - The re-scorer adds 4 passages from each kept paper.
   - Each follow-up question is embedded, searched and re-scored, adding up to 8 new papers.
   - One Tejas call writes the answer.
   - Cost: **2 Tejas calls**, plus up to 6 embeddings and **roughly 750 re-scored passages**. That estimate assumes 64 for the
     first search, about 320 for the follow-ups and about 350 inside 3 or 4 kept papers of about 100 passages each.
5. The answer is returned with claims, cited passages and the domain's score, and logged without passage text.

### Access control

- Every request carries a sign-in token; the query service checks it against the `portals` tenant.
- Every domain belongs to one project; every read of passages, answers, questions and review pages checks membership. This
  replaces the testbed's rule that the domain comes only from server start. Where membership lives is open (question 1).
- Passage text is returned only to project members and moves only between TACC services (the database pod, the search-models
  pod, Tejas, the project's Vista job) and those members.

### Vista jobs on a user's behalf

The worker submits FlexServ jobs with the requesting user's identity and allocation using the Subside pattern. If the refresh
token expires or is revoked mid-job, the worker cancels the job, marks the pipeline step failed and resumable, and asks the user
to sign in again; finished steps are kept. The FlexServ jobs used so far ran on the `public` tenant while pods use `portals`
(question 2). The worker reads the job's port and per-job token from its output (`vista-discover`), runs the steps, then cancels
the job.

### Model choices

- Answer model on Tejas: Qwen3-32B (as in the experiments, but full-size rather than the compressed 8-bit copy one run used).
- Judge and draft checker: gpt-oss-120b (a different family); the same model never drafts and judges.
- Question drafter and corpus embedding: on the Vista job (Qwen3-32B, small embedder).
- All Tejas calls go through `gateway.py` with a per-user and a service-wide cap below the shared 100 calls a minute;
  in-depth mode is chosen per question.

## Files likely affected

- New: `src/scientific_dss_kag/auth.py` (token check, membership), `store.py` (database schema and access), `worker.py` (job table,
  pipelines), `tapis_submit.py` (job submission and cancel; the read-only `tapis_jobs.py` stays separate),
  `search_models_service.py` (the search-models pod), the extended search as a strategy in `strategies.py`.
- Changed: `api.py` (sign-in on every route, domain per request, project routes), `domain.py` and `retrieval.py` (domains from the
  database), `settings.py`, `policy.py` (new hosts: `portals.tapis.io`, the search-models pod), `review.py` (two reviewers),
  `scripts/*` steps wrapped as worker tasks.
- Deploy: `Dockerfile.search-models`, `tapis/register_pods.py` (Subside pattern), migrations under
  `src/scientific_dss_kag/migrations/`.
- Web interface: a new repository or a `ui/` directory (question 7); the static workbench stays for local use.
- DSO-Architecture: `docs/services/scientific-dss-kag.md`, `claude-context/repo-map.md`, `dev/port-reference.md`,
  `integration-map.md`, `dev/environment-variables.md`, `architecture/cicd.md`.

## API/schema changes

- Every route except `/health` requires a sign-in token. Requests name a `domain`; its project is checked. `DSS_DOMAIN` remains
  only for local mode.
- New routes: `GET /domains` (the user's domains with scores), `POST /projects`, `POST /projects/{id}/members`, `POST /domains`,
  `POST /domains/{id}/sources` (PDF upload), `POST /domains/{id}/process`, `GET /jobs/{id}`, `GET /domains/{id}/benchmark`,
  review routes keyed by reviewer.
- `/retrieve` and `/answer` gain `mode: plain | in_depth`.
- Tables: projects, members, domains, sources, passages, cards, vectors (1024 dimensions, approximate index), questions,
  reference_answers, passage_marks, reviews (reviewer, decision, edit), benchmark_runs, run_rows, jobs. Passage text only in
  passages; reference answers and questions are project-scoped like passages, since they paraphrase copyrighted text.

## Data flow

PDFs from members → query service → database (project-scoped) → worker splits passages → Vista job (cards, vectors, drafts) →
database → Tejas (draft checks, passage marks) → two reviewers → benchmark (Tejas answers and judges) → score on the domain.
At question time: web interface → query service → search-models pod (question vector) → database (candidates) → search-models
pod (re-scoring) → Tejas (judging, follow-ups, answer) → web interface. Passage text moves only between TACC services and
project members.

## Risks and tradeoffs

- **No benchmark number applies to the deployed path yet.** Answers on Tejas, the search-models pod on a processor and the
  database search all differ from the measured setup. Phase 0 re-measures before any phase builds on them.
- **Search-model speed on a pod is unknown.** About 750 re-scored passages per in-depth question: 15 to 40 seconds on a
  multi-core processor by estimate, minutes on 1 or 2 cores. Pod processor limits are unknown.
- **Tejas is shared:** 100 calls a minute across all users. Plain questions cost 1 call, in-depth 2, benchmark runs about 2 per
  question plus one judging call. A 100-question benchmark run is about 300 calls; heavy use needs a dedicated allocation.
- **Tenants:** FlexServ jobs ran on `public`, pods use `portals`.
- **Jobs on users' behalf** store refresh tokens and spend users' allocations; a security surface (the Subside pattern exists).
- **Copyright:** library licenses usually allow text and data mining for members; storing processed text and sharing it within
  a project must be confirmed with UT Libraries' terms.
- **Image approval** for each new image (query service, search models, web interface) can block deployment for weeks.
- **Database search at scale:** with 1024-dimension vectors and pgvector's approximate index, search stays fast well past the
  current corpora (about 4,000 passages per layer); if a project needs E5-Mistral's 4096 dimensions it falls back to an exact
  scan, measured in phase 0.
- **Model-drafted benchmarks** may share blind spots with the system; two models and two reviewers reduce it.
- **Text in prompts:** uploaded PDFs reach model prompts; a crafted PDF could carry instructions. Answers stay citation-checked
  (`check_citations`) and never trigger actions.

## Alternatives considered

- **Embed questions with E5-Mistral on Tejas:** no extra pod, but measured far behind (0.29 against 0.45). Rejected unless phase 0
  shows its query prefix closes the gap.
- **Re-scorer as an Abaco actor** (Tapis's run-on-message containers): no idle cost, but model loading per message and polling
  add 10 to 30 seconds per question. Rejected for questions (user, 2026-11-22).
- **Re-scorer on the Vista job only:** fastest, but questions would need a running GPU job. Rejected for question time.
- **Answering on Vista:** matches the measured setup, but needs a job running whenever users ask. Kept for heavy benchmark runs.
- **Keep files under `DSS_DATA_DIR`:** not safe across projects or pods. Replaced by the database.
- **One shared corpus:** blocked by copyright; projects own their papers.
- **A custom Tapis app running the whole pipeline on the Vista node:** removes endpoint discovery and per-job tokens, but needs a
  new image and approval. Candidate for later.

## Test plan

- Unit: token and membership checks (stubbed Tapis), store round trips, worker state machine with stubbed Vista and Tejas,
  search-models service contract, two-reviewer merge, the extended-search strategy with fake models.
- Phase 0 pass criteria:
  - Tejas answering with the small-embedder search scores within 0.03 of the measured agreement, with no answer counted as 0.
  - Search-models pod latency for an in-depth question: at most 30 s.
  - Database search on the full corpus: at most 1 s.
- Integration (local compose): query service, database, search-models pod and worker, with stubbed Vista and Tejas.
- Security pass criteria:
  - Zero passages, questions or answers returned to non-members, tested per route.
  - Tokens never logged.
  - Job tokens expire and are revoked after the run.
- Benchmark gate: a new domain's score is recorded before it can be published. The two existing domains are re-run after
  each phase that touches search.

## Documentation plan

`docs/architecture.md` (service view), `docs/setup.md` (local compose and pod deployment), `docs/integrations.md` (Tapis jobs,
Tejas, search-models pod), a domain-builder guide for project admins, and the DSO-Architecture pages listed above.

## Rollout/rollback plan

Each phase has an exit test and needs the user's approval before the next starts.

- **Phase 0, measure:** needs one Vista job and one approved test pod image.
  - (a) Answers on Tejas with the small-embedder search, on the three benchmarks.
  - (b) Search-models speed and memory, first on the laptop, then in a test pod.
  - (c) Pod processor and memory limits.
  - (d) The tenant question.
  - (e) UT Libraries' terms.
  - Exit: the phase 0 pass criteria, or a revised design.
- **Phase 1, the extended search in code** (a separate Standard plan).
  - Exit: tests pass, and the strategy reproduces the scratchpad results within run-to-run spread.
- **Phase 2, the database store and a domain per request**, with sign-in stubbed. The two existing domains are migrated.
  - Exit: the benchmarks are unchanged against the file store.
  - Rollback: the file store stays readable, and migrations are reversible (each has a down step).
- **Phase 3, pods:** the query service, search-models pod and web interface, with sign-in and project checks; existing
  domains only.
  - Exit: the security pass criteria, and the latency criteria on the pod.
- **Phase 4, the question pipeline:** model A drafts, model B checks, two-reviewer review and the benchmark gate, run on an
  existing domain's corpus.
  - Exit: one domain republished through the gate.
- **Phase 5, the ingestion worker and Vista job submission:** a third domain built end to end by a project admin.
  - Exit: built without running scripts.
- **Rollback:** each phase ships in its own pods, and the local testbed keeps working from files throughout.

## Team review (2026-11-22): architect, skeptic, security

Verdicts: architect "proceed with changes", skeptic "revise", security "revise". Agreed changes, to fold into the body:

**Scope and order (skeptic, architect)**
- A smaller first release: the two existing domains behind sign-in with project checks, one query pod and one database pod.
  The in-depth search, the ingestion worker and Vista job submission come later, each only if phase 0 justifies it.
- Phase 0 reordered by what could change the plan most:
  1. Rerun E5-Mistral with its query prefix. If it matches the small embedder, questions can be embedded on Tejas and no
     embedder pod is needed.
  2. Ask TACC about the tenant, whose allocation pays, image approval and pod limits.
  3. Get UT Libraries' terms before building anything that stores text. This is a hard gate.
  4. Tejas answering on the three benchmarks.
  5. Plain against in-depth on Tejas, repeated enough to report a range, passing only if the gain exceeds the run-to-run
     spread.
- Also added to phase 0:
  - call counts and latency with several users at once;
  - extraction failures on real uploads from the first teams;
  - judge-model verdicts compared with human judgments on 30 to 50 answers, because "agreement" is unvalidated without it.
- Sign-in and membership as an interface from phase 2 (stubbed), not first in phase 3.

**Trust signal (skeptic)**
- No single score badge. Show the score for each question type with its known ceiling, plus "N of M cited papers ingested".
- 20 to 30 questions per domain written by people from scratch, not drafted from the review, and reported separately. This is
  the only check that the review-derived benchmark predicts real use.

**Ingestion checks (skeptic)**
- Match each upload to its reference entry (title, DOI or first page).
- Record extraction quality for each paper.
- Require a minimum share of cited papers before a domain can be published, and list the missing ones.

**Architecture (architect)**
- The hard part is that `Retriever` builds the whole domain in memory at start, not the move to a database.
- Add a `DomainRepository` (file-backed and database-backed) behind `domain.load` and `load_layer`, plus a bounded cache in the
  query service keyed by domain and corpus version. Retrieval code stays as it is.
- Keep or explicitly drop the passage-integrity check (source hash and offsets).
- Schema additions:
  - `entities`, `edges`, `links` and `link_decisions`;
  - `layers` with a shared flag, plus `domain_layers` (built-in layers such as `dss` hold shareable text, which conflicts with
    "every domain belongs to one project");
  - a corpus version on domains;
  - on every benchmark run: corpus version, layer hashes, search settings, and every model id with its version;
  - an embedding model id and dimension on vectors;
  - a content hash on each PDF.
- One `tapis_jobs` package with read and write parts, the write part requiring an explicit credential.
- Answering behind one interface, so Vista answering stays possible.
- Reuse DSO pieces rather than building new ones:
  - the Tapis sign-in check;
  - Subside's run-credential and encrypted token store;
  - Subside's pod registration script;
  - the MINT and Subside database pod naming;
  - ckan-agent-api's project permissions, before inventing a members table.
- Add a migration test: each existing domain loaded through the repository must give the same retrieval output as from files.

**Security controls (security)**
- **Membership:**
  - one route dependency is the only way to get a domain;
  - every store query requires a project id, which the server looks it up from the domain, never taken from the client;
  - non-members get "not found";
  - a test fails if any route lacks the check;
  - questions, reference answers, passage marks and reviews carry a project id;
  - vector search filters by project before ranking;
  - tests check for leaks across projects.
- **Domains:** become database ids, not path names. The file-store path is off in pods. The localhost-only and admin-token
  rules are replaced by project-admin role checks, never simply removed.
- **Sign-in tokens:** verified locally against the `portals` tenant's published keys (signature, issuer, expiry, tenant,
  username). Tokens from `public` are rejected.
- **Stored tokens:**
  - refresh tokens encrypted with a key held outside the database;
  - per-job tokens short-lived and deleted when the job ends;
  - tokens revoked on sign-out or removal from a project;
  - an audit row for every job submission;
  - the first real submission for a user needs explicit approval.
- **Tejas:**
  - the key held only in the query and worker pods;
  - limits per user, per project and per day, with tighter limits for in-depth questions;
  - caps on question length and on domains per request;
  - fail closed when a limit is hit;
  - per-user fairness in place before launch.
- **Internal pods:** a shared secret on the search-models routes, a separate database role per service, and no public address
  for the database or the search-models pod.
- **Uploads:**
  - members only;
  - a size cap, a page cap and a quota per project;
  - a check that the file really is a PDF;
  - extraction in the worker with time and memory limits;
  - passages framed in prompts as untrusted data, with a test using an injected instruction (citation checks are not a defense
    against that).
- **Logging:** logs record who, which domain, mode, token counts and latency. They never record passage, question, answer or
  token text, and a test checks the log output.
- **Policy module:** `policy.py` allowlists the new hosts, and the code that submits jobs stays in its own audited module.

**Choices for the user**
1. **First release:**
   - (a) plain search only, with in-depth added if phase 0 shows a clear gain (skeptic); or
   - (b) both modes, with in-depth marked experimental.
2. **Where the search models run** at first:
   - (a) inside the query pod, which needs one image to approve, split out later if needed; or
   - (b) a separate pod from the start (architect: fine either way; skeptic: fewer pods).
3. **How many repeated runs** for the phase 0 plain-against-in-depth test on Tejas. 5 paired runs on the single-paper set cost
   about 1,300 Tejas calls; 15 cost about 3,800.
4. **Who writes** the 20 to 30 from-scratch questions per domain, and who the two reviewers are.
5. **Asking outside parties:** someone needs to ask TACC (tenant, allocation, image approval, pod limits) and UT Libraries (text
   mining terms). These are not things I can find out from here.

## Open questions

1. Where does project membership live: Tapis Security Kernel roles (Tapis's permission service; unverified whether ordinary
   users can manage them) or a members table administered in the service?
2. Tenants: can the site submit FlexServ jobs on `public` for users signed in on `portals`, or should both move to one tenant?
3. Whose allocation pays for preprocessing jobs: the user's, the project's or the service's?
4. Processor and memory limits for a Tapis pod.
5. UT Libraries' terms for storing processed text and sharing it within a project.
6. Does Tejas need a dedicated allocation, or do gateway caps suffice for expected use?
7. A new repository for the web interface (DSO frontends are separate repositories) or a directory here?
   **Answered 2026-11-30:** a separate repository under the `wmobley` account (see Decisions).
8. Who are the two reviewers in a small team, and is the project admin the tie-breaker? Who may upload the base review and
   publish a benchmark?
9. If Tejas answering scores clearly below the Vista-measured numbers in phase 0, is answering on Vista for in-depth questions
   acceptable?

## Decisions

- 2026-11-22: every long-running component runs on Tapis Pods. The re-scorer is a pod, not an actor (user).
- 2026-11-22: Tejas may see passages; limit its calls and tokens rather than its data (user).
- 2026-11-22: questions are drafted and checked by two different models and reviewed by two people (user).
- 2026-11-22: domains are team- and project-centred, with papers obtained through members' academic library access (user).
- 2026-11-22: Vista jobs submitted through Tapis do the preprocessing; Tejas answers (user).
- 2026-11-22: the domain comes from the request, guarded by a project-membership check. This reverses the testbed's
  "never from request input" rule (proposed; awaiting approval).
- 2026-11-22: questions are embedded by the small embedder in a processor-only pod, not by E5-Mistral on Tejas, because E5-Mistral
  measured 0.29 against 0.45 (proposed after design review; awaiting approval).
- 2026-11-30: repositories stay on the user's personal `wmobley` GitHub account. The service stays in `wmobley/scientific-dss-kag`; the web interface gets its own repository there, matching the separate-repo pattern of other DSO frontends. Moving to the `In-For-Disaster-Analytics` organization was considered and not chosen (user).
- 2026-11-30: tenant is `portals` for the service and its jobs. The pod memory limit is taken as sufficient for the ~6 GB search-models pod. Pods are treated as reachable from outside (no internal-only networking assumed); protection rests on auth: TLS on the database, per-service roles, strong passwords, and the shared secret on search-models routes (user).
- 2026-11-30, deploy preparation (branch `deploy-prep`; verification log 2026-11-30):
  - **Database image:** MINT's `ghcr.io/mintproject/postgres-pgvector` (PostgreSQL 16, PostGIS 3.5, pgvector), already on
    the portals allowlist, pinned by digest, with MINT's pod template. Replaces `pgvector/pgvector`; one fewer allowlist request.
  - **Fixed:** the search-models image listened on 8001 while compose and the pod spec call 8000.
  - **Fixed (QA gaps):** the daily caps are now reserved atomically (check and record in one step; advisory locks in
    PostgreSQL), unspent calls are given back when the search fails; the per-domain vector cache and in-process models are
    locked, so simultaneous first questions embed a corpus once.
  - **Found and fixed:** the query service had no writable vector-cache location (`DSS_DATA_DIR` unset; read-only file system
    in compose, lost on restart on a pod). It is now `/data/vectors` on a volume (`dsskagvectors` on Tapis).
  - **Found:** a full domain's first question embeds its whole corpus (~15,500 passages) inside the request, which cannot
    finish. Large domains are seeded from an existing cache made with the same model (`scripts/seed_domain_vectors.py`).
  - **Found:** the query service at 1 GB was killed for memory while loading a full domain's vector cache; the pod now has
    3 GB. A compact cache is the follow-up if several large domains are served.
  - First release deploys `db`, `search` and `api` only (no worker).
- 2026-11-30, first deployment (user approved): pods `dsskagdb`, `dsskagsearch`, `dsskagapi` on `portals`, images
  `sha-4954863`. Deviations: the database image is pinned by tag (Tapis refuses digests against its allowlist); the services
  reach the database on port 443 through the Tapis tunnel. Only the synthetic `vbd` domain is loaded: loading the groundwater
  layers (paper text) waits for UT Libraries' terms, the hard gate from the team review. In-depth answered in 33.5 s against
  the 30 s target.
- 2026-11-30, sign-in (user): the page signs in with its own Tapis OAuth client `dsskag-prod` (implicit grant, token in
  `sessionStorage`, sent as Bearer), following MINT's DYNAMO UI, the DSO pattern. Permissions come from the service's own
  project membership (projects act as groups of named users, managed by project admins). Users in no project see "No
  access yet". Tried first and replaced the same day: Tapis Pods' built-in login (`tapis_auth`), which did not pass a
  usable token to the service and is not how other DSO services sign in. Rejected: the pod's user list (every change needs
  a pod update) and Tapis Security Kernel roles (unverified, open question 1). A cross-site write check stays in place.
- 2026-11-30, styling (user): the interface follows MINT's DYNAMO interface (`mintproject/monorepo` `ui-react`): its colour
  tokens, the dark `#222` header and footer, and the TACC and UT Austin marks. Plain CSS (no React or npm install approved).
- Rejected: an Abaco actor for the re-scorer, answering on Vista in production, files instead of a database, one shared corpus
  (reasons under Alternatives considered).
- Recommendation, not yet a decision: the extended search as the in-depth mode. It is confirmed only once phase 0 re-measures it
  on the deployed path.

- 2026-11-22, implementation deviations:
  - **Service app:** a separate `service_api.py`, switched on with `DSS_SERVICE_MODE=1`. The testbed `api.py` is unchanged.
  - **Database domains:** domain and layer files are stored as JSON documents (`domain_documents`, `layer_documents`), so the
    existing retrieval code loads them unchanged through `use_repository`. Normalised passage tables are deferred.
  - **Passage vectors:** a per-domain vector cache on the pod's volume (`DSS_DATA_DIR/vectors/domains/<id>`), not pgvector.
    This is isolated per domain, but the first question on a domain embeds its corpus.
  - **Sign-in:** checked through Tapis userinfo with a 60-second cache, not local key verification, because no JWT library is
    approved.
  - **Web interface:** plain HTML and JavaScript served by the query service, not React, because no npm install is approved.
  - **Two reviewers:** an edit changes only the question, the reference answer and the expected papers. The project admin
    settles disagreements through a tie-break route.
  - **Members and drafts:** members see published domains only, except that they can upload papers to a draft.
- 2026-11-22, open gaps found in QA:
  - **Vista steps can't run yet.** Credentials for jobs on a user's behalf need the `cryptography` library and a Tapis OAuth
    client.
  - **Worker steps don't check Tejas caps before calling.**
  - **No time or memory limit per PDF** during extraction.
  - **No readiness check** waits for FlexServ to finish loading.
  - **The publish gate** doesn't require questions written by people, and doesn't unpublish when the papers change.
  - **The usage cap** check is not atomic.
  - **Thread safety:** a cached `Retriever` serving concurrent requests is untested.

- 2026-11-22, phase 0 (a) and (b) measured without Vista (verification log): answers on Tejas (`Qwen3-32B`) with search on a
  processor match the Vista numbers (plain 0.67 against 0.65; in-depth 0.70 against 0.67 to 0.72). On a processor the full
  re-scorer takes about 9 s for a plain question and 2.4 min for an in-depth one at 16 cores; the small re-scorer
  `cross-encoder/ms-marco-MiniLM-L-6-v2` is about 24 times faster at a small cost inside papers. Decision (user): the small
  re-scorer is the search-models pod's default; the full one stays in the image and is what a Vista job serves. 8-bit
  compression kept quality but was only about 12% faster on Arm; re-measure on an x86 pod if needed.

## User feedback / decisions

- 2026-11-22: "why don't you just build the whole system and we start testing from there?" Approved to implement all phases
  as code and a local stack; phase 0 measurements run against the built system. Defaults taken where the team review left a
  choice: both search modes, in-depth marked experimental (choice 1b); search models in-process in the query service with a
  setting to run them as a separate pod (2a, split-able); membership in a service members table, Tapis roles addable later;
  every security control from the team review. Deployment to pods, image approval requests and real Vista job submissions on
  a user's behalf remain external writes that need the user's explicit approval each time.
- 2026-11-22: existing work committed to branch `experiments-2026-11` (0a9308d); the service is built on branch
  `domain-service`.

(to be filled in review; decisions already given by the user are recorded under Decisions with "(user)")

### 2026-12-11: FlexServ jobs move to `portals`

- **Decision (user):** build a Tapis system on `portals` for the FlexServ app now published there, and point the worker at it.
- `vista-flexserv-dss` (`deploy/tapis/vista-flexserv.system.json`) copies the `public` system `vista-test-nairr`: ZIP and
  Singularity runtimes, Slurm with the `tacc-apptainer` profile, queues gh-dev, gh, gh-shared, gg. Its effective user is the
  calling Tapis user and it signs in with each user's TMS key, so jobs run under their own accounts.
- Open question 2 (tenants) is settled: sign-in, pods and FlexServ are all on `portals`. The refresh-token gap remains, so
  the deployed worker still cannot submit on its own.
- First run on it: FlexServ job `e3e2eb14` on gh-dev embedded 4,118 passages for `wildfire-recovery` (job `job-f2f031ac5d1d`).

