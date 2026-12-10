# Wildfire recovery literature domain and a search route for agents

**Status:** Draft, revision 1 (2026-12-10), for the user's review. Nothing here has been built or run.
**Companion to:** `agents/docs/design/2026-12-10-idss-wildfire-recommendations-over-time.md` (Part 2 and its API change), approved 2026-12-10.
**Related:**
- issue #30 ("Transcript layer: find what meetings assess, then pull method papers");
- `2026-12-04-add-found-papers.md` (rights and the ingest path);
- `2026-12-04-review-methods-steps-3-6.md` (citation chasing, step 4).

## Objective

Build a `wildfire-recovery` domain of peer-reviewed papers on the analyses and models that support wildfire recovery decisions. It is aimed at the themes found in the Marshall Fire meetings. Then add a **read-only search route that writes no answer**, so the iDSS agent can find passages to cite without spending the `/ask` quota or generating an answer.

## User need

The user wants "a corpus that the agent can search to recommend models and analysis types", built from peer-reviewed literature, not from the transcripts. The user's choices (2026-12-10):
- seed from OpenAlex searches;
- include papers of any date, **except papers about the Marshall Fire itself**.

The iDSS replay needs search results that carry stable passage IDs, years and a corpus version, so that every citation can be checked.

## Current code and system

Checked 2026-12-10.

- **Layers** are built offline from PDFs listed in `knowledge/<layer>/manifest.json`, using these scripts:
  - `add_manifest_sources.py` adds PDFs to the manifest;
  - `build_knowledge_layer.py` splits them into passages and needs `entities.json`;
  - `draft_paper_cards.py` drafts one card per paper on a FlexServ job;
  - `fetch_paper_metadata.py` adds OpenAlex venue, countries and topics.

  Built files go to `$DSS_DATA_DIR/knowledge/<layer>/` and are never committed.
- **`build_knowledge_layer.py` has no abstract-only path.** It reads PDFs only.
- **`pull_references.py` already finds open-access PDF links** from OpenAlex (`oa_pdf_urls`, using `best_oa_location` and `locations`).
- **`chase_citations.py`** does one-hop back, forward and related chasing through OpenAlex (GET only, generic client name, no email). It is tied to the two reviews (`--review walling|yanez`).
- **No screening step is built.** Step 5 of the review-methods spec is an outline.
- **The live service** (`service_api.py`) has these routes for a domain:
  - `GET /domains/{id}/sources`;
  - `GET /domains/{id}/passages/{evidence_id}`;
  - `POST /domains/{id}/ask`.

  `/ask` reserves daily usage before searching. Its search (`_search`, using `RetrievalStrategies`) embeds the query and may make a chat call to rewrite it (`strategies.py:139`). It then writes an answer (`_answer`). **No route returns search results alone.**
- **Database loads into the live service** (`service_bootstrap.py`, `upload_cards.py`, `seed_domain_vectors.py`) are run by the user.

**Measured for this spec (OpenAlex counts, read-only, 2026-12-10):**
- Per-theme queries return 80 to 6,000 articles with abstracts, and OpenAlex marks almost all of them open access.
- 347 works mention "Marshall Fire"; some are about other fires named Marshall.

## Proposed design

### 1. Queries from the meeting themes

- **Where queries come from.** One query per theme, built from the iDSS wildfire outputs, as summaries only, never transcript text:
  - each group of lexicon version 1;
  - each cluster of new vocabulary for P2, P3 and P4;
  - each narrative frame once the frame runs finish.
- **Wording.** A query is "wildfire" plus the theme's key terms, for example "wildfire debris removal" or "post-wildfire rebuilding building codes".
- **Size.** About 20 to 30 queries in all.
- **Review.** The list is written to `experiments/wildfire/queries.json`, and the user may edit it before step 2.

### 2. Seeds from OpenAlex

- **Filters:** articles and reviews, with an abstract, in English.
- **How many:** the top 30 results per query by OpenAlex relevance, deduplicated. Expect 300 to 700 candidates.
- **The Marshall Fire exclusion**, applied to the title, abstract and keywords. A paper is excluded if it mentions "Marshall Fire" together with any of: Colorado, Boulder, Superior, Louisville, 2021 or 2022. Borderline cases ("Marshall Fire" without those words) go to the user's spot check.
- **How the calls are made:** GET only, with a generic client name and no email address, the same as `chase_citations.py`.
- **Where results go:** `data/candidates/wildfire-recovery/seeds.json`, which stays local.

### 3. Screening on title and abstract

- **What is asked.** Tejas reads 10 candidates per call. For each one it answers include or exclude, with a one-line reason.
- **Include if** the paper studies, compares or applies an analysis, model, survey design or dataset that could inform a recovery decision on its query's theme. Examples: debris volume estimation, insurance gap analysis, rebuild-rate modeling, smoke exposure assessment, housing-loss survival analysis.
- **Exclude if** the paper is only about fire behavior or ecology, has no recovery decision, or is about the Marshall Fire.
- **Cost:** about 70 calls for 700 candidates.
- **Spot check.** The user checks 20 includes and 20 excludes. The screen is accepted at 80% agreement, the same bar as the add-found-papers spec. Below that, the prompt is revised once and the check is repeated. If it still fails, the user screens.

