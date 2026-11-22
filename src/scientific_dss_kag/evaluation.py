import hashlib
import json
import math
import re
import time
from .browse import ontology
from . import __version__
from .models import AnswerCase, Backend, Mode, RetrievalRequest
from .domain import DOMAIN_LAYER, benchmark_cases


def metrics(retrieved: list[str], expected: list[str], k: int):
    if k < 1 or not expected:
        raise ValueError("positive k and nonempty relevance judgments required")
    expected = set(expected)
    top = retrieved[:k]
    recall = len(set(top) & expected) / len(expected)
    rr = next((1/r for r,v in enumerate(top, 1) if v in expected), 0.0)
    return {"recall_at_k": recall, "reciprocal_rank": rr}


def evaluate(retriever, k=3, cases=None):
    cases = cases if cases is not None else benchmark_cases(retriever.domain)
    if not cases:
        raise ValueError("benchmark requires cases")
    available = {e.id for e in retriever.evidence if e.review_status == "reviewed"}
    for case in cases:
        if not case["expected_ids"] or not set(case["expected_ids"]) <= available:
            raise ValueError("benchmark judgments must reference reviewed evidence")
    rows = []
    for mode in (Mode.lexical, Mode.hybrid, Mode.ontology):
        for case in cases:
            request = RetrievalRequest(query=case["query"], mode=mode, k=k, context=case["context"])
            response = retriever.retrieve(request)
            ids = [r["evidence"]["id"] for r in response["results"]]
            rows.append({"case_id": case["id"], "query": case["query"], "context": case["context"],
                         "mode": mode.value, "retrieved_ids": ids, "expected_ids": case["expected_ids"],
                         **metrics(ids, case["expected_ids"], k)})
    summary = {}
    for mode in ("lexical", "hybrid", "ontology"):
        selected = [r for r in rows if r["mode"] == mode]
        summary[mode] = {key: sum(r[key] for r in selected)/len(selected) for key in ("recall_at_k", "reciprocal_rank")}
    return {"version": __version__, "corpus_hash": retriever.corpus_hash,
            "benchmark_hash": hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),
            "ontology_version": ontology()["version"], "k": k, "vector_method": "signed-char-trigram-256",
            "fusion": "rrf-60", "split": "synthetic-smoke-only", "summary": summary, "rows": rows,
            "limitations": "Teaching smoke test; no held-out scientific evaluation, generated answers, or evidence of KAG superiority."}


class _Precomputed:
    """Embedding scores worked out once and replayed, so each backend is ranked on identical vectors without more model calls."""

    def __init__(self, settings, table):
        self.settings, self.table = settings, table

    def embedding_scores(self, query, evidence, corpus_hash):
        return self.table[query], []


