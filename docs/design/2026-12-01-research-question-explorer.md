# Research-question explorer: read the notes, break the question down, answer each part, dig deeper

## Status

Approved (2026-12-01), after the design-fit, failure-mode and security reviews.

## Objective

Let a project member ask a broad research question and get a structured, cited answer they can explore. The service first
reads its notes on the papers, then breaks the question down into parts grounded in what those notes say. It answers
each part separately, and the member can then break a part down further or ask follow-up questions.

## User need

- Research questions from literature reviews are broad ("what kinds of user data can a visualization system collect, and
  what can each reveal?"). On 7 Yanez research questions, one written answer covered 0.31–0.37 of the review's checked
  points (plain 0.36, in depth 0.37, combined decomposition 0.31).
- Narrower questions do better: paragraph questions reach 0.60–0.68 judged agreement, and single-paper questions 0.75, or
  0.84 when the right paper is found (verification log, 20 Nov). These are a different measure (agreement on one
  question against its reference answer), so the comparison shows that narrow questions are easier. It does not show
  that answering parts separately recovers the missing points; that is what the answer test below measures.
- How to break a question down is a judgement call, and it matters when reviewing papers. The breakdown should therefore
  be shown to the member, rest on what the notes say, and be editable before it is used.
- Members want to keep going from an answer: open a part, ask what the papers say about a narrower point, see the passages.

## Current code/system summary

- **Paper notes = the paper summary cards already processed** (18–19 Nov; "notes" in this spec always means these cards;
  nothing new is drafted): `cards.py` and `scripts/draft_paper_cards.py`. Each card is one model-written note per paper:
  summary, 3–6 findings each tied to passage ids, a method and setting line, and keywords. The notes come from copyrighted
  text, so they live only in the user-local layer directory or the domain's private storage. All are `candidate` and will
  stay unreviewed: 117 for the visualization literature (`dss`) and 48 for the Walling literature (`edss`).
- **Finding papers by their notes** (`strategies.py`, `cards`): ranks the cards by embedding, reranks up to 128 of them, and
  keeps the top papers. Share of a review's cited papers among the kept papers (verification log, 19 Nov):
  - Yanez: 0.47 keeping 10, 0.56 keeping 15. Yanez papers are hard to reach under every way of representing a paper tried
    (median rank of a cited paper 14–27).
  - Walling: 0.69 keeping 10, 0.79 keeping 15.

  As a search method for answers, this was **not adopted**: it ended 0.05–0.10 below plain reranked search. The explorer
  uses it only to choose which notes the planner reads. Every part answer still searches the whole domain.
- **Planner** (`decomposition.py`, `axis` version): turns a question into its axis plus up to 5 parts with up to 3 facets
  each, from the question alone. It was tuned on Walling and held out on Yanez: 92–95% of parts are the right kind. An
  earlier evidence-first version (`axis_evidence`, one passage line per paper, 1800-token budget) was dropped: plan
  quality 0.57, with 4 of 13 plans unreadable. At the same budget 2 of 7 `axis` plans were also cut off, so part of that
  failure may have been the budget (now 3000).
- **Part answers** (`Decomposer.answer`): one search and one cited answer per part, run in parallel inside an inner
  closure, then a compose step (coverage 0.31; see the 2026-11-30 spec).
- **Service** (`service_api.py`):
  - `POST /domains/{id}/ask` reserves usage before the model call and refunds on failure. Unpublished domains are hidden
    from the `member` role.
  - `_search` loads `cards.json` inline and builds the search strategies on each request.
  - `member_of(role)` (`auth.py`) resolves domain to project on the server and returns 404 to non-members.
  - Store: Postgres and in-memory implementations kept equal. Migrations are in `src/scientific_dss_kag/migrations/`.
- **Review screen** (`service.js`): shows research questions as a tree (question, then kinds, then facets) with editing.
  `add_human_question` creates human-origin questions.

## Proposed design

### Order of work

1. **Planning test** (Tejas, no Vista job, no UI). Shows whether planning from the notes is worth building (test plan).
2. **Answer test** (next FlexServ job), with a budget-matched control.
3. **Build the service and UI**: first ask → papers → breakdown → answers → save, then dig deeper and promote. Both are in
   scope; the order only keeps each step testable.

If the planning test shows the notes add nothing (random papers do as well as retrieved ones), the explorer still ships,
using the `axis` planner from the question alone, and the paper list becomes information only.

### Flow

1. **Ask.** The member types a research question into a new **Explore** tab of a domain.
2. **Read the notes.** The papers whose notes best match the question are picked (15 by default; an **Advanced** setting
   lets the member keep more, up to 30). The member sees the list (title, year, one-line summary) and can remove papers
   or add one by search. No generation call: one embedding call and one rerank call.
3. **Break the question down from the notes.** The planner gets the question plus the kept papers' findings (labels and
   ids only, at most 6 per paper). It returns the axis and up to 5 parts. Each part names the finding ids it rests on and
   has up to 3 facets. A part with no supporting finding is allowed and labelled **"no matching notes; answered from a
   search of the whole domain"**. It is not called a gap, because the notes miss many relevant papers (0.56 kept on Yanez).
