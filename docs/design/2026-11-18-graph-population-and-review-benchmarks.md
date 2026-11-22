# Populating the dss knowledge graph from the corpus, and review-paragraph benchmarks

**Status:** In Review

## Objective

Make the shared `dss` knowledge graph cover the corpus it sits on, without hand-authoring every record, and measure the
system on benchmarks drawn mechanically from review paragraphs rather than hand-picked passages. Two pipelines: (1)
model-drafted Finding entities, claim edges and passage links for every primary paper, promoted only after human review;
(2) model-drafted questions from review paragraphs with paper-level gold, on a development corpus (Yanez 2025) and a
held-out test corpus (Walling & Vaneeckhaute 2020).

## User need

The user wants to know whether the hybrid ontological RAG beats dense retrieval plus reranking on questions it was not
tuned on, and the answer so far is "unmeasurable": the graph covers 58 of 3,688 passages, 2 of 52 held-out gold passages
are linked, and every held-out ontology-path number has measured the class-tag boost rather than the graph (verification
log, 2026-11-18 04:10 and 04:40 UTC). The user also needs a benchmark large enough to separate configurations that differ
by 0.05 and a test set no tuning has touched.

## Current code/system summary

- `knowledge/dss/entities.json`: 45 Publication (all 42 corpus sources since the manifest step of 2026-11-18, each with
  `attributes.source`), 14 Finding, 7 ScientificClaim, 7 Guidance, 6 ApplicabilityCondition, 5 Requirement, 5 Artifact,
  4 ScientificMethod; 107 edges. `data/knowledge/dss/links.json`: 198 reviewed passage-to-entity links on 58 passages.
- `EntityGraph.expand` walks domain relations forward and the evidence-chain relations both ways (2026-11-18).
  `Retriever._bridge_publications` makes every reviewed passage of a reached Publication's source eligible (via kind
  `publication-source`), ranked one step below direct links.
- Benchmarks: `AnswerCase` takes passage-level gold (`expected_ids`/`supporting_ids`) or paper-level gold
  (`expected_sources`, 2026-11-18); `source_recall` and `source_citation_accuracy` are scored beside the passage metrics.
- `scripts/draft_questions_from_review.py` drafts one question, reference answer and capability per citing paragraph of a
  review through the user's Vista job; gold = cited sources held in the corpus; the review is excluded from retrieval.
- `scripts/build_knowledge_layer.py` builds a layer part from a manifest; `link-review --layer dss` promotes links.
- Judge for reference answers: none yet. Tejas (gpt-oss-120b) is approved by the user as the judge; only model answers and
  our own reference summaries go to it, never passages.

## Proposed design

### A. Model-drafted graph records (per primary paper)

`scripts/draft_findings.py --source dk-ref-<key>` (one call per paper to the configured Vista job):

1. Input: the paper's reviewed passages whose section is abstract, results or discussion when detectable, else the
   first and last 30% of passages; at most 24,000 characters.
2. Output JSON: 2 to 4 findings, each `{label (one sentence), passage_ids (2 to 4 of the given ids), claims: [{claim_id
   or null, relation: findingSupports|contradicts}]}`. The claim list offered to the model is the existing
   ScientificClaim labels and ids; no other entity data is shown.
3. Writer: `urn:dss:finding:<source>-<n>` entities with `origin: model_draft_<date>_<model>`, `reports` edges from the
   paper's Publication, `findingSupports`/`contradicts` edges to the named claims, and links passage -> finding with
   status `candidate`. Everything lands in a new user-local part `$DSS_DATA_DIR/knowledge/dss/drafts/` (entities,
   edges, links), merged at load like the existing user-local part, so committed files are untouched.
4. The model never sees any benchmark file or the manifest; the script refuses to run if a benchmark path is passed.
5. Review: `link-review --layer dss --source <id>` promotes or rejects a paper's drafted records as a block; a 20% random
   sample of links is checked against passages and its precision recorded in the verification log. Promotion requires
   `--reviewer`.