def compare_backends(retriever, provider, store, k=3, cases=None):
    """Rank the benchmark with offline vectors, in-memory model embeddings and the pgvector index, and check that the
    last two agree. The corpus and each query are embedded once (len(cases) + 1 model calls); both score tables are
    computed from those same vectors."""
    cases = cases if cases is not None else benchmark_cases(retriever.domain)
    reviewed = [e for e in retriever.evidence if e.review_status == "reviewed"]
    model = provider.settings.embedding_model
    corpus_vectors, corpus_usage = provider.embed_corpus(reviewed)
    query_vectors, usage = {}, [{"operation": "corpus_embeddings", "usage": corpus_usage}]
    for case in cases:
        query_vectors[case["query"]], query_usage = provider.embed_query(case["query"])
        usage.append({"operation": "query_embedding", "usage": query_usage})
    memory = {q: {e.id: sum(a * b for a, b in zip(qv, cv)) for e, cv in zip(reviewed, corpus_vectors)} for q, qv in query_vectors.items()}
    stored = {q: store.scores(retriever.domain, model, retriever.corpus_hash, qv, reviewed) for q, qv in query_vectors.items()}
    max_diff = max(abs(memory[q][i] - stored[q][i]) for q in memory for i in memory[q])
    backends = {"offline": (Backend.offline, None), "openai_in_memory": (Backend.openai, _Precomputed(provider.settings, memory)),
                "pgvector": (Backend.pgvector, _Precomputed(provider.settings, stored))}
    rows = []
    for name, (backend, embedder) in backends.items():
        for mode in (Mode.hybrid, Mode.ontology):
            for case in cases:
                request = RetrievalRequest(query=case["query"], mode=mode, k=k, context=case["context"], backend=backend)
                ids = [r["evidence"]["id"] for r in retriever.retrieve(request, embedder)["results"]]
                rows.append({"backend": name, "mode": mode.value, "case_id": case["id"], "retrieved_ids": ids, "expected_ids": case["expected_ids"],
                             **metrics(ids, case["expected_ids"], k)})
    summary = {}
    for name in backends:
        for mode in ("hybrid", "ontology"):
            chosen = [r for r in rows if r["backend"] == name and r["mode"] == mode]
            summary[f"{name}/{mode}"] = {key: sum(r[key] for r in chosen) / len(chosen) for key in ("recall_at_k", "reciprocal_rank")}
    same_ranking = all(a["retrieved_ids"] == b["retrieved_ids"] for a in rows if a["backend"] == "openai_in_memory"
                       for b in rows if b["backend"] == "pgvector" and (a["mode"], a["case_id"]) == (b["mode"], b["case_id"]))
    return {"version": __version__, "domain": retriever.domain, "corpus_hash": retriever.corpus_hash, "embedding_model": model,
            "dimension": len(corpus_vectors[0]), "k": k, "cases": len(cases), "model_calls": len(usage),
            "max_abs_cosine_difference_memory_vs_pgvector": max_diff, "identical_rankings_memory_vs_pgvector": same_ranking,
            "summary": summary, "rows": rows,
            "limitations": "Synthetic teaching corpus with a handful of cases: the metrics saturate and do not rank the methods. "
                           "What this does show is that the database search reproduces the in-memory similarity. KAG is not included "
                           "(each KAG question costs 25 to 50 paid model calls)."}


def evaluate_inference(cases, classify, label):
    """Score a context classifier against gold class sets. `classify(query)` returns [{"class": ...}] or raises ClassifierError.
    Measures class inference only, not retrieval. A failed call is recorded and counted as an empty prediction."""
    from .context_inference import ClassifierError
    from .retrieval import CONCEPTS
    rows = []
    for case in cases:
        expected = set(case["expected"])
        if not expected or not expected <= CONCEPTS:
            raise ValueError("gold classes must be a nonempty subset of the ontology classes")
        try:
            predicted, error = [c["class"] for c in classify(case["query"])], None
        except ClassifierError:
            predicted, error = [], True
        hit = expected & set(predicted)
        rows.append({"id": case["id"], "expected": sorted(expected), "predicted": predicted, "error": bool(error),
                     "precision": len(hit) / len(predicted) if predicted else 0.0, "recall": len(hit) / len(expected),
                     "exact": set(predicted) == expected})
    n = len(rows)
    mean = lambda key: round(sum(r[key] for r in rows) / n, 4)
    return {"backend": label, "cases": n, "macro_precision": mean("precision"), "macro_recall": mean("recall"),
            "exact_matches": sum(r["exact"] for r in rows), "empty_predictions": sum(not r["predicted"] for r in rows),
            "errors": sum(r["error"] for r in rows), "rows": rows,
            "limitations": "Gold classes are an unreviewed draft; this scores class inference, not retrieval; a small set cannot rank backends reliably."}


# ---------------------------------------------------------------------------------------------------------------------
# Answer-level benchmark (2026-11-16). Retrieval is always offline and deterministic so that only generation varies.

