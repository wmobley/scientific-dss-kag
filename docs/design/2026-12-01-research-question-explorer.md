# Research-question explorer: break the question down, attach the notes, answer each part, dig deeper

## Status

Implementing (2026-12-01): service, store, migration and Explore tab built on branch `explorer`; answer test and deploy pending.

## Objective

Let a project member ask a broad research question and get a structured, cited answer they can explore. The service first
breaks the question down from the question itself, then attaches its notes on the papers (the summary cards) to each
part, so the member sees which papers back each part. It answers each part separately, and the member can then break a
part down further or ask follow-up questions.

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
  uses it only to pick which papers' notes are shown beside each part. Every part answer still searches the whole domain.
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

1. **Planning test** (Tejas): done 2026-12-01. Planning from the notes was worse than planning from the question (see
   Decisions), so the breakdown comes first and the notes are attached to its parts.
2. **Answer test** (next FlexServ job), with a budget-matched control.
3. **Build the service and UI**: first ask → breakdown → notes per part → answers → save, then dig deeper and promote.
   Both are in scope; the order only keeps each step testable.

### Flow

1. **Ask.** The member types a research question into a new **Explore** tab of a domain.
2. **Break the question down.** The `axis` planner splits the question into its axis and up to 5 parts with up to 3
   facets each, from the question alone. One generation call.
3. **Check the breakdown.** The parts are shown as a tree. The member can rename, remove, merge or add parts.
4. **Attach the notes.** For each part, the papers whose summary cards best match the part question are attached (5 by
   default; an **Advanced** setting shows more, up to 15). Each shows its title, year, card summary and findings. No
   generation call: one embedding call for the domain's cards and one rerank call per part. The member can remove an
   attached paper. Attaching runs again when a part's question changes. Nothing is answered until the member presses
   **Answer**.
5. **Answer each part**, one request per part, in parallel from the browser. Each part runs a normal whole-domain
   search for the part question (at most 10 passages, one per paper first), the same search the decomposition tests
   used; the attached papers do not restrict it. After answering, each attached paper is marked as **cited** or
   **not cited** by the answer, and a part whose answer cites none of its attached papers says so. The answer is 2–5 sentences with numbered citations. There is no combined rewrite.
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
  - The explorer plans with `axis`. The `notes` planner (`plan(question, notes=...)`) stays as an evaluated, unused
    version, like `axis_lean`.
  - `compose` stays and is used only by the overview.
  - A follow-up is `answer_part` with a free question and the part's papers as the seed.
- `strategies.py`: `rank_papers_by_cards` (extracted from the cards strategy, done) picks the attached papers per part.
- `service_api.py`: shared helpers `_cards(retriever)` and `_strategies(retriever, models)`, used by `ask` and the
  explorer. Every generation endpoint uses the `VectorsNotReady` guard and the 503 mapping.

### Prompt changes

- Planner: `axis`, unchanged. Card text never goes into the planning prompt.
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
| `POST /domains/{id}/explorations` | create from a question | 0 |
| `POST …/{eid}/plan` | break the question down (`axis` planner) | 1 |
| `PUT …/{eid}/parts` | save the edited breakdown; parts whose question changed are marked stale and re-attached | 0 |
| `POST …/{eid}/parts/{pid}/notes` | attach the best-matching papers' cards to a part (`count` 1–15, default 5) | 0 |
| `PATCH …/{eid}/parts/{pid}` | remove an attached paper | 0 |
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
- `explorations`: id, project_id, domain_id, created_by, question, axis, status (planned, answering, done), promoted_question_id, created and updated times. Indexed on (project_id, domain_id) and created_by.
- `exploration_parts`: id, exploration_id, parent_id, kind (part, subpart, followup), position, label, question, facets,
  attached paper ids, cited flags per attached paper, status (pending, running, answered, failed, stale), answer text (capped at 2,000 characters), cited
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

Question → `axis` planner → parts → member edits → per part: cards ranked against the part question (embed, rerank) →
attached papers → per part, one request each: whole-domain search → part answer (cited) → attached papers marked cited
or not → part row. Follow-ups: the part's attached papers first, then a domain search → answer → follow-up row under the
part.

## Risks and tradeoffs

- **The notes are unreviewed model text** (decision below). They no longer shape the breakdown or the answer: they are
  shown beside each part, and answers cite passages. A wrong card can only mislead a reader who trusts the card over
  the cited passages.
