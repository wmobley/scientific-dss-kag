# Coding papers into the review's framework, checked against the review's own coding

## Status

Draft (2026-12-01): written for user review; nothing built. Depends on the passage selector from
`2026-12-01-corpus-overview-and-quality-grades.md` (revision 2).

## Objective

Automate the data-extraction step a reviewer does by hand: tag each paper in a layer with the categories of the base
review's framework, with the passages that support each tag. Then:

1. **Measure** how well the tags match the review's own coding: Yanez Tables A2/A3 (paper × category) and Walling
   Table 1 / section citations (challenge → papers).
2. **Show** the result in the Explore tab as a paper × category matrix for the attached papers, the way Yanez Table A2
   presents its corpus, using only the categories that pass the check.

## User need

- In systematic and mapping reviews, coding each paper into a framework is the core extraction step. Yanez did it by hand
  in MAXQDA with two coders; Walling noted factors while reading and grouped them into 13 challenges.
- This is the most direct available test of "does the system read papers the way the reviewers did": the gold reviews
  publish their coding, so no new human labels are needed to score it.
- A member exploring a question wants to see which attached papers cover which parts of the framework, and where the
  gaps are. Yanez Table A2 makes gaps visible at a glance (for example, how few papers use environment context as input).

## Current code/system summary

- **Yanez coding (gold A)**: Tables A2 (papers with all five components) and A3 (papers with only input, user modelling
  and user representation), pages 31–32 of the PDF. Columns: 24 subcategories under 5 components.
  - Input (user activity): biometric data, system interactions, user declarations, environment context, pre-existing
    user information.
  - User modelling: explicit, implicit.
  - User representation: personality traits, cognitive abilities, experience/bias, demographics, visual preferences
    (long-term); cognitive states, analysis goals (short-term).
  - Adaptation assignment: expert knowledge, data-driven algorithms.
  - Intervention: orienting, directing, prescribing (degree); pre-visualization, within-visualization, between
    visualizations (type).
  - Text extraction finds 39 rows in A2 and 51 in A3 (90 rows, 89 distinct keys: two different Lallé & Conati 2019 papers
    share the key LC19). The paper reports 91 papers; the row count is to be confirmed in the extracted table.
  - **The filled boxes are drawn shapes, not text.** `pdftotext` returns row and column labels only. The A3 caption's
    colour legend does not match its own columns (it names blue for Input, but the Input boxes are purple as in A2), so
    columns must be read by position under their headers, not by colour.
  - **61 of the 90 table papers are in the `dss` corpus** (matched by citation key, `cited_as`). The other 57 `dss`
    papers are cited elsewhere in the review and are not in the tables.
- **Walling coding (gold B)**: 13 challenges in Table 1 with the papers cited for each, plus the papers cited in each
  challenge's section. Already parsed by `scripts/build_review_questions.py` (`walling_table`) into
  `experiments/benchmarks/review-questions.draft.json`: 13 questions `rq-w*`, **35 distinct `edss` papers, 45
  paper–challenge links**. This is looser than Yanez's coding: being cited for a challenge is not the same as the paper
  being about that challenge, and not being cited does not mean the paper is unrelated.
- **Cards and passages**: per paper, 30–70 passages with ids; summary cards (step 1 adds design, quality and
  metadata). The step 1 passage selector (`descriptor_passages`) aims at method, results and limitations passages.
- **Re-scorer** (cross-encoder, bge-reranker or MiniLM on the search pod): scores any question–text pair; used by the
  Explore attach step.
- **Storage**: layer documents are limited to `layer.json`, `corpus.json`, `entities.json`, `links.json`, `cards.json`
  (migrations 002, 004). `pypdf==7.0.0` is already a dependency.

## Proposed design

### A. Framework definitions (per layer, in `layer.json`)

A `framework` object in each layer's `layer.json`:

```json
{"framework": {"id": "yanez2024", "label": "User-adaptive visualization pipeline",
  "components": [{"key": "input", "label": "Input", "categories": [
      {"key": "biometric", "label": "Biometric data", "definition": "..."}, ...]}, ...]}}
```

- Yanez: 5 components, 24 categories. Walling: 3 types, 13 challenges.
- Each `definition` is one or two plain sentences written by us from the review's section on that category (a
  paraphrase, not quoted text), so the model knows what each category means.
- The framework is the input; the assignments are what is measured.

### B. Gold extraction (offline, once)

- `scripts/extract_yanez_coding.py`: reads pages 31–32 with pypdf, collects the filled rectangles from the page content
  stream with their fill colour and position, maps x-positions to the column headers and y-positions to the row labels,
  and treats the pale grey boxes as empty. Output: `experiments/benchmarks/framework-gold-yanez.json`, one row per paper
  (`cited_as`, title from the row label, `source_id` when in the corpus, 24 values; A3 papers get "absent" for
  adaptation assignment and intervention, as the table caption states).