CONFIGURATIONS = {
    "lexical": {"mode": "lexical"},
    "hybrid": {"mode": "hybrid"},
    "ontology-infer": {"mode": "ontology", "infer_context": True},
    "ontology-expand": {"mode": "ontology", "infer_context": True, "expand": "relations", "expand_depth": 2},
    "ontology-expand-rank": {"mode": "ontology", "infer_context": True, "expand": "relations", "expand_depth": 2, "rank_links": True},
    "ontology-soft-expand-rank": {"mode": "ontology", "infer_context": True, "soft_context": True, "expand": "relations", "expand_depth": 2, "rank_links": True},
    "ontology-soft-expand-rank-balanced": {"mode": "ontology", "infer_context": True, "soft_context": True, "expand": "relations", "expand_depth": 2, "rank_links": True, "layer_balance": True},
    # Real embeddings from the user-run endpoint (DSS_INFER_EMBEDDING_MODEL) in place of the offline trigram vector; the text
    # baseline and the ontology path on the same vectors (2026-11-17).
    "hybrid-vista": {"mode": "hybrid", "backend": "vista"},
    "ontology-soft-expand-rank-vista": {"mode": "ontology", "backend": "vista", "infer_context": True, "soft_context": True, "expand": "relations", "expand_depth": 2, "rank_links": True},
    # The same two without the token-overlap ranking: the embedding alone is the text signal.
    "vector-vista": {"mode": "hybrid", "backend": "vista", "fusion": "vector"},
    # Retrieval algorithms on top of the embedding alone (2026-11-17): paper-first routing and neighbor expansion are offline;
    # decompose, iterate and rerank spend one extra chat call per question (strategies.py).
    "vector-vista-route3": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "route_sources": 3},
    "vector-vista-neighbors1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "neighbors": 1},
    "vector-vista-route3-neighbors1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "route_sources": 3, "neighbors": 1},
    "vector-vista-decompose": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "decompose"},
    "vector-vista-iterate": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "iterate"},
    "vector-vista-rerank32": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "rerank", "candidates": 32},
    "vector-vista-route3-rerank32": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "route_sources": 3, "strategy": "rerank", "candidates": 32},
    "hybrid-route3": {"mode": "hybrid", "route_sources": 3},
    # Cross-encoder reranking through the job's rerank route (DSS_INFER_RERANK_MODEL), over wider candidate sets (2026-11-18).
    "vector-vista-xrerank32": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "xrerank", "candidates": 32},
    "vector-vista-xrerank64": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "xrerank", "candidates": 64},
    "ontology-soft-expand-rank-vector-vista-xrerank64": {"mode": "ontology", "backend": "vista", "fusion": "vector", "infer_context": True, "soft_context": True, "expand": "relations", "expand_depth": 2, "rank_links": True, "strategy": "xrerank", "candidates": 64},
    "vector-vista-route3-xrerank64": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "route_sources": 3, "strategy": "xrerank", "candidates": 64},
    "vector-vista-route6-xrerank64": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "route_sources": 6, "strategy": "xrerank", "candidates": 64},
    "ontology-soft-expand-rank-vector-vista": {"mode": "ontology", "backend": "vista", "fusion": "vector", "infer_context": True, "soft_context": True, "expand": "relations", "expand_depth": 2, "rank_links": True},
    # 2026-11-18 section D: per-paper cap in the final k, wider mixed candidate pools, and card-first (two-stage) retrieval
    "vector-vista-xrerank64-cap2": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "xrerank", "candidates": 64, "per_source_cap": 2},
    "vector-vista-xrerank64-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "xrerank", "candidates": 64, "per_source_cap": 1},
    "hybrid-vista-xrerank128": {"mode": "hybrid", "backend": "vista", "strategy": "xrerank", "candidates": 128},
    "hybrid-vista-xrerank128-cap2": {"mode": "hybrid", "backend": "vista", "strategy": "xrerank", "candidates": 128, "per_source_cap": 2},
    # wide draw with one passage per paper (2026-11-20): the channel analysis found lexical-only gold on Yanez, so the hybrid pool is kept
    "hybrid-vista-xrerank128-cap1": {"mode": "hybrid", "backend": "vista", "strategy": "xrerank", "candidates": 128, "per_source_cap": 1},
    "vector-vista-xrerank128-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "xrerank", "candidates": 128, "per_source_cap": 1},
    "cards10-xrerank64": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "cards", "candidates": 64, "keep_papers": 10},
    "cards15-xrerank64": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "cards", "candidates": 64, "keep_papers": 15},
    "cards10-xrerank64-cap2": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "cards", "candidates": 64, "keep_papers": 10, "per_source_cap": 2},
    # one passage per paper: the final k then holds k distinct papers, so paper recall at k approaches the card stage's recall at k papers
    "cards10-xrerank64-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "cards", "candidates": 64, "keep_papers": 10, "per_source_cap": 1},
    "cards15-xrerank64-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "cards", "candidates": 64, "keep_papers": 15, "per_source_cap": 1},
    # 2026-11-19 section D.3: the question rewritten as the passage a paper would contain, fused with the question, then the cross-encoder
    "hypo-vista-xrerank64": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "hypothetical", "candidates": 64},
    "hypo-vista-xrerank64-cap2": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "hypothetical", "candidates": 64, "per_source_cap": 2},
    "hypo-vista-xrerank64-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "hypothetical", "candidates": 64, "per_source_cap": 1},
    # question typing and facet retrieval (2026-11-19): one chat call per question (cached), one rerank per facet
    "facets-vista-xrerank64-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "facets", "candidates": 64, "per_source_cap": 1},
    "facets-vista-xrerank64-cap2": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "facets", "candidates": 64, "per_source_cap": 2},
    # extended: judged search with deeper papers and follow-up papers (strategies.py _extended); one chat call plus re-scorer calls per case.
    "extended-vista-xrerank64-cap1": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "extended", "candidates": 64, "per_source_cap": 1},
    "cards15-xrerank64-cap2": {"mode": "hybrid", "backend": "vista", "fusion": "vector", "strategy": "cards", "candidates": 64, "keep_papers": 15, "per_source_cap": 2},
}
VISTA_CONFIGURATIONS = tuple(name for name, c in CONFIGURATIONS.items() if c.get("backend") == "vista")
STRATEGY_CONFIGURATIONS = tuple(name for name, c in CONFIGURATIONS.items() if c.get("strategy"))
STRATEGY_KEYS = ("strategy", "candidates", "keep_papers", "per_source_cap")
OFFLINE_CONFIGURATIONS = tuple(name for name in CONFIGURATIONS if name not in VISTA_CONFIGURATIONS)


