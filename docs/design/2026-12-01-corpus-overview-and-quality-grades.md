# Corpus overview and quality grades for the papers behind each research question

## Status

Implementing (2026-12-01): revision 3 (spot-check in the site) approved by the user and built on branch `label-review`
(not committed): migration 005, `label_check.py` routes, the Review tab's "Labels to check" section, second design run on
the cards. Phase 1a was merged (PR #26) and deployed (`sha-b3e7d69`); before revision 3 it was built on branch `corpus-overview`:
OpenAlex metadata and study design drafted for all 165 papers; spot-check sheets drawn; interface panel built. Waiting on
the two-person design spot-check, then upload and deploy. Phase 1b (quality grades) not started.

## Objective

When the Explore tab attaches papers to a part of a research question, also show what kind of evidence those papers are
and how well each one reports its work:

1. **A descriptive overview** of the attached papers: counts by year, venue, country and study design.
2. **Quality grades for each paper**: a short, field-neutral checklist graded yes / partly / no / not applicable, shown as a
   table, with each grade pointing to the passages it rests on.
3. **A spot-check** of the model-drafted labels (design, quality) by two people before they are shown.

Delivered in two phases: **1a** the overview (metadata from OpenAlex plus design), **1b** the quality grades once they
pass the spot-check.

## User need

- Standard systematic reviews report a descriptive layer (study characteristics, publications by year, venue, country,
  design) and quality grades for each study *before* the synthesis. The two gold reviews do neither: Yanez (2024) gives a
  flow diagram and a paper × category coding table but no counts of its own corpus and no grading; Walling &
  Vaneeckhaute (2020) gives a few corpus figures (grey literature 7–8%, 97% from 1980–2018) and no grading. (Reading of
  both methods sections, 1 Dec.)
- A member reading an Explore answer cannot currently tell whether a part rests on six controlled experiments from the
  last five years or on three position papers from the 1990s.
- The gold reviews report none of these numbers, so they cannot be scored against them. Trust has to come from a human
  spot-check (labels drafted by a model) or from the metadata source (OpenAlex).

## Current code/system summary

- **Paper metadata** (`data/knowledge/<layer>/corpus.json`, `sources[]`): `year` present for 117/118 `dss` and 48/48
  `edss` papers. **`venue` mostly holds a document type, not a venue**: in `dss`, "conference-paper" 39 and "article" 34
  of 118; in `edss`, "article" 39, "review" 3, "conference-paper" 3 of 48. No country. **Every paper has a DOI** (118/118,
  48/48).
- **Affiliations in the stored text**: affiliation-like words (University, Institute, country names) appear in the first
  2,500 characters of only 77/118 `dss` and 41/48 `edss` papers. Model-extracted countries would have large gaps.
- **OpenAlex** is already used by `scripts/pull_references.py` (GET only, generic client name, to `api.openalex.org`).
  An OpenAlex work record gives the publication venue and, for each author, institutions with a country code.
- **Paper summary cards** (`cards.py`, `scripts/draft_paper_cards.py`; 117 `dss`, 48 `edss`, all `candidate`): summary,
  findings tied to passage ids, a free-text `method_setting` line, keywords. The `method_setting` line starts with a
  study type in most cards (`dss`: controlled experiment 42, user study 12, system paper 11+; `edss`: mostly review
  papers). `draft_paper_cards.select_passages` takes the first 30% and last 30% of passages plus passages that start with
  abstract / introduction / conclusion / discussion / summary, stopping at 24,000 characters. **It does not aim at method
  or results passages, and the cap can cut the closing part.**
- **Cards in the service**: `explorer._cards` merges the domain's `cards.json`, then each visible layer's, first
  `source_id` wins, and returns bare card dicts (top-level keys of the documents are dropped). `cards.load_cards` also
  returns only the card list. `card_text` (used by the re-scorer in `_attach`) joins title, summary, findings,
  method line and keywords.
- **Uploading cards**: deployed layers hold `cards.json` in `layer_documents`. There is no committed upload script (the
  project index lists `scripts/upload_cards.py`, which is not in the repo; the 1 Dec upload was done from a scratch
  script).
- **Explore tab** (`explorer.py`, `ExplorationPage.tsx`): `_view` returns per attached paper `title`, `year`, `summary`
  and up to 6 finding labels. Passages open through `GET /domains/{id}/passages/{evidence_id}` (member role).
- **Interface**: React + Tailwind, no chart library.

## Proposed design

### A1. Metadata from OpenAlex (no model)

`scripts/fetch_paper_metadata.py`: for each paper, one OpenAlex lookup by DOI (batched, up to 50 DOIs per request, GET
only, generic client name, polite pause between requests). Writes onto each card:

- `venue`: the OpenAlex primary source name (journal or conference).
- `countries`: distinct country codes over all authors' institutions.
- `first_author_country`: the first author's institution country (first institution listed).
- `metadata_origin`: `{"source": "openalex", "work_id", "fetched"}`.

Missing values stay empty and are counted. Venue names are kept as OpenAlex gives them; the script reports near-duplicate
venue names (same text after lower-casing and removing punctuation and years) for a by-hand mapping, if any.

### A2. Study design and quality (drafted offline by a model)

New card fields, drafted once per paper:

- `design`: one value from `DESIGNS` = controlled experiment · observational or field study · survey or questionnaire ·
  case study · qualitative study · system or tool paper · modelling or simulation · review · theory or position paper ·
  other.
- `quality`: `{item: {"grade": "yes"|"partly"|"no"|"na", "passages": [1–3 passage ids]}}` for the five `QUALITY_ITEMS`:

  | Key | Item | Question |
  |---|---|---|
  | `aim` | Aim stated | Is the question or aim stated clearly? |
  | `method_fit` | Method fits the aim | Can the design answer the stated question? |
  | `data` | Data described | Is who or what was studied described (sample, participants, data sets, study area; for a review, the search and selection)? |
  | `checked` | Results checked | Are results tested against something (statistics, baseline, validation data, user evaluation; for a review, how studies were appraised or combined)? |
  | `limitations` | Limitations stated | Does the paper say what its results do not show? |

  Borrowed loosely from the two screening questions of the Mixed Methods Appraisal Tool and the Critical Appraisal Skills
  Programme checklists. It grades **reporting completeness and fit**, not whether the findings are true.
- `descriptors_origin`: `{"model", "prompt_sha256", "drafted", "passages_shown", "passages_total", "cut"}`.

`DESIGNS`, `QUALITY_ITEMS` and `GRADES` are constants in `cards.py`, shared by the scripts, the validator, `_view`, and
mirrored in `ui/src/lib/api-types.ts`.

**Passage selection** (new `descriptor_passages` in `cards.py`, not the card selector): the first 3 passages, then passages
whose text starts with or contains a method / results / evaluation / participants / study area / data / validation /
limitations heading word, then evenly spaced passages from the rest of the paper, to 24,000 characters. The selection is
spread over the whole paper rather than cut at the end. `passages_shown`, `passages_total` and `cut` are recorded.

**Drafting script** `scripts/draft_card_descriptors.py`: one model call per paper on Tejas, returning `design` and
`quality` as JSON. It **adds fields to existing cards only** (summaries and findings untouched); validates the reply
(design in the list, grades in the set, passage ids among those shown; up to 2 retries on unusable JSON, failures
counted); keeps under the shared limit of 100 calls per minute; skips drafted cards unless `--redo`. 165 calls for both
layers, plus retries.

**Descriptors never enter `card_text`**, so ranking and the attach step are unchanged (tested).

### B. Overview in the Explore tab (no model calls)

- `_cards` tags each merged card (on a copy) with the checks of the document it came from: `card["_checked"] =
  doc.get("descriptors_checked") or {}`. A paper's descriptors and its checks therefore always come from the same
  document.
- `_view` adds to each attached paper `venue`, `countries`, `first_author_country` (OpenAlex values, falling back to the
  source's `venue` only when it is not a document type), and **only those model-drafted fields whose check passed for the
  current prompt and model**: `design` and `quality`. A failed, stale or missing check means the field is left out of the
  response. Quality passage ids not in the domain's passages are dropped.
- Counts come from a pure function in `ui/src/lib/paperCounts.ts` (not inside the component), deduplicating papers by
  `source_id` for the whole-exploration overview:
  - **Per part**, an "About these papers" panel (collapsed by default). **Below 10 papers, counts are shown as a plain
    list** ("controlled experiment: 4"); bars only from 10 papers. Venue and country show the top 5 plus "other" only
    from 10 papers.
  - **Country** shows first-author country by default, with a toggle to "any author" (then the panel says totals can
    exceed the paper count).
  - **Quality table**: header "Reporting completeness". One row per paper, one cell per item showing **Y / P / N / n.a.**
    as text as well as colour (readable without colour). Not drafted shows "–". Rows keep the attach order; no sorting or
    summing by grade. Clicking a cell opens the cited passages; a passage that is gone (404) shows "passage no longer
    available".
- Every count says how many papers it covers ("design known for 14 of 15").
- Bars are plain Tailwind `div`s: no new dependency.

### C. Spot-check in the site (revision 3: "Labels to check" in the Review tab)

The spot-check runs in the Review tab, per domain, with the same two-person pattern as question review. No sheets, no
scoring script, no re-upload to switch a field on.

- **Sample**: any reviewer draws the sample (`POST /domains/{id}/labels/{field}/sample`). The service takes up to 40
  cards visible to the domain whose field is drafted, stratified by source document and drafted value (every stratum gets
  up to 2, the rest in proportion), with a fixed seed, and stores it with the model and prompt hash of the drafts. If the
  cards are re-drafted with another model or prompt, the sample is stale and can be redrawn (its reviews are cleared).
- **Blind review**: each reviewer sees the paper's title, year, venue, summary and a DOI link, and picks a value (or leaves
  a note). They do not see the model's value or the other reviewer's until **two different reviewers** have submitted for
  that paper. A third review of a paper is refused (two people have already reviewed it).
- **Agreed value**: two matching reviews agree automatically; when they differ, any reviewer settles it after
  discussion. Settling is only possible once both reviews are in.
- **Report** (computed live): person vs person, model vs agreed value, model run 1 vs run 2 (from `descriptors_rerun`
  on the cards, drafted with `draft_card_descriptors.py --rerun`); raw agreement with a Wilson interval and Gwet's AC1
  with a bootstrap interval; "complete" when every sampled paper has an agreed value. Pass mark: model vs agreed value
  ≥ 0.80 for design (quality items ≥ 0.70 as met / not met / na, when phase 1b adds them).
- **Show / hide**: when the check is complete and passes, **any reviewer** can turn the field on for the domain
  (`POST /domains/{id}/labels/{field}/show`). The decision is stored in the database with the model and prompt hash and a
  snapshot of the report; `_view` then includes the field. Hiding is always allowed. A re-draft makes the decision stale
  (model or prompt no longer match), so the field is hidden until checked again.
- Phase 1a covers `design`; the routes take the field name so phase 1b can add `quality`.

## Files likely affected

- `scripts/fetch_paper_metadata.py` (new): OpenAlex venue and countries.
- `scripts/draft_card_descriptors.py` (new): design and quality drafting.
- `src/scientific_dss_kag/label_check.py` (new, revision 3): sampling, agreement statistics, the report, and the label
  routes. `migrations/005_label_checks.sql` (new): `label_checks` and `label_reviews`. `deploy/db-grants/grants.sql`:
  API grants on both. `ui/src/pages/ReviewPage.tsx` and a new labels component: the "Labels to check" section.
  (`scripts/spot_check_descriptors.py` from phase 1a is removed: superseded.)
- `scripts/upload_cards.py` (new, committed): uploads a layer's `cards.json` to `layer_documents`, keeping top-level keys.
- `src/scientific_dss_kag/cards.py`: `CARD_FIELDS` gains `venue`, `countries`, `first_author_country`, `metadata_origin`,
  `design`, `quality`, `descriptors_origin`; constants `DESIGNS`, `QUALITY_ITEMS`, `GRADES`; `descriptor_passages`;
  validation; a loader that also returns `descriptors_checked`.
- `src/scientific_dss_kag/explorer.py`: `_cards` tagging, `_view` fields and check filtering.
- `ui/src/lib/api-types.ts`, `ui/src/lib/paperCounts.ts` (new), `ui/src/components/evidence/PaperOverview.tsx` (new),
  `ui/src/pages/ExplorationPage.tsx`.
- Tests: `tests/test_explorer.py` (fields, check filtering, stale checks, domain-vs-layer cards, missing passage ids),
  tests for the validator, the passage selector, the OpenAlex parser (recorded response, no network) and the scorer;
  `ui/src/lib/paperCounts` tests; `ui/src/pages/pages.test.tsx` fixtures with the optional fields.
- Docs: `docs/verification.md`; DSO-Architecture service page (response shape, OpenAlex dependency).

## API/schema changes

- Revision 3 adds **migration 005**: `label_checks` (one row per domain and field: the sample, seed, model, prompt hash,
  shown, report snapshot, who and when) and `label_reviews` (one row per domain, field, paper, kind `review` or `settle`,
  and reviewer). Down: `DROP TABLE label_reviews; DROP TABLE label_checks;`. Descriptor fields still live in `cards.json`.
- New routes (reviewer role): `GET /domains/{id}/labels/{field}`; `POST .../sample`; `PUT .../papers/{source_id}`
  (review); `PUT .../papers/{source_id}/settle`; `POST .../show`.
- Every route returning the exploration view: each `parts[].attached[]` gains `venue` (string|null), `countries`
  (string[]), `first_author_country` (string|null), and, when checked, `design` (string) and `quality`
  (`{aim|method_fit|data|checked|limitations: {grade, passages[]}}`). Additive; old clients ignore them.

## Data flow

DOI → OpenAlex (GET) → venue and countries on the local card. Paper passages → `descriptor_passages` →
`draft_card_descriptors.py` (one Tejas call per paper) → design and quality on the local card → 40-paper sheets → two
reviewers → consensus → scorer → `descriptors_checked` in `cards.json` → `upload_cards.py` (user runs; live write) →
`_cards` / `_view` read live, leaving out unchecked fields → `paperCounts.ts` → panel.

## Risks and tradeoffs

- **Model labels can be wrong with confidence.** The spot-check measures it; passage ids let a reader check any grade;
  unchecked labels are not shown.
- **40 papers give provisional pass marks** (about ±14 points). Stated in the result; a larger check can follow if the
  feature is used.
- **A field-neutral checklist is coarse.** It will not match an expert's appraisal of, say, a hydrological model's
  calibration. Stated in the interface.
- **Grades invite ranking.** No sorting or totals; header says "Reporting completeness"; Y/P/N text.
- **Small numbers.** Lists instead of bars below 10 papers.
- **OpenAlex gaps or errors** (missing institutions, wrong venue for conference papers). Counted and shown as unknown;
  near-duplicate venues reported.
- **Model cost.** 165 Tejas calls (+ retries) once, plus 40 for the stability run. The interface makes no model calls.
- **Copyright.** Descriptors are labels plus passage ids and live with the cards (private storage, never committed).
  Spot-check sheets stay in `work/` (git-ignored); committed results hold ids and labels only.

## Alternatives considered

- **Country from the paper text by the model.** Affiliation text is missing from the opening of about a third of `dss`
  papers. Replaced by OpenAlex (revision 2).
- **Venue from `corpus.json`.** Mostly a document type. Replaced by OpenAlex (revision 2).
- **Classify design from the `method_setting` line by keyword rules.** Misses mixed lines. Kept as a cross-check in the
  scorer.
- **Grade live in the Explore tab.** A model call per paper per exploration, with differing grades. Rejected.
- **Design-specific appraisal tools** (Cochrane risk of bias, Newcastle–Ottawa). Do not cover system papers or reviews.
- **Plain Cohen's kappa as the gate.** Unstable when one grade dominates. Replaced by raw agreement plus Gwet's AC1
  (revision 2).
- **Spot-check inside the Review tab.** Larger build; local sheets first.
- **A chart library.** Not needed; would need approval.

## Test plan

- Unit: descriptor validation; passage selector covers the middle of a long paper and records `cut`; OpenAlex parser on
  recorded responses; `_view` with passed, failed, stale and missing checks, domain cards overriding layer cards, quality
  ids not in the domain dropped; `card_text` unchanged by descriptors; scorer agreement and AC1 on a hand-made sheet.
- Smoke: metadata for 10 papers; drafting on 5 papers before the full 165.
- Interface: `paperCounts` deduplication and coverage counts; list below 10 papers, bars from 10; Y/P/N cells; missing
  passage message.
- Spot-check (C) is the acceptance test for the drafted labels.

## Documentation plan

- `docs/verification.md`: spot-check sample, agreement per field with intervals, stability, pass/fail.
- DSO-Architecture service page: attached-paper fields; OpenAlex as a build-time data source.
- One line in the panel: the checklist grades reporting completeness and fit, not truth.

## Rollout/rollback plan

1. **Phase 1a**: fetch metadata (OpenAlex); draft design; spot-check design; build the panel without the quality table;
   user uploads cards and deploys.
2. **Phase 1b**: draft quality; spot-check; when items pass, the table appears with no code change (the flags drive it).
Rollback: re-upload the previous `cards.json` (all fields optional) or revert the interface commit; no schema to undo.

## Open questions

None open. (Revision 2 changes await approval.)

## Decisions

- 2026-12-01: descriptors drafted offline and stored on cards, not computed live.
- 2026-12-01: counts computed in the interface from the attached papers; no new endpoint or table.
- 2026-12-01: user approved the five-item field-neutral checklist. Rejected: the Mixed Methods Appraisal Tool as
  published and design-specific tools. Type-specific extra items deferred until after the first spot-check.
- 2026-12-01: country = distinct affiliation countries per paper. Rejected: first author only.
- 2026-12-01: labelling runs on Tejas. Rejected: waiting for a FlexServ job.
- 2026-12-01: spot-check by two people, independent then consensus; person-to-person agreement reported. Rejected: one
  reviewer.
- 2026-12-01: pass/fail stored as `descriptors_checked` in each layer's `cards.json`.
- 2026-12-01: revision 1 approved by the user.
- 2026-12-01, **Revision 2** (after architect and skeptic review and a data check; awaiting approval):
  - Venue and country come from **OpenAlex by DOI**, not from `corpus.json` or the model (venue field is mostly a document
    type; affiliation text missing for about a third of papers). Country shows **first-author country by default with an
    "any author" toggle**: this keeps the approved every-affiliation count available while making the default add up to
    the paper count (skeptic).
  - Spot-check covers design and quality only; **40 papers** stratified by layer and design (was 20); reviewers grade
    from the full paper; a second model run measures stability; raw agreement + Gwet's AC1 with intervals; quality
    items gated as met vs not met (skeptic).
  - New passage selector aimed at method, results and limitations passages, spread over the paper (skeptic: the card
    selector misses the middle of papers).
  - `_cards` tags each card with its own document's checks; `_view` leaves out unchecked fields; checks go stale when
    the prompt or model changes; missing passage ids dropped (architect).
  - Descriptors stay out of `card_text`; constants shared by script, server and interface; a committed
    `upload_cards.py` (architect).
  - Interface: lists below 10 papers; Y/P/N text; "Reporting completeness" header; no sorting by grade (skeptic).
  - Phased rollout: 1a overview, 1b quality grades (skeptic: test whether the panel is used before spending reviewer
    time on quality).
- 2026-12-01: **revision 2 approved by the user**; first-author country is the default view.
- 2026-12-01, **Revision 3** (user): the spot-check moves into the site, as a "Labels to check" section of the Review tab:
  blind two-person review per paper, automatic agreement or settling, a live report, and a show/hide decision stored in the
  database. **Any reviewer** may draw the sample, settle a disagreement and turn a passing field on (user's choice; no
  admin needed). Per domain rather than over both layers at once. Rejected: local CSV sheets with a scoring script and a
  re-upload (manual and outside the tool). Cost accepted: migration 005 and grants. The model's second run moves onto the
  cards (`descriptors_rerun`) so the service can report stability.
- 2026-12-01, **design check lightened** (user): study design is checked by **one reviewer on 20 papers**
  (`label_check.SAMPLE_SIZES`, `REVIEWERS_REQUIRED`); the review is the agreed value, an empty "can't tell" needs settling,
  and the report has no person-vs-person figure. Reason: design is the easy case (165/165 identical across two model runs;
  most method lines already name the type), so the model's error rate is what matters; the person-vs-person figure is kept
  for the judgement-heavy quality grades (two reviewers, 40 papers). With 20 papers the interval is about ±17 points at
  0.80, stated as provisional. Rejected for design: two reviewers on 40 papers (the effort outweighed the value).
- 2026-12-01, **revisions after seeing the model** (user, after the first check on `edss-dev`: 40 papers, model vs reviewer
  45%): the green "Agreed" pill read as "correct" even when the model differed, and the reviewer wanted to change some of
  their own labels. Now: each revealed paper says **Model matches / Model differs**; a single reviewer can **change their
  label after the reveal with a required reason**, stored as a revision while the first, blind label is kept; the report
  shows **model vs blind labels** and **model vs final labels** (with the number revised), and the pass mark applies to
  the final labels. Filling in a "can't tell" is not counted as a revision. The review form now shows **the same design
  definitions the model was given** (`cards.DESIGN_DEFINITIONS`, kept in step with the prompt by hand so its hash, and the
  drafted designs, stay valid). Rejected: overwriting the blind label (would hide how much revisions after the reveal
  move the score). Observation from the first check: many disagreements were category boundaries (papers *about*
  modelling labelled "modelling or simulation" by the reviewer, defined for the model as *running* a model; mapping
  studies and meta-analyses), which the shared definitions address.
- 2026-12-01, revision 3 implementation notes: the explorer and the label routes share `cards.collect_cards`, which
  overrides each document's `descriptors_checked` with the domain's own decision from `label_checks`. A paper reviewed
  "can't tell" by both reviewers needs settling (no automatic agreement on an empty value). The second run covers every
  card (165 calls), since the sample is now drawn per domain in the site.
- 2026-12-01, implementation deviations (phase 1a):
  - `descriptors_origin` is **per field** (`{"design": {model, prompt_sha256, drafted, passages_shown, passages_total, cut},
    "quality": {...}}`), because design (1a) and quality (1b) are drafted by separate prompts at different times; each
    field's check is tied to its own origin.
  - **Spot-check sheets are blind**: reviewers see title and DOI only; the model's values sit in a separate `key.json`
    read only by the scorer. (Revision 2 said the sheet lists the drafted values; that would bias reviewers.)
  - Design drafting reads up to 12,000 characters of passages (quality will read 24,000): a design label needs less text,
    and this halves its Tejas tokens.
  - The interface's whole-exploration panel covers papers attached to every part kind (parts, sub-parts, follow-ups),
    deduplicated. Under 10 papers, venue and country show only their coverage line.
  - Results so far: see `docs/verification.md`, "Paper descriptors, phase 1a".

## User feedback / decisions

- 2026-12-01: user asked for a descriptive overview (year, venue/field, country, study design, as bars) and quality grades
  per study (table or traffic-light chart) in the Explore tab, with a manual spot-check before the numbers are trusted.
- 2026-12-01: user approved the five-item checklist, every-affiliation country, Tejas labelling, a two-person spot-check,
  and revision 1 of the spec.
- 2026-12-01: user approved revision 2, keeping first-author country as the default (with the "any author" toggle), and
  asked to start phase 1a.
- 2026-12-01: user asked for the spot-check, scoring and switching-on to happen in the site; approved revision 3: any
  reviewer can turn a field on; the section lives in the Review tab.
- 2026-12-01: user asked what agreement on study design is for; chose the lighter check for design: **one reviewer, 20
  papers**. Quality grades keep the two-person, 40-paper check.