- **Checked by hand**: two people compare 10 extracted rows (5 from each table) cell by cell against the rendered page.
  Any mismatch → fix the extractor and recheck.
- Walling: reuse `review-questions.draft.json` (`expected_sources` per challenge) into
  `experiments/benchmarks/framework-gold-walling.json`.
- Gold files hold ids, keys and labels only (no paper text); committable.

### C. Coding (three methods, compared)

1. **Model coding** (`scripts/code_papers.py`): two or three Tejas calls per paper, each reading a consecutive share of
   all its passages; a category is present when any call tags it. Input: the framework (labels and definitions) and the
   passages. Output per category: `present` (true/false) and 1–3 passage ids when present.
   Validated like the step 1 drafts (keys in the framework, ids among those shown, retries on unusable JSON).
   About 330–500 calls (117 `dss` + 48 `edss` papers).
2. **Re-scorer baseline** (no generation calls): score each category definition against each passage of each paper;
   a category is present when the best passage scores above a threshold chosen on a development split (below).
3. **Keyword baseline**: a category is present when its label words or listed synonyms appear in the paper's passages,
   the way Yanez scored candidate papers. Shows how much the model adds over simple matching.

Results are stored on the cards as
`codes: {"<framework id>": {"<category key>": {"present": bool, "passages": [...]}}}` plus `codes_origin`
(model, prompt hash, date), like the step 1 descriptors.

### D. Scoring

`scripts/score_coding.py`, against gold A (61 papers) and gold B (35 papers):

- **Per category**: precision, recall, F1, raw agreement and Gwet's AC1, with 95% intervals by resampling papers; the
  category's prevalence in the gold (several categories are rare: environment context, visual preferences).
- **Per component** and **overall**: micro- and macro-averaged F1.
- **Per paper**: share of categories matched; papers with the most disagreement listed for review.
- **Walling scored by recall only** ("was the paper tagged with the challenge it is cited for?"), because a missing
  citation is not evidence of absence. Precision is reported but not gated.
- **Development and test split for Yanez**: 15 papers (stratified by table and component mix) for choosing the
  re-scorer threshold and for any prompt revision; scores reported on the other 46 only. No tuning on the test papers.
- **Disagreement review**: two people look at 30 model-vs-table disagreements and mark each as model wrong / table wrong
  / unclear. Review coding has errors too; this tells us how much of the measured miss is real.

**Pass mark for showing a category in the interface** (Yanez test set, model coding): F1 ≥ 0.70 with the lower end of the
interval ≥ 0.55, and at least 5 positive papers in the gold. Categories that fail are left out of the matrix and listed
as "not shown: not reliable yet". For Walling, recall ≥ 0.70 per challenge, overall.

### E. Interface: framework matrix in the Explore tab

- `_view` adds `codes` for the layer's framework to each attached paper, **only for categories that passed**
  (`codes_checked` in `cards.json`, set by the scorer, stale when the prompt or model changes, as in step 1).
- A "Framework coverage" panel per exploration: rows = distinct attached papers, columns = passed categories grouped by
  component, a filled cell when present (with a text mark, not colour only). Clicking a cell opens the supporting
  passages. Column totals show coverage; empty columns show gaps ("no attached paper covers environment context").
- Counts reuse `ui/src/lib/paperCounts.ts` from step 1.

## Files likely affected

- `scripts/extract_yanez_coding.py`, `scripts/code_papers.py`, `scripts/score_coding.py` (new).
- `knowledge/dss/framework.json`, `knowledge/edss/framework.json` (new, committed): the hand-written definitions, next to
  the committed `layer.json`, `entities.json` and `manifest.json` in `knowledge/<layer>/`. The layer build copies the
  `framework` object into the generated `data/knowledge/<layer>/layer.json`, which is what is uploaded.
- `experiments/benchmarks/framework-gold-yanez.json`, `framework-gold-walling.json` (new, committable).
- `src/scientific_dss_kag/cards.py`: `codes`, `codes_origin`, framework loading and validation.
- `src/scientific_dss_kag/explorer.py`: `_view` codes filtered by `codes_checked`.
- `ui/src/components/evidence/FrameworkMatrix.tsx` (new), `ui/src/pages/ExplorationPage.tsx`, `ui/src/lib/api-types.ts`.
- Tests: extractor on a recorded page fixture (rectangles only), scorer metrics on a hand-made gold, validator,
  `_view` filtering, matrix rendering.
- Docs: `docs/verification.md`; DSO-Architecture service page.

## API/schema changes

- No migration: `framework` lives in `layer.json`, `codes` and `codes_checked` in `cards.json`.
- Exploration view: `parts[].attached[]` gains `codes` (`{category key: {present, passages[]}}`, passed categories
  only), and the view gains `framework` (components and passed categories with labels) for the domain's layers.

## Data flow