def default_configurations(embedder, strategies=None):
    """Every configuration the given runners can serve: offline ones always, vista ones with an embedder, strategies with a runner."""
    return [name for name in CONFIGURATIONS
            if (name not in VISTA_CONFIGURATIONS or embedder is not None) and (name not in STRATEGY_CONFIGURATIONS or strategies is not None)]
DEFAULT_ANSWER_K = 8  # gold sets hold 4 to 9 supporting passages; k=5 capped recall in the first pilot (2026-11-17)
# Fields a committed results row may carry. No prompts, passages, claim text, URLs, ports or usage.
ROW_FIELDS = ("case_id", "capability", "configuration", "repetition", "layers", "retrieved_ids", "retrieval_recall", "source_recall", "source_citation_accuracy", "dss_recall", "domain_recall",
              "status", "failure", "cited_ids", "citation_accuracy", "evidence_coverage", "limiting_coverage", "status_correct",
              "parse_failure", "finish_reason", "latency_s", "claim_count", "claim_lengths")
ANSWER_LIMITATIONS = ("Pipeline and generator check on a small corpus with offline trigram retrieval; not an ontology-effectiveness result. "
                      "Gold IDs are authored; a failed answer is counted, not averaged in as zero. Too few cases to rank configurations.")


def answer_cases(raw_cases):
    cases = [AnswerCase.model_validate(c) for c in raw_cases]
    if len({c.id for c in cases}) != len(cases):
        raise ValueError("benchmark case IDs must be unique")
    return cases