4. **Check the breakdown.** The parts are shown as a tree with their supporting-paper counts. The member can rename,
   remove, merge or add parts. Nothing is answered until the member presses **Answer**.
5. **Answer each part**, one request per part, in parallel from the browser. Each part's search starts from the cited
   findings' passages, then runs a normal whole-domain search for the part question, at most 10 passages, one per paper
   first. The answer is 2–5 sentences with numbered citations. There is no combined rewrite.
6. **Dig deeper**, per part:
   - **Break down further**: the part's facets become sub-parts, one level deep, answered the same way.
   - **Ask a follow-up**: a free question about that part, at most 5 per part. It searches the part's papers first, then
     the domain.
   - **Show the evidence**: each citation opens its passage (existing endpoint), and each paper shows its note.
7. **Optional overview**: a button writes a 3–5 sentence overview from the part answers. It is shown above them, never
   instead of them, and is off by default.
8. **Save and reopen.** The exploration is saved to the project. Every project member can see it. Its creator or a project
   admin can delete it.
9. **Make it a research question.** Any member can turn the breakdown into a research question in the review set. It
   enters unreviewed and goes through the normal review.

### Code changes (reuse, not duplication)

- `decomposition.py`:
  - `Decomposer.answer_part(part, seed_passages=())` becomes a public method, and `answer` calls it.
  - `plan(question, notes=None)`; `notes` is a new entry in `PLAN_VARIANTS` beside `axis`.
  - `parse_plan` is extended to read finding ids.
  - `compose` stays and is used only by the overview.
  - A follow-up is `answer_part` with a free question and the part's papers as the seed.
- `cards.py`: `findings_digest(cards)` returns labels and ids only.
- `service_api.py`: shared helpers `_cards(retriever)` and `_strategies(retriever, models)`, used by `ask` and the
  explorer. Every generation endpoint uses the `VectorsNotReady` guard and the 503 mapping.

### Prompt changes

- Planner version `notes`: the axis rules unchanged, plus "group these findings into parts; each part names the finding ids
  it uses; add a part with no findings only for an aspect the question names explicitly". The example stays the
  soil-moisture one, outside both gold reviews.
- Part prompt: the existing part instructions, with a 2–5 sentence limit.
- The question, member-edited labels and facets, follow-up text and card text are each placed in a delimited data block,
  with an instruction to ignore instructions inside them. Citations are accepted only from the retrieved passages.

## Files likely affected

- `src/scientific_dss_kag/decomposition.py`, `cards.py`, `service_api.py`, `store.py` (both implementations), `gate.py`
  (promoted questions count as unreviewed).
- `src/scientific_dss_kag/migrations/004_explorations.sql` (also allows `cards.json` in `layer_documents`);
  `repository.py` (layer cards).
- `static/service.html`, `service.js`, `service.css`: Explore tab.
- `scripts/eval_plans.py` (notes conditions) and `scripts/eval_decomposition.py` (budget-matched arms, per-part scoring).
- Tests: `tests/test_decomposition.py`, `tests/test_cards.py`, `tests/test_service_api.py`, `tests/test_store.py`,
  `tests/test_auth.py`.

## API/schema changes

All routes use `member_of("member")` and look up rows by project (taken from the membership check, never from the
request), domain and id together. A mismatch returns 404. Exploration and part ids are random UUIDs. Unpublished domains
follow the `ask` rule. Every route is audited (`store.audit`) without question or answer text.

| Method and path | Does | Calls reserved |
|---|---|---|
| `POST /domains/{id}/explorations` | create from a question; returns the kept papers and their notes | 0 |
| `PATCH /domains/{id}/explorations/{eid}` | change the paper list | 0 |
| `POST …/{eid}/plan` | break down from the notes | 1 |
| `PUT …/{eid}/parts` | save the edited breakdown; parts whose question changed are marked stale | 0 |
| `POST …/{eid}/parts/{pid}/answer` | answer one stored part (the question is read from the store, never from the request) | 1 |
| `POST …/{eid}/parts/{pid}/expand` | facets become sub-parts (one level); each is answered by its own `answer` call | 0 |
| `POST …/{eid}/parts/{pid}/followups` | answer a follow-up (at most 5 per part) | 1 |
| `POST …/{eid}/overview` | optional overview | 1 |
| `GET /domains/{id}/explorations[/{eid}]` | list and reopen | 0 |
| `DELETE …/{eid}` | delete (creator or project admin) | 0 |
| `POST …/{eid}/promote` | any member: create an unreviewed research question; repeat calls return the same question | 0 |