### B. Claims and contradictions (second pass, after A is promoted)

One call over all Finding labels proposes new ScientificClaim entities where three or more findings agree, and flags
pairs of findings that disagree as `contradicts` candidates. Same candidate/review gate.

### C. Review-paragraph benchmarks

- Development: the 17 passage-level held-out cases plus the Yanez paragraph draft (`dss-layer-answers-yanez-paragraphs`,
  about 67 cases, paper-level gold), after the user's review of questions and reference answers.
- Test: Walling & Vaneeckhaute 2020 and its retrievable cited works as a second layer part built by the existing build
  script from a manifest, with no hand-authored tags, links or entities. The drafting script gains an author-year
  citation parser (keys resolved against the parsed reference list, `data/pdfs/DSS/references.json`). Questions are
  drafted and reviewed the same way. Nothing in code or prompts changes after the first test measurement.
- Judge: `scripts/judge_answers.py` sends (question, reference answer, model answer claims) to Tejas with a fixed rubric
  (supported / partly / unsupported, 0 to 1) and records `reference_agreement` per row. Passages are never sent.

### D. Paper cards at ingestion, two-stage retrieval, and question rewriting (added 2026-11-18, 21:00 UTC)

Motivation (`docs/verification.md`, 19:00 to 20:30 UTC): paper recall at k=8 is 0.45 to 0.54 on every set, even the
gold papers the model check marked as supported are found only 11 of 20 times, and the eight prompt passages come from
only 4.5 to 5.5 distinct papers. Three changes, in the order they will be measured:

1. **Paper cards** (the implementation of section A, extended for retrieval). `scripts/draft_paper_cards.py --layer <dss|edss>`
   makes one 32B call per paper over the paper's abstract, introduction and conclusion passages when detectable (else the
   first and last 30%), at most 24,000 characters, and writes a card: `{source_id, summary (2 sentences), findings
   [{label, passage_ids}] (3 to 6), method_setting (study type, participants or system, domain), keywords (10, in the
   paper's own words)}`. Cards live in `$DSS_DATA_DIR/knowledge/<layer>/cards.json` (derived from copyrighted text, never
   committed), carry `origin: model_draft_<date>_<model>` and `review_status: candidate`, and are embedded with the 0.6B
   into the existing vector cache under ids `card-<source_id>`. Each finding also becomes a candidate Finding entity with
   a `reports` edge from the paper's Publication and candidate links to its passages, in the `drafts/` part of section A.
   The review page gets a *Cards* tab (accept / reject per card; a rejected card is dropped from retrieval).
2. **Two-stage retrieval**, configuration family `cards`: stage one scores the question against every card (embedding
   plus one cross-encoder call over all cards; 118 fits the route's 128 limit) and keeps the top P papers (P = 10 and 15
   measured; the earlier `route3` hard cut to three sources by aggregated passage scores is what hurt); stage two
   reranks the kept papers' passages as today, with **at most two passages per paper** in the final k (`per_source_cap`,
   also offered to every existing configuration). Paper recall at P is reported for stage one on its own: it is the
   ceiling of the pipeline and the first number to check.