def request_for(case, configuration, k):
    """The deterministic retrieval request for one case under one named configuration."""
    config = dict(CONFIGURATIONS[configuration]) if isinstance(configuration, str) else dict(configuration)
    entities = case.entities if config.get("expand") == "relations" else []
    if config.get("layer_balance") and len(case.layers) < 2:
        config.pop("layer_balance")  # balance is meaningful only for cross-layer cases; single-layer cases run the same request
    backend = Backend(config.pop("backend", Backend.offline))
    for key in STRATEGY_KEYS:
        config.pop(key, None)  # strategy keys drive strategies.py, not the request
    return RetrievalRequest(query=case.query, k=k, layers=case.layers, backend=backend, infer_backend="offline", entities=entities,
                            exclude_sources=case.exclude_sources, **config)


def strategy_for(configuration):
    """(strategy name, candidate count) a configuration asks for, or (None, None)."""
    config = CONFIGURATIONS[configuration] if isinstance(configuration, str) else configuration
    return config.get("strategy"), config.get("candidates")


def retrieve_for(retriever, case, configuration, k, embedder=None, strategies=None):
    """One case's retrieval under one configuration: plain retriever, or a strategy when the configuration names one."""
    request = request_for(case, configuration, k)
    strategy, candidates = strategy_for(configuration)
    if strategy is None:
        return retriever.retrieve(request, embedder)
    if strategies is None:
        raise ValueError(f"configuration {configuration!r} needs a retrieval strategy runner (a Vista chat client)")
    if candidates:
        strategies.candidates = int(candidates)
    config = CONFIGURATIONS[configuration] if isinstance(configuration, str) else configuration
    strategies.keep_papers = int(config.get("keep_papers") or strategies.keep_papers)
    strategies.per_source_cap = int(config.get("per_source_cap") or 0)
    return strategies.run(request, strategy)


def check_gold(retriever, cases):
    """Every gold ID must be reviewed evidence in the layers the case searches. Missing IDs are an error, never a zero score."""
    missing = {}
    for case in cases:
        try:
            names = retriever.resolve_layers(case.layers)
        except ValueError as exc:
            raise ValueError(f"case {case.id}: {exc}") from None
        pool = [e for e in retriever.evidence_for(names) if e.review_status == "reviewed"]
        excluded = {e.id for e in pool if e.source_id in case.exclude_sources}
        available = {e.id for e in pool} - excluded
        gold = set(case.expected_ids) | set(case.supporting_ids) | set(case.limiting_ids)
        gone = sorted(gold - available)
        known_sources = {e.source_id for e in pool if e.id in available}
        gone += [f"source {s}" for s in case.expected_sources if s not in known_sources]
        if gone:
            missing[case.id] = gone + [f"{i} (in an excluded source)" for i in sorted(gold & excluded)]
    if missing:
        raise ValueError("gold evidence IDs are not reviewed evidence in the loaded layers (local-only passages missing?): " + json.dumps(missing))
    return True


def retrieval_diff(retriever, cases, configurations=None, k=5, embedder=None, strategies=None):
    """Top-k IDs per case and configuration, and whether any configuration differs from hybrid. The pre-run gate. Offline
    unless a configuration names the vista backend (embeds through `embedder`) or a strategy (one chat call per case)."""
    names = list(configurations or default_configurations(embedder, strategies))
    rows, any_difference = [], False
    for case in cases:
        per = {name: [r["evidence"]["id"] for r in retrieve_for(retriever, case, name, k, embedder, strategies)["results"]] for name in names}
        differs = {name: per[name] != per.get("hybrid", per[names[0]]) for name in names}
        any_difference = any_difference or any(v for n, v in differs.items() if n != "hybrid")
        rows.append({"case_id": case.id, "capability": case.capability, "top_k": per, "differs_from_hybrid": differs})
    return {"k": k, "configurations": names, "configurations_identical": not any_difference, "rows": rows}


def _ratio(numerator, denominator):
    return None if not denominator else len(numerator) / len(denominator)