### 4. Citation chasing (revision 2, not in the first slice)

One hop, back and forward, newest first, from the included seeds, screened the same way. This needs `chase_citations.py` to accept a seed list instead of `--review`. It is deferred until the first slice shows the search works for the agent.

### 5. Full text and the layer

- **Downloads.** Open-access PDFs are downloaded through `pull_references.oa_pdf_urls`. They are kept local and never committed, as in add-found-papers.
- **No PDF.** A paper without a downloadable PDF is recorded in the manifest as `abstract_only` but **left out of layer version 1**, because the builder has no abstract path. Their share is reported. Adding abstracts as passages is a later, separate change.
- **Building the layer.** `add_manifest_sources.py`, then `build_knowledge_layer.py` (with an `entities.json` holding the theme names), `fetch_paper_metadata.py`, then `draft_paper_cards.py`.
- **Each source records:** publication year, DOI, OpenAlex ID, the query that found it, and the screening reason.
- **Loading into the service.** A domain `wildfire-recovery` in a new project `idss-wildfire` (Open question 1). The user runs `service_bootstrap.py`, `upload_cards.py` and `seed_domain_vectors.py`.

### 6. Search route: `POST /domains/{domain_id}/search`

- **Access:** project member, the same check as `/ask`, and published domains only for members.
- **Request:** `{"query": str (3–500 chars), "k": int (1–20, default 10)}`.
- **What it does:**
  - It runs the same retrieval as `/ask` (`retrieve_for`) **with query rewriting turned off**, so there is no chat call.
  - The only model call is embedding the query. If a domain's settings would need a chat call to search, the route refuses with `search_needs_chat` rather than making one.
  - It never writes an answer.
- **Response:**

  ```json
  {"corpus_version": "<the domain cache key's collection versions>", "mode": "<strategy name>",
   "results": [{"passage_id": "...", "source_id": "...", "title": "...", "year": 2021, "doi": "...",
                "score": 0.71, "support": "full_text"}]}
  ```

  `support` is `full_text` for now; `abstract` comes later.
- **Usage:**
  - A separate daily allowance (`search_user_daily`, default 500) under a new usage kind `search`, reserved and given back the same way as `/ask`.
  - It is recorded in the audit log as `search`, with the domain and the number of results, never the query text.
- **Errors:** the same `index_not_ready` and `search_unavailable` answers as `/ask`.

## Files likely affected

- **New:**
  - `scripts/wildfire_seeds.py`: queries, the OpenAlex search, the Marshall Fire exclusion;
  - `scripts/screen_candidates.py`: Tejas screening and the spot-check sheet;
  - `knowledge/wildfire-recovery/manifest.json` and `entities.json`: metadata only, committed;
  - `tests/test_wildfire_seeds.py`, `tests/test_screen_candidates.py`, `tests/test_service_search.py`.
- **Changed:**
  - `src/scientific_dss_kag/service_api.py`: the search route, and a `SearchRequest` model next to `AskRequest`;
  - the usage limits configuration: `search_user_daily`;
  - `_search`: an option to turn off rewriting;
  - `docs/service.md`: the new route.
- **Not changed:** `build_knowledge_layer.py` and the existing domains `dss-viz` and `edss-dev`.

## API/schema changes

- **New route:** `POST /domains/{domain_id}/search`, as in section 6.
- **New usage kind:** `search` in the usage records. No migration if usage kinds are free text; to be checked in `store` before building.
- **Manifest:** one optional source field, `support: "full_text" | "abstract_only"`.

## Data flow

```mermaid
flowchart LR
    TH[iDSS theme summaries: lexicon groups, new vocabulary, frames] --> Q[queries.json - user may edit]
    Q --> OA[OpenAlex search, GET only]
    OA --> EX[Marshall Fire exclusion]
    EX --> SC[Tejas screening, title + abstract]
    SC --> SP{User spot check 20 + 20, 80% bar}
    SP --> PDF[Open-access PDFs, local only]
    PDF --> L[(wildfire-recovery layer)]
    L --> D[(Domain in idss-wildfire - user loads)]
    D --> S[POST /search - no answer, no chat]
    S --> AG[iDSS agent: passage IDs, years, corpus version]
```

## Risks and tradeoffs

- **Loose OpenAlex relevance.** Broad queries such as "mental health" pull in unrelated work. Screening handles this, and the spot check measures it.
- **The screen is a model judgment.** It is checked by the user's spot check, and the reasons are kept for audit.
- **"Open access" without a PDF a script can fetch.** Publishers block scripts, as the add-found-papers spec saw, so the real full-text share may be well below OpenAlex's flag. It is reported, and abstract-only papers wait for a later change.
- **The exclusion may miss or over-exclude.** Borderline cases go to the user. A test covers the rule.
- **Theme queries carry hindsight.** P2 to P4 queries come from later meetings. The replay limits what the agent sees per phase, not what the domain holds. The iDSS spec records this choice: all papers are allowed.
- **A new route on a deployed service.** It reuses `/ask`'s access check and quota pattern, makes no chat call and writes no answer. A security review comes before deploy.

