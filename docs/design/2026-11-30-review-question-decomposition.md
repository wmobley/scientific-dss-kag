# Answering review-level research questions by decomposition

**Status:** Draft (2026-11-30). Step 1 and 2 done (research questions and their gold, below); the offline test is not run.

Terms: **research question** (RQ): one question per section of a gold review paper. **Paragraph question** and
**sentence question**: the existing benchmark questions drafted from one review paragraph or one cited sentence. **Plain**,
**in depth**: the service's two search modes. **Tejas**: TACC's shared model endpoint (answers on `Qwen3-32B`, judging on
`gpt-oss-120b`).

## Objective

Find out whether broad, review-level questions are answered better by splitting them into narrower questions, answering
each with its own search and citations, and writing the answer from those parts, than by plain or in-depth search; and
adopt it as a third mode only if the gain is larger than run-to-run variation.

## User need

Users ask questions at the level of a literature review ("How should a decision support system deal with uncertainty?").
The benchmarks show the system answers single facts well when it finds the right paper (0.84 agreement, sentence set) but
synthesis questions poorly (0.60 to 0.67, paragraph sets; 0.56 when several papers are needed). The user asked to
decompose review research questions into paragraph-level and then sentence-level questions, with the research questions
taken from the gold review papers.

## Current code/system summary

- `strategies.py` has a `decompose` retrieval strategy (2026-11-18): sub-queries fused into one top-k list. It lowered
  supporting-gold recall (0.32 against 0.45) because sub-queries shared the same 8 places. It decomposes search, not answering.
- `answers.py` writes one cited answer per question; the service uses the "synthesis" variant (written answer, in-text
  citations, every stretch of text must end in a citation).
- Benchmarks: Yanez paragraph (44) and sentence (84) questions, Walling paragraph (26) and sentence (5) questions; each case
  id carries its review passage number (`y2-015-1` is passage 015), checked against the text for 147 of 159.
- New (this change): `experiments/benchmarks/review-questions.spec.json` (20 research questions, drafted for review) and
  `scripts/build_review_questions.py`, which writes `review-questions.draft.json`.

## Proposed design

### 1. Research questions from the gold reviews (done, needs review)

Neither review lists numbered research questions; both organise sections around their aims. One RQ per section:
Yanez 2025: input, user modelling, user representation, adaptation assignment, intervention, evaluation, open challenges (7).
Walling & Vaneeckhaute 2020: the 13 challenges of its Table 1. The build script records for each RQ its review passages
(ids), its gold papers (ingested papers the review cites in the section, and for Walling in its Table 1 row), how many
cited works are not in the corpus, and the paragraph and sentence questions whose source passage lies in the section.

| | RQs | gold papers per RQ | linked paragraph questions | linked sentence questions |
|---|---|---|---|---|
| Yanez | 7 | 1 to 59 (median 28) | 37 of 44 | 82 of 84 |
| Walling | 13 | 0 to 17 (three RQs have none ingested) | 18 of 26 | 3 of 5 |

### 2. The decomposition mode (to build for the offline test)

1. **Plan** (1 call): the answer model splits the question into at most 6 sub-questions, each answerable from a paragraph
   of a paper, and returns them with a short reason. No retrieval yet.
2. **Answer each** (1 call each, run side by side within the Tejas rate cap): plain search for the sub-question (its own
   top 8, one passage per paper), then a synthesis answer. A sub-question the evidence does not answer becomes a gap.
3. **Compose** (1 call): write the answer to the original question from the sub-answers only, keeping their citations; the
   same citation rule applies (every stretch of text ends in a citation, only retrieved ids).
4. The response shows the sub-questions, so a user can see how the question was split.

Budget: at most 8 Tejas calls per question (plain 1, in depth about 3).

### 3. Scoring (no new reference answers needed)