def source_recall(case, retrieved_ids, source_of):
    """Fraction of the case's expected sources with at least one retrieved passage (None without source-level gold)."""
    if not case.expected_sources:
        return None
    hit = {source_of(eid) for eid in retrieved_ids}
    return _ratio({s for s in case.expected_sources if s in hit}, case.expected_sources)


def score_row(case, retrieved_ids, answer, layer_of, source_of=lambda eid: None):
    supporting, limiting = set(case.supporting_ids), set(case.limiting_ids)
    retrieved, status = set(retrieved_ids), answer.get("status")
    cited = {eid for claim in answer.get("claims", []) for eid in claim.get("evidence_ids", [])}
    expected_sources = set(case.expected_sources)
    row = {"retrieved_ids": list(retrieved_ids), "retrieval_recall": _ratio(retrieved & supporting, supporting),
           "source_recall": source_recall(case, retrieved_ids, source_of),
           # with source-level gold: the share of cited passages that come from an expected paper
           "source_citation_accuracy": _ratio({eid for eid in cited if source_of(eid) in expected_sources}, cited) if expected_sources else None,
           "status": status, "failure": answer.get("failure"), "cited_ids": sorted(cited),
           "citation_accuracy": _ratio(cited & (supporting | limiting), cited) if (supporting or limiting) else None,  # no passage gold: not scorable
           "evidence_coverage": _ratio(cited & supporting, supporting), "limiting_coverage": _ratio(cited & limiting, limiting),
           "status_correct": status == case.expected_status, "parse_failure": status == "failed",
           "finish_reason": answer.get("finish_reason"), "claim_count": len(answer.get("claims", [])),
           "claim_lengths": [len(c.get("text", "")) for c in answer.get("claims", [])]}
    if case.capability == "cross_layer":
        by_layer = {eid: layer_of(eid) for eid in supporting}
        for layer in ("dss", DOMAIN_LAYER):
            ids = {eid for eid, l in by_layer.items() if l == layer}
            row[f"{layer}_recall"] = _ratio(retrieved & ids, ids)
    else:
        row["dss_recall"] = row["domain_recall"] = None
    return row


def evaluate_answers(retriever, cases, generate, configurations=None, repetitions=1, k=5, clock=time.perf_counter, on_row=None, on_raw=None,
                     context_filter=None, generator_label="", model=None, embedder=None, benchmark="", strategies=None):
    """Run every case under every configuration `repetitions` times, generating an answer with `generate(query, retrieval) -> dict`.
    Retrieval is offline; only generation varies. Rows are passed to `on_row` as they complete (incremental writing) and never
    contain model text; claim text is returned separately in `raw` for the caller to keep under work/."""
    names = list(configurations or default_configurations(embedder, strategies))
    cases = list(cases)
    check_gold(retriever, cases)
    rows, raw = [], []
    for name in names:
        for case in cases:
            for repetition in range(1, int(repetitions) + 1):
                retrieval = retrieve_for(retriever, case, name, k, embedder, strategies)
                if context_filter is not None:
                    retrieval = {**retrieval, "results": [r for r in retrieval["results"] if context_filter(r)]}
                retrieved_ids = [r["evidence"]["id"] for r in retrieval["results"]]
                started = clock()
                answer = generate(case.query, retrieval)
                latency = clock() - started
                row = {"case_id": case.id, "capability": case.capability, "configuration": name, "repetition": repetition, "layers": case.layers,
                       **score_row(case, retrieved_ids, answer, retriever.layer_of, retriever.source_id_of), "latency_s": round(latency, 3)}
                row = {key: row.get(key) for key in ROW_FIELDS}
                rows.append(row)
                raw.append({"case_id": case.id, "configuration": name, "repetition": repetition, "claims": answer.get("claims", []),
                            "gaps": answer.get("gaps", []), "uncertainties": answer.get("uncertainties", [])})
                if on_row:
                    on_row(row)
                if on_raw:  # claim text as it is produced (2026-11-20), so a run cut off by the end of a job can still be judged
                    on_raw(raw[-1])
    return {"header": results_header(retriever, cases, names, k, repetitions, generator_label, model, rows, benchmark),
            "summary": summarize(rows, names), "rows": rows, "raw": raw}