3. **Question rewriting into the papers' vocabulary** (`strategy: hypothetical`): one 32B call writes a short passage,
   as a primary paper would state it, that would answer the question; that text is embedded (and reranked) in place of
   the question, with the original question kept for the cross-encoder pair. Decomposition and iterative search did not
   help on the held-out set. Built 2026-11-19 as `strategy: hypothetical` (configurations `hypo-vista-xrerank64`, `-cap2`, `-cap1`; the rewrite's ranking is fused with the question's before the cross-encoder, the record keeps only the rewrite's length); measured live 2026-11-19 on job 2a3d9379 against the reranked path with per-paper caps (the two-stage path it was to stack on was not adopted, see Decisions): near neutral on its own (mean paper recall 0.50 vs 0.49 at k=8), about +0.01 on top of cap 1 (0.57 vs 0.56); kept as an option, not a default, since it costs one 32B call per question. The per-paper cap of 1 is the lever, and cap 1 at k=12 (0.70 Walling / 0.57 Yanez) is the candidate default pending generation at k=12.

Also in this batch, offline code with no model cost: the per-paper cap above, candidate pools of 128 for the cross-encoder
drawn from the union of embedding and lexical rankings, and k of 12 and 16 into the prompt. Diagnostic first on the next
job (embedder only): paper recall at 8, 16, 32, 64 and 128 on the reviewed Yanez set and the accepted Walling set, to tell
an ordering problem (gold inside the top 64) from a query problem (gold outside it).

**Acceptance targets** (proposed 2026-11-18 at the user's request; adopted when the user says so): paper recall at k=8 at
least 0.80; passages cited from gold papers at least 0.60; judge agreement at least 0.80 with disagreements under 0.05;
wrong abstentions under 2 percent; the false-premise case always abstained. Two caveats are part of the targets: recall is
measured against gold that answers the question (the held-papers redraft, section C, comes first), and the judge's own
range is measured by scoring the reference answers against themselves and against deliberately wrong answers before
0.80 is read as meaningful.

Cost: about 170 cards (both layers) at 20 to 30 s each, about one hour of one job, once; rewriting adds one 32B call per
question at retrieval time (about 10 s) and is only for evaluation and the workbench, not for the offline paths.

**D.4 Question typing and facet retrieval, and an exhaustive generator prompt (added 2026-11-19, 18:00 UTC, user: "try it").**
Motivation, measured on job 488cc895: paper recall rose from 0.49 (18 Nov path) to 0.71 (cap 1, k=12) on Walling with judged
agreement unchanged at 0.64, and two repetitions at k=12 gave the same verdict on 24 of 26 questions, so the flat line is not
noise. The judge's reasons sort the shortfall into omissions (the large majority: "covers X and Y but omits Z, W", because the
reference answers are the review's own lists and each primary paper supports one or two items) and wrong-facet answers (about
8 of 44 Yanez disagrees). A keyword check of the 12 Walling omission verdicts against the retrieved passages split them evenly:
5 omitted items sat in a passage the answer *cited*, 1 in a retrieved but uncited passage, 6 were never retrieved but exist
elsewhere in the corpus. So the fix needs both a retrieval arm and a generator arm, kept independent so the result can be attributed.

Retrieval arm, `strategy: facets` (strategies.py, beside hypothetical): one chat call per question, cached in-process and in
`work/question-facets.json` (git-ignored; key = sha256 of the normalized question and the prompt version; the question text is
stored beside its facets so the file is auditable; failures are never cached), types the question's shape (enumeration,
comparison, specific, definition, applicability) and writes facet questions, two to four for enumeration and comparison and
one sharpened restatement otherwise, from the question alone. Enumeration and comparison: the original question's 64-candidate
pool is reranked against the question and keeps ceil(k/2) slots; each facet's pool is reranked against that facet and the facets
fill the remaining slots in turn; duplicates are dropped and the per-paper cap applies once over the merged order. Other shapes:
the sharpened question's pool is fused into the original's and the cross-encoder judges the pool against the original question
(the hypothetical path with a restatement instead of a passage). Configurations `facets-vista-xrerank64-cap1` and `-cap2`.
Calls per question: one chat (none when cached) plus one rerank for the question and one per facet; the shared rerank-and-fill
tail of xrerank and hypothetical was factored into `_rerank_pool` first, tests unchanged. The strategy record carries the shape,
the facet questions (model-written queries, as decompose already records), the slot split and a `facets_cached` flag.