For each RQ and each arm (plain, in depth, decomposition):
- **Coverage**: the judge checks, for each linked paragraph question, whether the answer covers that question's reference
  answer (its reviewed rubric). Score: fraction covered. This reuses reviewed material instead of writing RQ-level answers.
- **Gold-paper recall**: fraction of the RQ's ingested gold papers the answer cites.
- **Citation support**: the judge checks a sample of cited sentences against their passage.
- **Plan alignment** (decomposition only): fraction of the linked paragraph questions matched by a planned sub-question.
- RQs with no linked paragraph questions (w02, w07, w10, w11, w12, w13) or no gold papers (w07, w10, w12) are reported but
  left out of the headline numbers until paragraph questions are drafted for them.

## Files likely affected

`experiments/benchmarks/review-questions.spec.json`, `review-questions.draft.json` (done); `scripts/build_review_questions.py`
(done); `src/scientific_dss_kag/strategies.py` or a new `decomposition.py` (plan, answer, compose); `answers.py` (compose
prompt); the answer-eval command (a `--review-questions` set and the coverage judge); `docs/verification.md`.

## API/schema changes

None for the offline test. If adopted: `mode: "decompose"` on `POST /domains/{id}/ask`, with `sub_questions` in the reply.

## Data flow

Spec + local review text -> build script -> draft (ids only) -> eval runs each arm on Tejas -> judge on Tejas ->
results JSON (ids, numbers, verdicts; no model text) -> verification log.

## Risks and tradeoffs

- **Cost and time:** about 8 calls a question and 1 to 3 minutes under the shared rate cap; a mode, not the default.
- **Drift:** the plan can split the question differently from what the user meant; plan alignment measures it, and the
  service would show the sub-questions.
- **Compounding errors:** a wrong sub-answer carries into the composed answer; the compose step keeps citations, so it
  stays checkable.
- **Gold limits:** Walling's corpus has 47 of the papers it cites, so several RQs have little ingested gold; Yanez is the
  stronger test.
- **Judge validity:** "coverage" is judged by a model; the open item of comparing judge verdicts with people's still applies.

## Alternatives considered

- **The existing `decompose` retrieval strategy:** measured worse (0.32 against 0.45 recall); it shares one top-k.
- **Writing new RQ-level reference answers:** more reviewer time; the linked paragraph rubrics already cover each section.
- **Three-level tree (RQ -> paragraph -> sentence questions at answer time):** more calls (about 20 a question); start with
  two levels and add the third only if sub-answers miss facts that sentence questions would catch.

## Test plan

- Unit (done): citation parsing, the Table 1 reader, case-to-passage links, the committed draft holds ids only.
- Unit (with the mode): plan parsing and caps, compose citation rule, gaps from unanswered sub-questions.
- Offline run: 14 scorable RQs (all 7 Yanez, the 7 Walling RQs with linked paragraph questions) x 3 arms x 2 repeats.
  About 14 x (1 + 3 + 8) x 2 = 340 answer calls and about 2 x 3 x 55 + 100 = 430 judge calls, about 770 Tejas calls.
- Adopt only if decomposition beats both arms on coverage by more than the run-to-run spread (about 0.05) without losing
  citation support.

## Documentation plan

Verification log entry with the run; this spec's Decisions; service docs and the DSO service page only if adopted.

## Rollout/rollback plan

Offline only until the gate passes; then a separate mode behind `mode: "decompose"`, off by default, removable without
touching plain or in depth.

## Open questions

1. Review of the 20 research questions (wording, and whether Yanez's user-representation RQ should split into long-term and
   short-term characteristics).
2. Whether to draft paragraph questions for the six Walling RQs that have none, before or after the first run.
3. Who are the two reviewers for the RQs.

## Decisions

- 2026-11-30 (user): decompose review research questions into paragraph- and sentence-level questions; the research
  questions come from the gold review papers.
- 2026-11-30: Walling's research questions are its 13 individual challenges, not its 3 challenge areas (proposed, accepted
  with "ok do it").