def _mean(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 4) if values else None


def summarize(rows, names):
    metrics = ("retrieval_recall", "source_recall", "citation_accuracy", "source_citation_accuracy", "evidence_coverage", "limiting_coverage", "latency_s")
    out = {"by_configuration": {}, "by_capability": {}}
    for name in names:
        chosen = [r for r in rows if r["configuration"] == name]
        answered = [r for r in chosen if not r["parse_failure"]]
        out["by_configuration"][name] = {**{m: _mean(r[m] for r in answered) for m in metrics},
                                         "status_counts": {s: sum(r["status"] == s for r in chosen) for s in ("answered", "abstained", "failed")},
                                         "status_correct_rate": _mean(float(r["status_correct"]) for r in chosen),
                                         "parse_failure_rate": _mean(float(r["parse_failure"]) for r in chosen), "runs": len(chosen)}
    for capability in sorted({r["capability"] for r in rows}):
        out["by_capability"][capability] = {}
        for name in names:
            chosen = [r for r in rows if r["capability"] == capability and r["configuration"] == name and not r["parse_failure"]]
            out["by_capability"][capability][name] = {m: _mean(r[m] for r in chosen) for m in ("evidence_coverage", "limiting_coverage", "citation_accuracy")}
    return out


def results_header(retriever, cases, names, k, repetitions, generator_label, model, rows, benchmark=""):
    sources = {}
    for unit_name, unit in retriever.layers.items():
        for source in unit.corpus["sources"]:
            sources[source["id"]] = hashlib.sha256(source["text"].encode()).hexdigest()
    return {"version": __version__, "domain": retriever.domain, "corpus_hash": retriever.corpus_hash, "layer_hashes": retriever.layer_hashes,
            "layer_source_hashes": sources, "benchmark_hash": hashlib.sha256(json.dumps([c.model_dump() for c in cases], sort_keys=True).encode()).hexdigest(),
            "ontology_version": ontology()["version"], "benchmark": benchmark, "generator": generator_label, "model": model, "k": k, "repetitions": repetitions,
            "configurations": names, "cases": len(cases), "total_calls": len(rows), "limitations": ANSWER_LIMITATIONS}


def _grams(text, n):
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def assert_no_verbatim(raw, passages, n=8):
    """Refuse to let claim text that repeats any `n`-word run of a passage be written where it could be committed."""
    corpus_grams = set()
    for passage in passages:
        corpus_grams |= _grams(passage, n)
    for item in raw:
        for claim in item.get("claims", []):
            if _grams(claim.get("text", ""), n) & corpus_grams:
                raise ValueError(f"case {item['case_id']} ({item['configuration']}): a claim repeats passage text verbatim; keep it under work/ only")
    return True


RETRIEVAL_ROW_FIELDS = ("case_id", "capability", "configuration", "layers", "retrieved_ids", "retrieval_recall", "source_recall", "card_recall", "top3_recall", "dss_recall", "domain_recall",
                        "strategy", "strategy_calls", "strategy_parse_failure", "strategy_latency_s", "strategy_detail", "routing_kept", "neighbors_added")