Generator arm, `answer-eval --prompt-variant exhaustive`: appends one instruction to the answer prompt (list every distinct item
the evidence supports, one claim each, up to 8) and records `prompt_variant` in the results header; the default prompt is unchanged.

Experiment (job 4, gh queue, 6 h): a 2x2 at k=12 on both sets, one repetition each: retrieval {hypo cap 1, facets} x prompt
{default, exhaustive}; the hypo-default cell exists from job 488cc895. Retrieval-only first (paper recall and the shape
distribution, one typing call per question), then the three missing cells, then a second Yanez repetition of the baseline cell.
Reading rule, stated before the run: the mechanism is supported if omission-type partials convert to agrees on
enumeration-shaped questions in the facets or exhaustive cells against the baseline cell on the same questions; a change under
about 0.08 in agreement on 26 or 44 questions is inside the noise seen so far and is reported as such. Reviewer cautions carried
into the design (skeptic, architect, 2026-11-19): reserve slots for the original question so facets do not crowd out its best
passages; key the cache on the prompt version; compare against a plain cap-1 arm, not only the rewrite; the same 32B types and
answers, so typing errors correlate with answer errors and the typing is spot-checked; the old plain `decompose` (RRF fusion,
no rerank, no cap) lowered recall on the 17 Nov passage-gold sets (0.18 vs 0.22; 0.32 vs 0.45), which is why facets reranks
per facet and caps once.

## Files likely affected

`scripts/draft_paper_cards.py` (new; replaces the planned `draft_findings.py`), `scripts/draft_questions_from_review.py` (author-year parser, held-papers mode: done), `scripts/judge_answers.py`
(done), `src/scientific_dss_kag/strategies.py` (`cards` two-stage path, `hypothetical` rewrite, per-paper cap), `src/scientific_dss_kag/review.py` and `static/review.*` (Cards tab), `src/scientific_dss_kag/domain.py` (load the `drafts/` part), `src/scientific_dss_kag/cli.py` (`link-review --source`),
`src/scientific_dss_kag/evaluation.py` (`reference_agreement`), `knowledge/dss/manifest-walling2020.json` (new),
`docs/ontology.md`, `docs/verification.md`, `docs/reports/`, tests for each.

## API/schema changes

No ontology change. `AnswerCase.expected_sources` (done). Entity `origin` values gain `model_draft_*`. Results header gains
`graph_origins: {human: n, model_draft: n}` counts.

## Data flow