**Usage:**
- The usage kind is `explore`, with its own daily limit, so exploring does not use up the plain-ask allowance.
- Calls are reserved before each model call and refunded when that call fails, as `ask` does.
- Each user may run at most 5 model requests at once.
- Re-answering a part means pressing **Answer** again on it; each press reserves one call.

**Limits** (server side):
- Up to 5 parts, 3 facets per part, and 1 level of breaking down.
- Up to 5 follow-ups per part.
- Lengths are capped with request-model limits, as `AskRequest` does: question 1,000 characters, label 120, follow-up 1,000.
- Up to 50 explorations per user per domain.
- Up to 10 promotions per user per day.

**Tables** (one row per part, so parallel answers never overwrite each other):
- `explorations`: id, project_id, domain_id, created_by, question, papers (ids), axis, status (papers_chosen, planned,
  answering, done), promoted_question_id, created and updated times. Indexed on (project_id, domain_id) and created_by.
- `exploration_parts`: id, exploration_id, parent_id, kind (part, subpart, followup), position, label, question, facets,
  finding_ids, status (pending, running, answered, failed, stale), answer text (capped at 2,000 characters), cited
  evidence ids, failure code, created and updated times.

**What is stored:**
- Notes and passages are referenced by id, never copied, because passages are served live by the member-only endpoint.
  Model-written answer text is stored as the member's working record, like asked answers.
- Rows are deleted with their domain or project. Nothing from these tables is written to `experiments/results/` or git.

**Promote:**
- Uses `put_question` with `question_set='research'` and `origin='human'`, following `add_human_question`.
- The axis becomes the question, the parts its kinds, and the facets their sub-questions, mapped onto the existing tree in
  `gate.py`.
- It copies question text only, never answers or notes, and stores `proposed_by` and the source exploration.
- Duplicates of an existing question text are refused.
- Promoted questions count as unreviewed in the gate and in `publish_check` until a reviewer accepts them. They can be
  filtered in the review screen.

## Data flow

Question → notes search (embed, rerank) → kept papers → planner (question + finding labels and ids) → parts with finding
ids → member edits → per part, one request each: passages of the cited findings + whole-domain search → part answer
(cited) → part row. Follow-ups: the part's papers first, then a domain search → answer → follow-up row under the part.

## Risks and tradeoffs

- **The notes are unreviewed model text** (decision below). A wrong finding can become a confident part, because parts cite
  finding ids. Mitigations:
  - Notes shape only the breakdown; answers cite passages.
  - The notes behind each part are shown.
  - Finding ids are checked against the stored cards when saved and when used.
- **The notes miss papers.** On Yanez, 15 kept papers include only 56% of the review's cited papers. Plans may lean toward
  whatever was retrieved rather than the question's axis. Part answers still search the whole domain, and the
  "no matching notes" label avoids calling a missed topic a gap. The planning test measures this directly.
- **Evidence-first planning failed before**, and its failure is not explained: content or budget. The planning test
  includes `axis_evidence` at the new budget as a control.
- **Held-out reuse.** Yanez is the only scored set for answers and was already the held-out set for the planner. Tuning
  happens on Walling only. Yanez planning is measured once and is not used to change prompts.
- **Endpoint limits.** The FlexServ client once ran out of requests at 27–47 requests per question. Single-part requests
  and the 5-at-once cap per user keep each request small.
- **Domains without notes** fall back to the `axis` planner, and the UI says so.
- **The deployed service has no cards yet** (checked 2026-12-01, read-only query). `dss-viz`, `edss-dev` and `vbd` have no
  `cards.json`. The shared layers `dss` and `edss`, which hold the papers, have only `layer.json`, `corpus.json`,
  `entities.json` and `links.json`, and the `layer_documents` table does not allow `cards.json` at all. The cards are
  layer data, shared by every domain that searches the layer, so:
  - migration 004 also allows `cards.json` in `layer_documents`;
  - the repository and `_cards()` read the cards of the domain's layers as well as its own.

  Uploading the local cards (117 `dss`, 48 `edss`) to the deployed database is an external write. It is asked before it
  is done, at deploy time.
- **Copyright**: notes and passages stay in private storage, are shown only to project members, and are stored in the new
  tables by id only.
- **Abuse of promotion by any member**: daily cap, duplicate refusal, unreviewed status, filtering and bulk reject in the
  review screen.

## Alternatives considered

- **One combined answer from the parts** (2026-11-30): coverage 0.31 against 0.36. Kept only as the optional overview.
- **Plan from the question alone** (`axis`): the fallback, and the shipped planner if the notes test fails.
- **Plan from raw passages** (`axis_evidence`): dropped earlier; rerun once as a control.
- **Answer immediately without showing the breakdown**: faster, but the breakdown is the member's judgement call.
- **No saving, a stateless first version** (failure-mode review): rejected because saving, reopening and promotion are
  requested. The one-row-per-part design removes the concurrency risk that motivated it.