Review PDF tables → `extract_yanez_coding.py` → gold file → 10-row hand check. Framework definitions → `layer.json`.
Paper passages + framework → `code_papers.py` (Tejas) / re-scorer / keywords → codes on local cards →
`score_coding.py` vs gold → `codes_checked` → `upload_cards.py` (user runs) → `_view` → matrix panel.

## Risks and tradeoffs

- **The gold is one team's judgement.** Yanez's coders settled disagreements by discussion but report no agreement
  figure. The disagreement review measures how often the table itself looks wrong.
- **Coverage**: only 61 Yanez papers (29 table papers have no text in the corpus) and 35 Walling papers. Rare categories
  will have too few positives to score; they are reported but not shown.
- **Definitions shape the result.** Our paraphrased definitions could favour or disfavour the model. Written once, before
  any scoring, and kept fixed except through the development split.
- **Passage selection**: a category mentioned only in a part of the paper not shown to the model will be missed. The
  re-scorer baseline reads every passage and so doubles as a check on this.
- **Table extraction error**: drawn boxes parsed by position. The 10-row hand check guards this; the PDF's own legend
  error is avoided by reading columns by position.
- **Model cost**: 165 Tejas calls once (+ retries). The re-scorer and keyword methods make no generation calls.
- **Copyright**: gold files and scores hold keys and labels only; codes with passage ids live with the cards (private).

## Alternatives considered

- **Transcribe the tables by hand from the rendered pages.** About 2,000 cells; slow and error-prone. Kept only as the
  hand check of the extractor.
- **One call coding a paper into both its framework and step 1's descriptors.** Fewer calls, but mixes two prompts and
  makes failures harder to trace. Can be merged later if both pass.
- **Embedding similarity instead of the re-scorer as the baseline.** The re-scorer was consistently better on this corpus
  (verification log); embeddings add little.
- **Score Walling with precision.** Not meaningful for citation-based gold; recall only.
- **Store the framework in a new document type.** Needs a migration; `layer.json` already holds layer metadata.

## Test plan

- Extractor: fixture of rectangle positions and colours → expected matrix; the two LC19 rows kept apart by title.
- Scorer: hand-made gold with known precision, recall, AC1; resampling intervals stable for a fixed seed.
- Validator: unknown category, ids not shown, wrong types rejected.
- `_view`: passed categories only; stale checks hidden; domain-vs-layer cards (as in step 1).
- Interface: matrix renders passed categories, totals, empty-column messages, text marks.
- Acceptance: the scores on the 46 Yanez test papers and the Walling recall, with the disagreement review.

## Documentation plan

- `docs/verification.md`: gold extraction check, scores per category and method, disagreement review, pass/fail.
- DSO-Architecture service page: `framework` and `codes` fields.
- Panel note: categories come from the base review's framework; tags are model-drafted and checked against the review.

## Rollout/rollback plan

1. Gold extraction + hand check (no model calls).
2. Keyword and re-scorer baselines (no generation calls).
3. Model coding on the 15 development papers; prompt fixed; then all papers; score.
4. Disagreement review; set `codes_checked`.
5. Build the panel; user uploads cards and `layer.json`, and deploys.
Rollback: re-upload the previous documents (fields optional) or revert the interface commit.

## Open questions

1. ~~**Where the framework definitions live**~~: resolved, committed `knowledge/<layer>/framework.json`, copied into the
   deployed `layer.json` by the layer build (see Decisions).
2. ~~**Model coding input**~~: resolved, all passages in two or three calls per paper.
3. ~~**Disagreement review**~~: resolved, the same two people as the step 1 spot-check.
4. ~~**Walling**~~: resolved, scored only; not shown in the interface.

## Decisions

- 2026-12-01: gold comes from the reviews' own published coding; no new human labelling except the extractor check and the
  disagreement review.
- 2026-12-01: model coding is compared with two methods that make no generation calls (re-scorer, keywords).
- 2026-12-01: Yanez split into 15 development and 46 test papers; no tuning on test papers.
- 2026-12-01: framework definitions are authored in committed `knowledge/<layer>/framework.json` (repo convention:
  `knowledge/` is hand-written and committed, `data/knowledge/` is generated) and copied into the deployed `layer.json`.
  Rejected: a new layer document type (needs a migration).
- 2026-12-01 (user): model coding reads **all passages, in two or three calls per paper** (about 330–500 Tejas calls instead
  of 165), merging present-tags across calls. Rejected: the step 1 selected passages only (cheaper, more misses).
- 2026-12-01 (user): the disagreement review uses the same two people as the step 1 spot-check.
- 2026-12-01 (user): Walling coding is **scored only, not shown** in the interface (its gold is citation-based); the
  matrix shows the Yanez framework only.

## User feedback / decisions

- 2026-12-01: user asked to draft this spec (step 2 of the review-methods plan) after approving step 1.
