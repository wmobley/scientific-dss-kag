# Retrieval strategies on the DSS knowledge layer: what moves recall

Date: 2026-11-18 (runs 2026-11-17 23:01 to 2026-11-18 00:05 UTC). Model: Qwen/Qwen3-32B on the user's FlexServ job (port 60470); embeddings Qwen/Qwen3-Embedding-0.6B from the same job. Pool: the user's promoted layer, 3,684 dss passages (41 papers) plus 4 groundwater passages. Benchmarks: the held-out set (17 cases, questions drawn from claims the Yanez et al. 2025 review makes with a citation, the review excluded from retrieval, gold in the cited primaries, no entity seeds, no authored links) and the existing set (12 cases, gold chosen through the ontology's links). k = 8. Results files are named in each section; raw numbers also in `docs/verification.md`.

## Question

The recall curve with real embeddings showed the gold for most held-out questions inside the top 32 but outside the top 8 (median gold rank 11). Four retrieval algorithms were proposed to close that gap, plus neighbor expansion as a cheap companion. Which of them move supporting-gold recall at k = 8, at what cost in model calls?

## Retrieval recall at k = 8 (no generation)

Held-out set, 16 scored cases (`experiments/results/groundwater-subsidence-retrieval-dss-layer-answers-heldout.draft-20261117T235158Z.json`):

| Configuration | Recall | Top-3 recall | Extra model calls per question | Mean call latency |
|---|---|---|---|---|
| offline hybrid (reference) | 0.26 | 0.21 | 0 | - |
| embedding alone (`vector-vista`) | 0.45 | 0.33 | 0 | - |
| + paper-first routing, top 3 papers (`route3`) | 0.45 | 0.36 | 0 | - |
| + neighbor expansion, 3 seeds, half weight | 0.48 | - | 0 | - |
| + query decomposition | 0.32 | 0.20 | 1 | 4.1 s |
| + iterative follow-up query | 0.45 | 0.33 | 1 | 0.8 s |
| + listwise rerank of 32 candidates | 0.58 | 0.61 | 1 | 12.1 s |
| + routing then rerank of 32 (`route3-rerank32`) | **0.67** | 0.55 | 1 | 12.0 s |

Existing set, 10 scored cases (`...-retrieval-dss-layer-answers-20261118T000054Z.json`); the link-driven ontology configuration (0.57) is the reference here:

| Configuration | Recall | Top-3 recall |
|---|---|---|
| embedding alone | 0.22 | 0.12 |
| + decomposition | 0.18 | 0.08 |
| + iterative | 0.22 | 0.12 |
| + rerank 32 | 0.25 | 0.30 |

## What each result means

**Rerank is the lever the curve predicted.** Reranking 32 candidates with the 32B lifted held-out recall from 0.45 to 0.58 and top-3 recall from 0.33 to 0.61, with no parse failures in 29 calls. The factual cases went from 0.33 to 0.83 and citation tracing from 0.45 to 0.62. Cost: one 12-second call per question, about half a generation call.

**Routing alone does not change recall but sets up the rerank.** Paper-first routing picked a paper containing gold on 16 of 16 held-out questions (metadata overlap plus best-passage rank), yet recall at 8 was unchanged: within the right paper the embedding still ranks the gold at positions 9 to 30. Routing then reranking is the best configuration measured, 0.67, because the 32 candidates the model sees are all from the right papers. Routing hurt on two cases where the gold spans a second paper (p05, cross-layer x05 recovered only with rerank).

**Neighbor expansion is marginal and needs restraint.** Adding the neighbors of every top-8 hit at full fusion weight displaced the hits and dropped recall to 0.12; neighbors of the top 3 hits at half weight gained 0.03. Reciprocal-rank fusion makes any extra ranking strong, so neighbor expansion belongs as candidate widening for a reranker rather than as a ranking signal.

**Iterative retrieval did nothing here.** Mean call latency of 0.8 seconds says the model nearly always replied that the first eight passages sufficed, so no second query ran. The strategy's follow-up text was not persisted in this run (it is from the next run on), so this reading is inferred from latency and identical rankings.

**Query decomposition hurt.** Fusing the sub-query rankings with the original diluted the strong single ranking (0.45 to 0.32). The sub-queries drop author names and specifics the embedding was using; cross-layer cases fell to zero.

**On the existing set nothing text-based works, by construction.** Its gold was chosen through the ontology's links, with median embedding rank 120, so rerank over 32 candidates cannot reach it (0.25). The link path stays at 0.57 there. This benchmark measures the links, not a retriever.

## Generation on the same day (for context)

Live held-out run with the embedding alone (`...-vista-Qwen_Qwen3-32B-20261117T233334Z.json`, 34 calls): recall 0.48, citation accuracy 0.47, evidence coverage 0.42, 17 of 17 answered, status correct 16 of 17; the ontology path on top of the embedding: 0.37 / 0.44 / 0.30. The one status miss: on the adversarial mouse-movement case the model answered from the eye-tracking passages without flagging the false premise (the ontology configuration flagged it in its gap note but still answered). Reranked retrieval has not yet been run through generation.

## Generation on the recommended path (added 00:25 UTC)

Routing then rerank was run through generation on the held-out set (`...-vista-Qwen_Qwen3-32B-20261118T000728Z.json`). It completed 15 of 17 cases before an out-of-memory incident on the job (caused by loading further embedding models beside the running generation; see verification.md) stopped the endpoint. Paired on those 15 cases against the embedding alone: retrieval recall 0.68 vs 0.45, citation accuracy 0.53 vs 0.45, evidence coverage 0.57 vs 0.37. The citing followed the retrieval.

## Embedding models (added 02:50 UTC, 2026-11-18)

Held-out recall at k = 8 / 16 / 32 / 64, vector-only ranking, 3,688-passage pool, review excluded (one model loaded at a time on the fresh job, port 60543):

| Embedding model | dims | recall@8 | @16 | @32 | @64 | median gold rank |
|---|---|---|---|---|---|---|
| Qwen/Qwen3-Embedding-0.6B (used throughout) | 1024 | 0.45 | 0.62 | 0.71 | 0.76 | 11 |
| BAAI/bge-m3 | 1024 | 0.41 | 0.55 | 0.67 | 0.77 | 13 |
| intfloat/e5-mistral-7b-instruct | 4096 | 0.29 | 0.33 | 0.39 | 0.47 | 80 |
| Qwen/Qwen3-Embedding-8B | 4096 | 0.46 | 0.59 | 0.74 | 0.82 | 10 |

The 8B ties the 0.6B at k=8 and gains only in the wider windows a reranker consumes. e5-mistral is served without the query instruction its model card expects, so it is measured as served, not at its best. Adding an instruction prefix to the query hurt both Qwen embedders (0.45 to 0.39 and 0.46 to 0.41 at k=8), so queries stay raw. A different embedder is not the lever; the rank of the gold passage inside the candidate window is.

## Cross-encoder rerank (added 02:50 UTC, 2026-11-18)

`BAAI/bge-reranker-v2-m3` through FlexServ's `/v1/rerank`, one call per question, about 0.15 s each, no generator involved. Recall at k = 8:

| Candidates from | embedding alone | xrerank 32 | xrerank 64 | route3 + xrerank 64 |
|---|---|---|---|---|
| Qwen3-Embedding-0.6B | 0.45 | 0.575 | 0.556 | 0.622 |
| Qwen3-Embedding-8B | 0.46 | 0.572 | 0.588 | 0.65 |

Against the listwise 32B rerank (0.575 alone, 0.666 with routing, tens of seconds per call), the cross-encoder gives up at most 0.04 recall and costs a fifth of a second. It is the recommended reranker: it runs whether or not a generator is loaded. The 8B embedder cannot sit beside the loaded 32B on one 95 GiB card, so the generation run uses the 0.6B candidates.

## Generation on the reranked paths (added 03:35 UTC, 2026-11-18, all 17 rows)

Held-out set, k = 8, one repetition, `Qwen/Qwen3-32B` as generator (`...-vista-Qwen_Qwen3-32B-20261118T025743Z.json`):

| Configuration | retrieval recall | citation accuracy | evidence coverage | false-premise case |
|---|---|---|---|---|
| vector-vista (embedding alone, baseline) | 0.48 | 0.47 | 0.42 | answered |
| route3 + cross-encoder 64 | 0.59 | 0.47 | 0.50 | abstained |
| listwise rerank 32 | 0.60 | 0.44 | 0.42 | abstained |
| route3 + listwise rerank 32 | 0.61 | 0.49 | 0.51 | abstained |

Every reranked path raises recall by about 0.12 and makes the model abstain on the false-premise question the baseline answered. The cross-encoder path equals the listwise paths on the answer metrics at no generator cost. The routed listwise path scored 0.68 / 0.53 / 0.57 on 15 of 17 rows the night before; listwise reranking varies between runs, so treat the two as a range. Contradiction and limiting-evidence coverage stay low (at most 0.5 and 0.17) on every path: those questions need something other than better ranking.

## The ontology path, corrected (added 04:40 UTC, 2026-11-18)

The shared-layer links were still unreviewed in every held-out run above, so those ontology-path numbers measured the class-tag boost alone. With the links promoted and expansion walking the evidence chain both ways, offline recall at k = 8 on the existing benchmark rose from 0.43 to 0.57 (hard filter) and 0.28 to 0.56 (soft), and the held-out set did not move (0.15 and 0.34). The reason is coverage, not ranking: the authored links touch 58 of 3,688 passages; 41 of 41 existing gold passages are linked, 2 of 52 held-out gold passages are. The graph works where the layer has been authored and is absent elsewhere. A graph that reaches whole publications (through the Publication entities and their `cites`/`reports` edges) rather than hand-linked passages is the proposed next step.

## Recommendation

Adopt routing then rerank as the retrieval path for held-out-style questions: 0.45 to 0.62 recall with the cross-encoder (a fifth of a second, no generator call) or 0.67 with the listwise 32B rerank (one extra generator call). Next, run it through generation to confirm the citing follows the retrieval, keep neighbor expansion only as candidate widening for the reranker, drop decomposition, and keep iteration only if a prompt that asks for a follow-up more often changes its behavior. The fusion-weight question for the ontology path (it helps when links exist, hurts when they do not) is unchanged by these results and still needs a fresh held-out split.

## Still to run

Repetitions on the reranked paths (one each so far); generation over the 8B embedder's candidates on a job without the 32B; a fresh held-out split for the fusion-weight question.

## Limitations

Sixteen scored held-out questions and ten existing ones; one repetition; gold chosen by the assistant and not yet reviewed; retrieval is deterministic but the rerank, decomposition and iteration depend on one model's replies at temperature 0. Neighbor results come from an offline sweep on the same vectors (seeds 1 to 3, weights 0.25 to 1.0), not from the results files. The iterate reading is inferred. Generation on the reranked paths is one repetition each.