- **The attached papers can miss relevant ones** (card matching keeps about half of a review's papers on Yanez). They are
  shown as "papers whose notes match this part", not as the evidence; answers search the whole domain, and the cited
  or not-cited marks show where the answer drew on other papers.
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
- **Read the notes first, then break down** (`notes` planner, the user's first direction): tested 2026-12-01 and
  rejected. Plans from matched cards were no better than from random cards and drifted off the question's axis.
- **Plan from raw passages** (`axis_evidence`): unreadable on 4 of 13 questions even at 3,000 tokens; dropped.
- **Answer immediately without showing the breakdown**: faster, but the breakdown is the member's judgement call.
- **No saving, a stateless first version** (failure-mode review): rejected because saving, reopening and promotion are
  requested. The one-row-per-part design removes the concurrency risk that motivated it.
- **Whole-row JSON for answers**: rejected, because parallel part answers would overwrite each other.

## Test plan

**Planning test** (Tejas; `eval_plans.py`): done 2026-12-01 on Walling; see `docs/verification.md` and Decisions.

**Attached papers** (cheap, no generation): for each part of the `axis` plans on both reviews, the share of parts whose
attached papers include one of the review's cited papers, with 5 and 15 attached, against 5 random papers.

**Answer test** (next FlexServ job; `eval_decomposition.py`, Yanez).
- Arms, scored on the unedited plan:
  - **part answers**;
  - **plain** and **in depth** with the same total passages (about 50), the same total length cap and the same number of
    calls.
- 3 repetitions.
- Gate: part answers beat both budget-matched arms by at least 0.05 coverage, and win on more questions than they lose.
- Diagnostics: coverage per 100 words, and the original single-answer plain and in-depth results.

**Unit and service tests.**
- Attaching: papers per part bounded 1–15; re-attached when a part question changes; cited and not-cited marks.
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
- 2026-12-01: read the notes on the papers before breaking the question down (user direction). Superseded after the
  planning test (below).
- 2026-12-01: the notes are the processed paper summary cards, used unreviewed; no card review step or screen.
- 2026-12-01: 15 papers by default; an advanced setting keeps more, up to 30. Superseded the same day: papers are now
  attached per part, 5 by default and up to 15 in the advanced setting.
- 2026-12-01: any project member can turn an exploration into a research question; it enters unreviewed.
- 2026-12-01 (reviews): one row per part; `explore` usage kind with per-call reservation and refund; project-scoped
  lookups with random ids; ids stored instead of copied text; delete by creator or admin; promote idempotent, capped and
  unreviewed; planning test with retrieved, oracle and random papers before building; answer test against
  budget-matched plain and in-depth; the "not covered" label renamed to avoid calling missed papers a gap.
- 2026-12-01: spec approved by the user after the deployed-cards check; the daily limit is deferred to before production.
- 2026-12-01: cards are stored as layer documents (new migration), not copied into each domain.
- 2026-12-01: corrected an error in the first draft, which quoted the Walling figures (0.69 / 0.79) as Yanez figures.
  Yanez is 0.47 / 0.56.

- 2026-12-01: planning test on Walling (13 questions). Question-only `axis` planner: quality 0.75, parts on the axis
  0.95. Notes planner: 0.56 / 0.66 with matched cards, 0.61 / 0.72 with the review's own papers, 0.56 / 0.63 with random
  cards. Matched cards did no better than random ones, the condition fixed beforehand for "the notes add nothing".
  Decision (user): break down first with `axis`, then attach the cards to each part.

- 2026-12-01, deviations found while building:
  - Part answers use the existing written-answer prompt unchanged. There is no added 2–5 sentence limit, and answers are
    capped at 4,000 characters, the existing written-answer limit, not 2,000.
  - A follow-up searches the whole domain for its own question. It does not search the part's papers first; that needs a
    source-restricted search the service does not have yet.
  - The 5-at-once cap per user is per service process; the API runs as one process today.
  - Explorations are kept when their creator leaves the project, because they are shared project work. They go with
    their domain or project.
  - A promotion counts 1 toward the user's daily call total (usage kind `promote`, at most 10 a day).
  - "Break down further" answers the new narrower questions at once from the interface (one call each), because that is
    what pressing it means.
  - Attaching cards uses the re-scorer only, with no embedding step, because the search pod embeds on a CPU (270 s for
    16 cards). This covers up to 128 cards per layer set; a layer with more cards needs its card vectors seeded first,
    like passage vectors.

## User feedback / decisions

- 2026-12-01: "So our design should use a research question, break it down and answer, then give the user the ability to
  ask more questions and dig deeper."
- 2026-12-01: "Ask research question. Review our notes on the papers. Then break down the questions."
- 2026-12-01: "Paper notes are the paper summary cards we processed." "They won't be reviewed."
- 2026-12-01: "Anyone should be able to set up a research question." "Let the member choose if they need more as an
  advanced [setting]."
- 2026-12-01: "[The daily allowance] can be done later before production." "Check this, then I approve."
- 2026-12-01: "Yes, break down first, then attach the cards."