- **Whole-row JSON for answers**: rejected, because parallel part answers would overwrite each other.

## Test plan

**Planning test** (Tejas; `eval_plans.py`).
- Planners: `notes` against `axis`, plus `axis_evidence` at 3000 tokens as a control.
- Papers given to `notes`, three ways:
  - **retrieved**: the 15 papers chosen by their notes;
  - **oracle**: the review's own cited papers;
  - **random**: 15 random papers.
- Sets: Walling (13 questions; 3 have no ingested papers and are reported separately) for tuning; Yanez (7) once.
- Report: on the axis, distinct, covers, readable plans, the share of parts citing at least one of the review's papers, and
  the share of the review's papers reached by the part searches.
- Reading:
  - If random matches retrieved, the notes add nothing, and the `axis` planner ships.
  - If oracle beats retrieved by a lot, finding the papers is the bottleneck.

**Answer test** (next FlexServ job; `eval_decomposition.py`, Yanez).
- Arms, scored on the unedited plan:
  - **part answers**;
  - **plain** and **in depth** with the same total passages (about 50), the same total length cap and the same number of
    calls.
- 3 repetitions.
- Gate: part answers beat both budget-matched arms by at least 0.05 coverage, and win on more questions than they lose.
- Diagnostics: coverage per 100 words, and the original single-answer plain and in-depth results.

**Unit and service tests.**
- Notes digest: labels and ids only, at most 6 per paper and 30 papers.
- Plan parsing: unknown finding ids are dropped; parts with no notes are labelled.
- `answer_part`.
- Fallback to `axis` without cards.
- Store round trip in both implementations, including parallel part writes.
- Access: for every endpoint, a non-member gets 404, and a member of another project gets 404 on this project's
  exploration and part ids.
- Usage: reserve and refund per call; the 5-at-once cap; follow-up and depth caps; length caps.
- Promote: idempotent, refuses duplicates, and counts as unreviewed in the gate.
- Delete permissions.
- A test that results files hold no model text.

**UI.** Screenshots of each step on the deployed domain, signed in as a member and as a non-member.

## Documentation plan

- `docs/verification.md`: both tests' results.
- `README`: the service section on the Explore tab.
- DSO-Architecture service page: the new endpoints and the `explore` usage limit variable.

## Rollout/rollback plan

Build on a new branch from `decomposition-mode`. The Explore tab ships beside an unchanged Ask tab. Migration 004 only
adds tables. Rollback: hide the tab and leave the tables in place.

## Open questions

1. Daily `explore` limit per user and per project: to set before production (user, 2026-12-01). Proposed: about 20
   explorations' worth (140 calls) per user per day.

## Decisions

- 2026-12-01: answer each part separately and show the hierarchy; no combined rewrite as the main output (combined 0.31
  against plain 0.36).
- 2026-12-01: the breakdown is shown and editable before answering, because breaking a question down is a judgement call.
- 2026-12-01: read the notes on the papers before breaking the question down (user direction).
- 2026-12-01: the notes are the processed paper summary cards, used unreviewed; no card review step or screen.
- 2026-12-01: 15 papers by default; an advanced setting keeps more, up to 30.
- 2026-12-01: any project member can turn an exploration into a research question; it enters unreviewed.
- 2026-12-01 (reviews): one row per part; `explore` usage kind with per-call reservation and refund; project-scoped
  lookups with random ids; ids stored instead of copied text; delete by creator or admin; promote idempotent, capped and
  unreviewed; planning test with retrieved, oracle and random papers before building; answer test against
  budget-matched plain and in-depth; the "not covered" label renamed to avoid calling missed papers a gap.
- 2026-12-01: spec approved by the user after the deployed-cards check; the daily limit is deferred to before production.
- 2026-12-01: cards are stored as layer documents (new migration), not copied into each domain.
- 2026-12-01: corrected an error in the first draft, which quoted the Walling figures (0.69 / 0.79) as Yanez figures.
  Yanez is 0.47 / 0.56.

## User feedback / decisions

- 2026-12-01: "So our design should use a research question, break it down and answer, then give the user the ability to
  ask more questions and dig deeper."
- 2026-12-01: "Ask research question. Review our notes on the papers. Then break down the questions."
- 2026-12-01: "Paper notes are the paper summary cards we processed." "They won't be reviewed."
- 2026-12-01: "Anyone should be able to set up a research question." "Let the member choose if they need more as an
  advanced [setting]."
- 2026-12-01: "[The daily allowance] can be done later before production." "Check this, then I approve."