Paper passages (local) -> Vista job (user's) -> candidate entities/edges/links (local, user-local part) -> human promotion
-> retrieval. Review paragraphs (local) -> Vista job -> draft questions + reference answers (committed after review; no
passage text) -> evaluation (retrieval offline or Vista; generation Vista) -> judge (Tejas: question, reference, claims).

## Risks and tradeoffs

- The drafting model and the answering model are the same 32B: fine for retrieval metrics (model-free), a confound for
  generation and judge metrics; recorded in every results header.
- Paper-level gold is coarse (right paper, wrong passage counts as a hit); reported as `source_recall`, never compared
  to passage recall.
- Model-drafted links may be wrong; the sampled precision and the per-paper block review bound the damage; candidates
  never affect retrieval.
- One test corpus: a weak result cannot distinguish "does not transfer" from "poor fit"; both development and test numbers
  are reported.
- Cards are model-written: a card can state a finding the paper does not contain. Cards stay candidates with their
  source passage ids, are reviewed in the page, and the card-stage recall is measured against human-accepted gold only,
  never against the 32B's own verdicts (same family as the card writer).
- Question rewriting puts a model between the question and the index: a wrong hypothetical passage retrieves the wrong
  papers confidently. It is measured as a separate configuration and never becomes the default without the comparison.

## Alternatives considered

- Hand-authoring the remaining 36 papers: two days produced 58 linked passages; does not scale.
- Expanding the ontology: no question failed for lack of a class or relation; rejected.
- Splitting one review's questions into dev/test halves: tests new questions on the same papers, not transfer; superseded
  by the second-corpus test at the user's suggestion.

## Test plan

Unit tests with a mocked chat: drafted records validate against the ontology, land as candidates, never affect retrieval
until promoted, refuse benchmark paths; author-year citation parsing on fixture text; judge row fields allowlisted.
Live: offline recall before/after promotion on both development sets; sampled link precision; one full generation run per
configuration on the test corpus. Section D: card-stage paper recall at P=10 and 15 on the reviewed Yanez and accepted Walling sets; the recall-at-k
diagnostic; the per-paper cap and 128-candidate pools against today's `vector-vista-xrerank64` rows; the hypothetical
rewrite alone and on the two-stage path; one generation and judge pass on the best path per set.

## Documentation plan

`docs/ontology.md` (origins, the bridge, drafts part), `docs/verification.md` (dated records), a report under
`docs/reports/` for the test-corpus result, `knowledge/dss/README.md`.

## Rollout/rollback plan

Drafts live in a separate user-local part; deleting that directory removes every model-drafted record. The test corpus is
a second manifest and layer part; nothing in the first corpus changes.

## Open questions

0. Whether to rebuild the `dss` layer with `--cleaning conservative` (the legacy junk filter dropped citation-rich body paragraphs of its author-year primaries) and remap the 52 held-out gold ids and 198 links by passage text, or leave it on legacy cleaning for the development set.
1. ~~Which capability labels the Walling questions will populate~~ Answered 2026-11-18: the model labelled 29 of 37 factual, 5 requirement_translation, 3 citation_tracing, 1 applicability; the test set is mostly factual paper-level questions, so the applicability and requirement capabilities will have to come from hand-written or re-prompted cases.
2. Whether to promote findings per paper (block) or per finding; proposed per paper.
3. Judge rubric wording; proposed three-level support scale.

## Decisions

- 2026-11-18: links promoted and expansion walks the evidence chain (user: "go ahead and do it").
- 2026-11-18: Publication entities for every source from the manifest; the publication-to-source bridge (assistant, under
  "lets do what we can").
- 2026-11-18: Tejas approved as judge for reference answers (user: "this is fine"); passages do not leave the user's job.
- 2026-11-18: development set = 17 held-out + Yanez paragraph questions; test = a second review and its corpus (user's
  proposal).
- 2026-11-18: test corpus = Walling & Vaneeckhaute 2020 (user supplied the PDF under data/pdfs/DSS); built as layer `edss` with `--extractor pypdf --cleaning conservative`, 48 cited works so far, no hand-authored records.
- 2026-11-18: `--cleaning conservative` added to the build after the legacy junk filter was found to drop author-year prose; legacy stays the default so existing layers do not renumber.
- 2026-11-18: Walling questions drafted on the 32B (37 cases, `experiments/benchmarks/edss-layer-answers-walling-paragraphs.draft.json`, unreviewed); a manifest source skipped at build time no longer counts as held (one case dropped). The cross-encoder over 64 candidates is the retrieval path to build generation on (held-out 0.49, drafted Yanez 0.44 to 0.45 with the ontology candidates); routing to a few sources is dropped for pools of this size (assistant decision from measurements, `docs/verification.md` 19:00 UTC).

- 2026-11-18 (21:00 UTC): the user asked for absolute targets (proposed above, not yet adopted), asked how to raise paper
  recall, proposed compacting papers at ingestion to narrow the candidate papers (section D.1 and D.2), and endorsed the
  hypothetical-passage rewrite (D.3). Section D awaits approval; the next job's order is: recall diagnostic, cards ingestion,
  two-stage measurement, rewrite, then the held-papers redraft and repetitions.

- 2026-11-18 (21:30 UTC): user chose to test paper cards first ("that could reorder our entire ranking"); taken as approval of
  D.1 and D.2. Built offline with tests: `cards.py`, `scripts/draft_paper_cards.py`, the `cards` strategy (card stage then
  passage rerank, `only_sources`, per-source cap), configurations `cards10/15-xrerank64[-cap2]`, `hybrid-vista-xrerank128[-cap2]`,
  `vector-vista-xrerank64-cap2`, `card_recall` in retrieval rows. Deviation from D.1: findings are stored inside the card for
  now; writing them as Finding entities into the `drafts/` part (section A) follows once the cards are reviewed. The Cards
  review tab is not built yet (needs cards to exist). D.3 (hypothetical rewrite) not built yet.
- 2026-11-19, 01:15 UTC: section D.1 and D.2 measured live (job 60724). Cards drafted for both layers (48 and 117, 0 failures).
  Card-first retrieval is **not adopted as the default**: paper recall at k=8 is 0.43 to 0.49 on Walling (embedding alone 0.54,
  reranked with per-paper cap 0.55) and 0.35 to 0.40 on Yanez (reranked 0.45). The card stage holds 72 to 79 percent (Walling)
  and 47 to 56 percent (Yanez) of the gold papers in a 15-paper shortlist, but the final eight passages span only 3.8 papers, so
  the second stage caps paper recall near what four papers can cover. A comparison of twelve paper representations (card parts,
  lead text, passage centroid, BM25, cross-encoder) and SPECTER2 (user-approved, CPU) showed every method within a few hundredths
  of each other at 8 to 15 papers: the form of compaction is not the lever; shorter card text (summary or keywords) is marginally
  better than the full card. Kept: the cards as candidate records and review aids, `only_sources`, the per-source cap, `card_recall`,
  the `-cap1` configurations (one passage per paper, to be measured). Defects fixed on the way: card titles (dict lookup) and the
  strategy client's attempt budget (two calls per cards configuration), with the exception class now recorded in strategy detail.
  Next, in order: `-cap1` configurations and the hypothetical-passage rewrite (D.3) on the next job; question and gold quality on
  Yanez (a fifth of its gold papers never surface under any representation); rank fusion of SPECTER2 with the 0.6B only if the
  cheap tests leave Yanez under 0.5.

- **2026-11-19 03:50 UTC, job 2a3d9379.** Gold check run on every accepted question of both sets (32B). Decision (user): questions whose gold papers have no supporting held passage are **held out**, not rejected: new review decision `hold`, listed under `held_out` in the exported benchmark and in every results header. Yanez 57 → 44, Walling 33 → 26. Sweep outcome (rescored on the current sets): the **per-paper cap of 1** is the lever (+0.06 Walling, +0.02 Yanez at k=8 over no cap); the **question rewrite (D.3)** is near neutral alone and adds ~0.01 on top of cap 1, so it stays optional; **k=12 with cap 1** is the best retrieval seen (0.70 Walling, 0.57 Yanez) and is the candidate default if generation tolerates the longer context; card-first (D.1/D.2) with cap 1 recovers at k=12 but stays below plain cap 1 and is not adopted. Generation on this job: `hypo-vista-xrerank64-cap1`, k=8, one repetition per set, 70/70 answered; judged agreement 0.64 Walling (26) and 0.66 Yanez (44), against 0.64 and 0.67 for the 18 Nov path rescored on the same questions: the retrieval gain did not change judged answer quality at this sample size. Acceptance targets in section D stay unset until a two-repetition k=8 vs k=12 comparison is run. Open: run the rewrite at k=12 and compare generation at k=8 vs k=12 on the next job; redraft the held-out questions from the papers (`--mode held-papers`) if the sets need the coverage.

- **2026-11-19 18:30 UTC, job 488cc895.** k=12 against k=8 on `hypo-vista-xrerank64-cap1`: paper recall 0.71 / 0.57 (Walling / Yanez) against 0.61 / 0.53, judged agreement 0.64 / 0.67 against 0.64 / 0.66; two Walling repetitions agreed on 24 of 26 verdicts. Decision: **k=12 is not adopted for generation**; cap 1 at k=8 stays the path. Seven k=12 parse failures traced (live probe) to the 32B omitting the empty `gaps` and `uncertainties` keys; both now default to empty lists in `GeneratedAnswer` (strict OpenAI schema unchanged). Judge reasons plus a coverage check split the omission verdicts evenly between items the answer had in cited passages and items never retrieved. Decision (user, "try it"): build **D.4** (facets retrieval strategy and exhaustive prompt variant) after a skeptic and architect review (revise then proceed: reserved slots, cache keyed on prompt version, plain cap-1 comparison arm, generator kept fixed per cell), and run the 2x2 on the next job. Acceptance targets in section D remain unset; the k=8 vs k=12 condition is now met and the targets should be revisited after the 2x2.

- **2026-11-20 06:10 UTC, job eb331be3.** D.4 measured live. Facet retrieval reaches the same gold papers as the rewrite path (union adds 2 and 1 slots on Walling and Yanez; facet questions are category paraphrases, not the references' items): **not pursued**, code kept as measured. The exhaustive prompt: the first variant could not act (base 5-claim cap binding, 5.0 claims); `exhaustive8` lifts the cap and yields 7.4 claims and 6.3 citations per answer, judged 0.66 against 0.67 (Yanez, 33 of 41 verdicts identical; enumeration questions 0.625 both): **not adopted**. Decision (recorded, user-approved plan of the 20th): the ceiling is the benchmark's reference standard (review syntheses), so the next steps are the sentence-level question redraft (`--mode held-papers`, first in the next node's extras) and separate correctness and coverage scoring; the plain cap-1 arm without the rewrite stays queued to decide whether the rewrite call is dropped. Section D acceptance targets: a single agreement target is not meaningful on the paragraph sets and is deferred to the redesigned scoring. Infrastructure decisions: Tapis token by password grant from the git-ignored `.env` (user's choice, 2026-11-20 03:00 UTC); the watcher takes any RUNNING FlexServ job; per-job env files carry the embedding and reranker names.

- **2026-11-20 16:40 UTC, jobs 1d451256 and 9d83b0ad.** Measured: plain cap 1 equals the rewrite path on both paragraph sets (0.60 / 0.67 against 0.64 / 0.66), the 8B embedder raises paper recall by 0.02 to 0.03 without changing agreement, and repetitions differ by about 0.01 with a quarter of verdicts flipping. Recommended (recorded, pending user confirmation): drop the question rewrite from the default path; keep the 0.6B embedder for generation; treat the paragraph sets as saturated. The user reviewed the sentence-level Yanez draft (84 accepted of 89) and it moves: agreement 0.71 overall, 0.75 on single-paper questions, 0.84 where the gold paper is retrieved and 0.50 where it is not. Recommended: make single-paper sentence-level questions the primary benchmark, report multi-paper questions separately, and set the section D judge target against retrieved single-paper questions; retrieval recall on those questions (0.71) is now the lever. Review page gained citation-key marking for the user's gold check. FP8 needs the job-level `--quantization checkpoint` flag (job 79802ead submitted with it).

- **2026-11-20 20:00 UTC, user decisions.** The paragraph-level question sets are **kept** and tracked alongside the sentence-level set: they test synthesis across papers, which the sentence set does not, even though no retrieval or prompt change has moved them so far. The sentence-level set is added as the benchmark where retrieval changes are visible. Approved next experiment (option 2): a model-written summary per paragraph, searched as a second entry beside each passage (the better of the two matches counts), tested first on a small fair pool for about an hour of node time; summaries stay general (what the paragraph reports), not tailored to questions. The question rewrite is dropped and the compressed answer model is not adopted (measured on 20 Nov).

## User feedback / decisions

Pending: approval of section A (model-drafted findings) before any drafting call is made.