## Alternatives considered

- **Seed from a review paper.** No suitable review was identified, and the user chose OpenAlex.
- **Use `/ask` for agent search.** It spends answer quota, may make a chat call, and returns an answer the agent should not see as evidence. It is kept only as the labelled fallback until this route is deployed.
- **Abstract-only passages in version 1.** That needs a new builder path. Deferred so the first slice reuses the existing pipeline.
- **No screening (take the top N by relevance).** Cheaper, but issue #30's lesson is that loose matching gives noisy layers.

## Test plan

1. **Exclusion:** fixtures for a Marshall Fire paper (excluded), a paper on a different fire named Marshall (kept, flagged), and an unrelated wildfire paper (kept).
2. **Query building:** theme files produce one query per theme, and no transcript text appears in `queries.json`.
3. **Screening parser:** a malformed model reply is retried once, then recorded as "unscreened". It never counts as include.
4. **Search route:**
   - a member gets results with passage IDs, years and the corpus version;
   - a non-member gets 403;
   - an unpublished domain gets 404 for members;
   - the quota is reserved and given back on failure;
   - no chat client is called (a mocked chat model fails the test if used);
   - `k` is bounded;
   - the audit holds no query text.
5. **End to end on a small fixture domain:** search, then fetch the passage by ID, returns the same text.
6. **Live check after the user loads the domain:** 5 theme queries, then reading 20 results to see that they are on topic.

## Documentation plan

- `docs/service.md`: the search route, its quota and its errors.
- The iDSS spec's API section links here.
- A comment on issue #30 links both specs.

## Rollout/rollback plan

- **Order:**
  1. queries, then seeds and the exclusion (local);
  2. screening and the spot check;
  3. PDFs and the layer (local);
  4. the search route, with tests, then a security review;
  5. the user loads the domain and deploys.
- **Approvals.** Every database load and deploy is the user's.
- **Rollback:** delete the `idss-wildfire` project's domain, and remove or turn off the route (it has no data of its own).

## Open questions

1. Project for the domain: a new `idss-wildfire` project, or inside `gw-team`?
2. Seeds per query: 30 is the default. Is that right?
3. Is the screening bar of 80% agreement on 20 + 20 acceptable?
4. Should paper cards (FlexServ) be drafted for version 1, or is search on passages enough for the agent? Cards improve the search but cost a FlexServ job.
5. Daily search allowance: is 500 per user right?

## Decisions

### 2026-12-10 — Seed from OpenAlex; all dates except papers about the Marshall Fire

- **Decision:** Seeds come from OpenAlex searches built from the meeting themes. Any publication date is allowed, but papers about the Marshall Fire itself are excluded.
- **Reason:** The user's answers to the iDSS spec's questions 4 and 5.
- **User feedback:** "lets search open alex to start." "all papers will be fine. Just not ones that are written about the marshal fire."
- **Impact on implementation:** Sections 1, 2 and 3.

### 2026-12-10 — A model-free search route

- **Decision:** Add `POST /domains/{id}/search`. It returns passages with IDs, years and the corpus version, makes no chat call, writes no answer, and has its own quota.
- **Reason:** The iDSS architecture review found no route an agent can search without generating answers and spending answer quota. The replay needs checkable citations.
- **Alternatives rejected:** Using `/ask` as the agent's search.
- **Impact on implementation:** Section 6.

### 2026-12-10 — Ingest through the service's own job, with a FlexServ job the user starts

- **Decision (user):** ingest the papers with FlexServ through the service's `process` job (extract, match references,
  cards, embed), not a locally built layer. Because the deployed worker cannot start FlexServ (no refresh token is kept;
  FlexServ and Vista answer 404 on the `portals` tenant), the worker runs from the user's machine and attaches to a
  FlexServ job the user started (`--attach-env`). The fully deployed path (code-flow sign-in with stored refresh tokens,
  FlexServ reachable from `portals`, the worker pod, job submission on) needs its own design and TACC's help.
- **Found and fixed on the way:** the embed step wrote only the database vector table, but live search reads each
  domain's vector file; it now also writes that file. Matched papers now take the list's year and DOI as well as its title.
- **Reference list:** the 360 screened "include" papers, keyed by OpenAlex id; uploads carry that key.
- **Rights (user, 2026-12-10):** acceptable for now because use stays with the user and UT colleagues and no model outside
  TACC sees the text. Conditions: project members are UT people only; only TACC-hosted models (FlexServ on Vista, Tejas)
  process the text; PDFs are the open-access copies OpenAlex names, fetched one at a time with a pause, never through UT's
  library proxy (UT warns automated downloading can suspend access for the whole university). Revisit before adding anyone
  outside UT or any outside model; UT guidance treats a searchable full-text RAG database as needing its own licence review.

## User feedback / decisions

The user asked for this spec on 2026-12-10 ("write the literature companion spec while frames run"). Not yet reviewed.