- 2026-11-30: score against the linked paragraph questions' reviewed rubrics instead of new RQ-level reference answers
  (proposed).

- 2026-11-30 (user): one reviewer for now. `DSS_REQUIRED_REVIEWERS` (default 2, set to 1 on the pod) is used by the review
  merge and the publish gate; the interface states the rule and each question's status (accepted, waiting n of N, rejected,
  disagreement). Research questions are a question set of their own (`research`, migration 003), loaded into a domain with
  `scripts/import_review_questions.py`; the Review tab groups questions by set and shows each research question's section,
  gold papers and linked paragraph and sentence questions, with an inline editor.

- 2026-11-30 (user): decomposition is a hierarchy, e.g. "what information can a system collect" -> the kinds of data
  (interactions such as clicks, biometric data such as eye tracking, what users declare, context, information known
  beforehand) -> facets of each kind -> sentence-level facts. The gold tree takes its middle level from the review's own
  subsections: 29 sub-questions under the 7 Yanez research questions (spec `children`), each with its own passages, gold
  papers and linked paragraph and sentence questions; Walling's challenges have no subsections and go straight to their
  paragraph questions. The Review tab shows each research question as a tree (breakdown with progress, sub-questions labelled
  by kind with their own status and actions, linked questions folded beneath), and shows the agreed wording of an edited
  question with an "edited" tag. The answering mode moves to three levels with one planning call (about 10 to 12 Tejas calls
  per question); plan alignment is scored against the sub-questions.

- 2026-11-30 (user): breaking a question down is partly subjective, so a valid plan can differ from the review's tree.
  Scoring changes: the adoption decision rests on coverage, gold recall and citations, which do not depend on how the
  question was split; alignment with the gold tree is a diagnostic only; plan quality is judged against the question
  alone (the judge states the question's axis, then checks parts are on it, distinct, and address what the question names).
- 2026-11-30 (user: "tune the cheap model but make sure it's generalizable"): planner versions written from general
  principles of a clean breakdown, with a worked example from outside both reviews (soil-moisture sensors). Tuned on the
  13 Walling questions (planning only, Tejas Qwen3-32B, judge gpt-oss-120b), then measured once on the 7 held-out Yanez
  questions. Tuning (results plans-walling-20261201T012301Z): quality v0 0.59, axis 0.75, axis_lean 0.67, axis_evidence
  0.57 (4 of 13 plans unreadable); parts on the question's axis v0 0.60, axis 0.95. Held out (plans-yanez-20261201T012950Z):
  on the axis v0 0.59, axis 0.92; quality 0.73 vs 0.78 (within noise at n=5 to 7); covers 0.95 vs 0.73 (judge over-lists
  missing aspects on two questions); 2 of 7 axis plans cut off at 1800 tokens. Decision: `axis` is the default planner,
  planning budget 3000 tokens; the no-padding and evidence-first versions are dropped; tuning stopped to avoid fitting
  the tuning set; the held-out set is not re-used for tuning. Two judge fixes were made during tuning (show facets to the
  judge; count only aspects the question names) because the first "covers" score was 0 for nearly every plan.

- 2026-12-01: two repetitions on FlexServ (verification log). Where decompose answered, +0.07 coverage over plain and
  +0.06 over in depth, carried by two questions; 5 of 14 decomposed answers failed on the written-answer length limit
  (fixed). Decision: not adopted yet; rerun the failed cells on the next job before deciding.

- 2026-12-01: rerun with the length fix, 14 of 14 answered. Coverage 0.31 against plain 0.36 and in depth 0.37 (per
  question: 0.03 below plain, 0.08 below in depth); gold-paper recall 0.14 against 0.08. Decision: decompose is not adopted
  as an answer mode. The research-question hierarchy, the review interface and the axis planner stay; the mode stays
  behind the evaluation script only.

## User feedback / decisions

- 2026-11-30: "We would need to pull the research questions from our gold standard review papers." "ok do it."