def evaluate_retrieval(retriever, cases, configurations=None, k=DEFAULT_ANSWER_K, embedder=None, strategies=None, on_row=None, benchmark=""):
    """Retrieval metrics only (no generation): supporting-gold recall at k and in the top 3, per case and configuration, with the
    strategy and routing records. Offline for offline configurations; one embedding call per query for vista ones; one chat call
    per case for strategy ones. Adversarial cases are listed but excluded from the summary means."""
    configurations = list(configurations or default_configurations(embedder, strategies))
    names = [c if isinstance(c, str) else json.dumps(c, sort_keys=True) for c in configurations]  # a dict configuration is labelled by its JSON
    cases = list(cases)
    check_gold(retriever, cases)
    rows = []
    for name, configuration in zip(names, configurations):
        for case in cases:
            retrieval = retrieve_for(retriever, case, configuration, k, embedder, strategies)
            ids = [r["evidence"]["id"] for r in retrieval["results"]]
            supporting = set(case.supporting_ids)
            row = {"case_id": case.id, "capability": case.capability, "configuration": name, "layers": case.layers, "retrieved_ids": ids,
                   "retrieval_recall": _ratio(set(ids) & supporting, supporting), "top3_recall": (_ratio(set(ids[:3]) & supporting, supporting) if len(supporting) <= 3 else len(set(ids[:3]) & supporting) / 3) if supporting else None,
                   "source_recall": source_recall(case, ids, retriever.source_id_of),
                   "dss_recall": None, "domain_recall": None, "strategy": (retrieval.get("strategy") or {}).get("name"),
                   "strategy_calls": (retrieval.get("strategy") or {}).get("calls", 0), "strategy_parse_failure": (retrieval.get("strategy") or {}).get("parse_failure"),
                   "strategy_latency_s": (retrieval.get("strategy") or {}).get("latency_s"),
                   # the model-written queries (decompose, iterate) or the count of reranked IDs: never passage text
                   "strategy_detail": {k: v for k, v in (retrieval.get("strategy") or {}).items() if k in ("sub_queries", "follow_up", "reranked", "candidates", "papers_kept", "cards_scored", "cards_available", "fallback", "per_source_cap", "error", "hypothetical_chars", "shape", "facets_cached", "slots")} or None,
                   # card-first retrieval: the share of expected papers the card stage kept (the ceiling of the passage stage)
                   "card_recall": (_ratio(set((retrieval.get("strategy") or {}).get("papers_kept", [])) & set(case.expected_sources), set(case.expected_sources))
                                   if case.expected_sources and "papers_kept" in (retrieval.get("strategy") or {}) else None),
                   "routing_kept": (retrieval.get("routing") or {}).get("kept"), "neighbors_added": retrieval.get("neighbors_added") or []}
            if case.capability == "cross_layer":
                by_layer = {eid: retriever.layer_of(eid) for eid in supporting}
                for layer in ("dss", DOMAIN_LAYER):
                    layer_ids = {eid for eid, l in by_layer.items() if l == layer}
                    row[f"{layer}_recall"] = _ratio(set(ids) & layer_ids, layer_ids)
            row = {key: row.get(key) for key in RETRIEVAL_ROW_FIELDS}
            rows.append(row)
            if on_row:
                on_row(row)
    scored = [r for r in rows if not next(c for c in cases if c.id == r["case_id"]).adversarial]
    summary = {"by_configuration": {}, "by_capability": {}}
    for name in names:
        chosen = [r for r in scored if r["configuration"] == name]
        summary["by_configuration"][name] = {"retrieval_recall": _mean(r["retrieval_recall"] for r in chosen), "source_recall": _mean(r["source_recall"] for r in chosen), "card_recall": _mean(r["card_recall"] for r in chosen), "top3_recall": _mean(r["top3_recall"] for r in chosen),
                                             "strategy_calls": sum(r["strategy_calls"] or 0 for r in rows if r["configuration"] == name),
                                             "strategy_parse_failures": sum(1 for r in rows if r["configuration"] == name and r["strategy_parse_failure"]),
                                             "strategy_latency_s": _mean(r["strategy_latency_s"] for r in rows if r["configuration"] == name), "cases": len(chosen)}
    for capability in sorted({r["capability"] for r in scored}):
        summary["by_capability"][capability] = {name: _mean(r["retrieval_recall"] for r in scored if r["capability"] == capability and r["configuration"] == name) for name in names}
    header = results_header(retriever, cases, names, k, 1, "none (retrieval only)", None, rows, benchmark)
    header["limitations"] = "Retrieval metrics only: supporting-gold recall at k and in the top 3; no answer was generated. " + ANSWER_LIMITATIONS
    return {"header": header, "summary": summary, "rows": rows}
