"""Paper-first routing, neighbor expansion, the model-backed retrieval strategies (fake chat) and the retrieval-only evaluation. Offline."""
import json
import pytest
from scientific_dss_kag.evaluation import CONFIGURATIONS, STRATEGY_CONFIGURATIONS, answer_cases, evaluate_retrieval, request_for, retrieve_for, strategy_for
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.retrieval import Retriever
from scientific_dss_kag.strategies import STRATEGIES, RetrievalStrategies, _fuse, _json_object


def ids(result):
    return [r["evidence"]["id"] for r in result["results"]]


def test_route_sources_keeps_the_best_sources_and_never_drops_domain_passages(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    assert r._source_profile["dk-review-1"] and "synthetic" in r._source_profile["dk-review-1"]  # title words are in the profile
    res = r.retrieve(RetrievalRequest(query="highlighting review", mode="hybrid", k=10, layers=["dss", "domain"], route_sources=1))
    assert res["routing"]["kept"] == ["dk-review-1"] and res["method"].endswith("+route1")
    assert all(x["layer"] == "domain" or x["source"]["id"] == "dk-review-1" for x in res["results"])
    assert res["routing"]["scores"][0]["metadata_overlap"] > 0
    off = r.retrieve(RetrievalRequest(query="highlighting review", mode="hybrid", k=10, layers=["dss", "domain"]))
    assert off["routing"] is None and len(ids(off)) >= len(ids(res))


def test_neighbors_add_adjacent_passages_and_are_refused_in_lexical_mode(pilot):
    r = Retriever(domain="groundwater-subsidence")
    # Synthetic domain passages are each their own source position; neighbors come from the same source only.
    res = r.retrieve(RetrievalRequest(query="MODFLOW", mode="hybrid", k=2, neighbors=1))
    assert res["method"].endswith("+neighbors1") and isinstance(res["neighbors_added"], list)
    with pytest.raises(ValueError, match="neighbors"):
        r.retrieve(RetrievalRequest(query="MODFLOW", mode="lexical", k=2, neighbors=1))


def test_neighbors_recover_the_adjacent_gold_passage(dss_layer):
    # Build a layer whose source has three consecutive passages; the question matches the middle one only.
    def mutate(files):
        src = files["corpus"]["sources"][1]  # dk-primary-1
        texts = ["Participants were recruited from the university and completed a tutorial on the visualization.",
                 "Highlighting interventions were rated distracting by half of the participants in the experiment.",
                 "Accuracy for the group with highlighting did not differ from the control group accuracy."]
        src["text"] = "\n\n".join(texts)
        import hashlib
        h = hashlib.sha256(src["text"].encode()).hexdigest()
        files["corpus"]["evidence"] = [e for e in files["corpus"]["evidence"] if e["source_id"] != "dk-primary-1"]
        pos = 0
        for i, t in enumerate(texts, 1):
            files["corpus"]["evidence"].append({"id": f"ev-dk-primary-1-{i:03d}", "source_id": "dk-primary-1", "source_hash": h, "passage": t, "start": pos, "end": pos + len(t),
                                                "concepts": ["Evidence"], "review_status": "reviewed", "origin": "synthetic_test"})
            pos += len(t) + 2
        files["links"]["links"] = [l for l in files["links"]["links"] if l["evidence_id"] != "ev-dk-primary-1-001"]
    dss_layer(mutate)
    r = Retriever(domain="groundwater-subsidence")
    plain = r.retrieve(RetrievalRequest(query="distracting highlighting interventions participants", mode="hybrid", k=1, layers=["dss"]))
    assert ids(plain) == ["ev-dk-primary-1-002"]
    one = r.retrieve(RetrievalRequest(query="distracting highlighting interventions participants", mode="hybrid", k=1, layers=["dss"], neighbors=1))
    assert set(one["neighbors_added"]) == {"ev-dk-primary-1-001", "ev-dk-primary-1-003"}  # the hit's two neighbors join the fusion
    three = r.retrieve(RetrievalRequest(query="distracting highlighting interventions participants", mode="hybrid", k=3, layers=["dss"], neighbors=1))
    assert {"ev-dk-primary-1-001", "ev-dk-primary-1-002"} <= set(ids(three))  # the boosted neighbor reaches the top 3 beside the hit


class FakeReply:
    def __init__(self, content):
        self.content = content


def fake_chat(script):
    """Returns replies in order; records prompts."""
    calls = []

    def chat(messages, max_tokens=300, timeout=120):
        calls.append(messages[-1]["content"])
        return FakeReply(script[min(len(calls) - 1, len(script) - 1)])
    chat.calls = calls
    return chat


def test_json_object_and_fuse_helpers():
    assert _json_object('<think>x</think> ```json {"a": 1} ```') == {"a": 1}
    assert _json_object("no json") is None and _json_object(None) is None and _json_object("[1, 2]") is None
    a = [{"evidence": {"id": "x"}, "score": 1}, {"evidence": {"id": "y"}, "score": 0.5}]
    b = [{"evidence": {"id": "y"}, "score": 1}, {"evidence": {"id": "z"}, "score": 0.5}]
    assert [r["evidence"]["id"] for r in _fuse([a, b], 3)] == ["y", "x", "z"]


def test_strategies_decompose_iterate_rerank_with_a_fake_model(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    base = RetrievalRequest(query="highlighting", mode="hybrid", k=2, layers=["dss", "domain"])
    # decompose: two sub-queries, one of which reaches the MODFLOW domain passage the original never would
    chat = fake_chat(['{"queries": ["highlighting distraction", "MODFLOW inputs"]}'])
    out = RetrievalStrategies(r, chat).run(base, "decompose")
    assert out["strategy"]["sub_queries"] == ["highlighting distraction", "MODFLOW inputs"] and out["strategy"]["calls"] == 1 and not out["strategy"]["parse_failure"]
    assert len(ids(out)) == 2 and "highlighting" in chat.calls[0]
    # iterate: the follow-up query adds the domain passage; a null follow-up keeps round one
    chat = fake_chat(['{"query": "MODFLOW inputs"}'])
    out = RetrievalStrategies(r, chat).run(base, "iterate")
    assert out["strategy"]["follow_up"] == "MODFLOW inputs" and "[ev-dk-" in chat.calls[0]
    out2 = RetrievalStrategies(r, fake_chat(['{"query": null}'])).run(base, "iterate")
    assert out2["strategy"]["follow_up"] is None and ids(out2) == ids(r.retrieve(base))
    # rerank: the model's order wins, unknown IDs are ignored, the rest fill in; an unparseable reply keeps the baseline order
    wide = r.retrieve(base.model_copy(update={"k": 4}))
    last = ids(wide)[-1]
    chat = fake_chat([json.dumps({"ranked_ids": [last, "ev-dk-nope-001"]})])
    out = RetrievalStrategies(r, chat, candidates=4).run(base, "rerank")
    assert ids(out)[0] == last and len(ids(out)) == 2 and out["strategy"]["candidates"] == len(ids(wide)) and out["strategy"]["reranked"] == 1
    out = RetrievalStrategies(r, fake_chat(["garbage"]), candidates=4).run(base, "rerank")
    assert out["strategy"]["parse_failure"] is True and ids(out) == ids(wide)[:2]
    # a transport failure is a parse failure, not an exception
    def boom(messages, max_tokens=300, timeout=120):
        raise RuntimeError("down")
    out = RetrievalStrategies(r, boom).run(base, "decompose")
    assert out["strategy"]["parse_failure"] is True and ids(out) == ids(r.retrieve(base))
    with pytest.raises(ValueError, match="unknown strategy"):
        RetrievalStrategies(r, boom).run(base, "magic")


def test_strategy_configurations_route_through_retrieve_for_and_retrieval_only_evaluation(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    assert set(STRATEGY_CONFIGURATIONS) == {n for n, c in CONFIGURATIONS.items() if c.get("strategy")} and STRATEGY_CONFIGURATIONS
    assert strategy_for("vector-vista-rerank32") == ("rerank", 32) and strategy_for("hybrid") == (None, None)
    case = answer_cases([{"id": "c", "query": "highlighting", "context": ["Finding"], "expected_ids": ["ev-dk-review-1-001"], "layers": ["dss", "domain"]}])[0]
    assert request_for(case, "vector-vista-rerank32", 8).k == 8  # strategy keys never reach the request
    with pytest.raises(ValueError, match="strategy runner"):
        retrieve_for(r, case, "vector-vista-rerank32", 8)
    offline_rerank = {"mode": "hybrid", "strategy": "rerank", "candidates": 4}
    runner = RetrievalStrategies(r, fake_chat(['{"ranked_ids": ["ev-dk-review-1-001"]}']))
    out = retrieve_for(r, case, offline_rerank, 2, strategies=runner)
    assert ids(out)[0] == "ev-dk-review-1-001" and runner.candidates == 4
    result = evaluate_retrieval(r, [case], ["hybrid", "hybrid-route3", offline_rerank], k=2, strategies=runner)
    names = list(result["summary"]["by_configuration"])
    assert names[:2] == ["hybrid", "hybrid-route3"] and result["header"]["generator"] == "none (retrieval only)" and result["header"]["total_calls"] == 3
    rows = {rw["configuration"]: rw for rw in result["rows"] if isinstance(rw["configuration"], str)}
    assert rows["hybrid"]["retrieval_recall"] == 1.0 and rows["hybrid-route3"]["routing_kept"]
    assert all("passage" not in json.dumps(rw) for rw in result["rows"])


def test_cards_strategy_keeps_papers_then_reranks_their_passages_and_caps_per_source(dss_layer):
    from scientific_dss_kag.cards import CardDoc
    from scientific_dss_kag.models import RetrievalRequest
    from scientific_dss_kag.retrieval import Retriever
    from scientific_dss_kag.strategies import RetrievalStrategies
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    pool = [e for e in r.evidence_for(r.resolve_layers(["dss"])) if e.review_status == "reviewed"]
    sources = sorted({e.source_id for e in pool})
    assert len(sources) >= 2
    cards = [CardDoc(id=f"card-{s}", source_id=s, source_hash="h", passage=f"card for {s}") for s in sources]
    reranks = []
    def fake_rerank(query, documents, top_n=None):
        reranks.append(len(documents))
        return [(i, 1.0 - i * 0.01) for i in range(len(documents))][: (top_n or len(documents))]
    base = RetrievalRequest(query="highlighting distraction", k=4, layers=["dss"], mode="hybrid")
    strat = RetrievalStrategies(r, chat=None, rerank=fake_rerank, cards=cards, keep_papers=1, candidates=8, per_source_cap=2)
    out = strat.run(base, "cards")
    kept = out["strategy"]["papers_kept"]
    assert kept == [sources[0]] and out["strategy"]["name"] == "cards" and out["strategy"]["cards_scored"] == len(sources) and out["strategy"]["calls"] == 2
    assert all(res["evidence"]["source_id"] == sources[0] for res in out["results"])  # stage two searched only the kept paper
    assert reranks[0] == len(sources)  # one rerank call over every card, then one over the passages
    # per-source cap: with two sources kept and cap 1, the top k spreads over both papers when both have passages
    strat2 = RetrievalStrategies(r, chat=None, rerank=fake_rerank, cards=cards, keep_papers=2, candidates=8, per_source_cap=1)
    out2 = strat2.run(base, "cards")
    srcs = [res["evidence"]["source_id"] for res in out2["results"]]
    assert len(set(srcs)) == min(2, len(srcs)) or len(out2["results"]) <= 1
    # no cards for the layer: falls back to xrerank and says so
    out3 = RetrievalStrategies(r, chat=None, rerank=fake_rerank, cards=[], candidates=8).run(base, "cards")
    assert out3["strategy"]["fallback"] == "no cards" and out3["strategy"]["papers_kept"] == []


def test_only_sources_restricts_the_pool_and_rejects_unknown_ids(dss_layer):
    import pytest
    from scientific_dss_kag.models import RetrievalRequest
    from scientific_dss_kag.retrieval import Retriever
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    pool = [e for e in r.evidence_for(r.resolve_layers(["dss"])) if e.review_status == "reviewed"]
    sid = pool[0].source_id
    out = r.retrieve(RetrievalRequest(query="highlighting", k=8, layers=["dss"], mode="lexical", only_sources=[sid]))
    assert out["results"] and all(res["evidence"]["source_id"] == sid for res in out["results"])
    with pytest.raises(ValueError):
        r.retrieve(RetrievalRequest(query="highlighting", k=8, layers=["dss"], mode="lexical", only_sources=["dk-nope"]))


def test_card_recall_reported_for_paper_level_cases(dss_layer, monkeypatch):
    from scientific_dss_kag.cards import CardDoc
    from scientific_dss_kag.evaluation import CONFIGURATIONS, evaluate_retrieval
    monkeypatch.setitem(CONFIGURATIONS, "cards-offline-test", {"mode": "hybrid", "strategy": "cards", "candidates": 8, "keep_papers": 10})  # no embedder in tests
    from scientific_dss_kag.models import AnswerCase
    from scientific_dss_kag.retrieval import Retriever
    from scientific_dss_kag.strategies import RetrievalStrategies
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    pool = [e for e in r.evidence_for(r.resolve_layers(["dss"])) if e.review_status == "reviewed"]
    sources = sorted({e.source_id for e in pool})
    cards = [CardDoc(id=f"card-{s}", source_id=s, source_hash="h", passage=f"card for {s}") for s in sources]
    strat = RetrievalStrategies(r, chat=None, rerank=lambda q, d, top_n=None: [(i, 1.0) for i in range(len(d))][: (top_n or len(d))], cards=cards)
    case = AnswerCase(id="c1", query="highlighting", context=["Evidence"], expected_sources=[sources[0]], layers=["dss"])
    result = evaluate_retrieval(r, [case], ["cards-offline-test"], 4, None, strat)
    row = result["rows"][0]
    assert row["card_recall"] == 1.0 and row["strategy_detail"]["papers_kept"][0] == sources[0] and result["summary"]["by_configuration"]["cards-offline-test"]["card_recall"] == 1.0


def test_hypothetical_strategy_fuses_the_rewritten_query_and_reranks_against_the_question(dss_layer):
    from scientific_dss_kag.models import RetrievalRequest
    from scientific_dss_kag.retrieval import Retriever
    from scientific_dss_kag.strategies import RetrievalStrategies
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    asked, reranked = [], []

    class Reply:
        def __init__(self, content): self.content = content

    def fake_chat(messages, max_tokens=300, timeout=120):
        asked.append(messages[-1]["content"])
        return Reply('{"passage": "Highlighting the relevant marks reduced distraction for novice users in the controlled study."}')

    def fake_rerank(query, documents, top_n=None):
        reranked.append((query, len(documents)))
        return [(i, 1.0 - i * 0.01) for i in range(len(documents))][: (top_n or len(documents))]

    base = RetrievalRequest(query="highlighting distraction", k=3, layers=["dss"], mode="hybrid")
    strat = RetrievalStrategies(r, chat=fake_chat, rerank=fake_rerank, candidates=8, per_source_cap=2)
    out = strat.run(base, "hypothetical")
    rec = out["strategy"]
    assert rec["name"] == "hypothetical" and rec["calls"] == 2 and rec["parse_failure"] is False and rec["error"] is None
    assert rec["hypothetical_chars"] > 0 and rec["candidates"] <= 8 and rec["reranked"] == min(3, rec["candidates"])
    assert "Question: highlighting distraction" in asked[0]
    assert reranked[0][0] == "highlighting distraction"  # the cross-encoder sees the original question, not the rewrite
    assert len(out["results"]) <= 3 and all("score" in res for res in out["results"])
    again = strat.run(base, "hypothetical")  # a second configuration on the same question reuses the rewrite
    assert again["strategy"]["rewrite_cached"] is True and again["strategy"]["calls"] == 1 and len(asked) == 1
    # the model text never appears in the record: only its length
    assert "Highlighting the relevant marks" not in json.dumps(rec)
    # an unusable reply keeps the question-only pool and says so
    bad = RetrievalStrategies(r, chat=lambda *a, **k: Reply("no json here"), rerank=fake_rerank, candidates=8)
    out2 = bad.run(base, "hypothetical")
    assert out2["strategy"]["parse_failure"] is True and out2["strategy"]["hypothetical_chars"] == 0 and len(out2["results"]) <= 3
    # a failing reranker is recorded by exception class and the fused pool order stands
    def boom(query, documents, top_n=None): raise RuntimeError("down")
    out3 = RetrievalStrategies(r, chat=fake_chat, rerank=boom, candidates=8).run(base, "hypothetical")
    assert out3["strategy"]["error"] == "RuntimeError" and out3["strategy"]["parse_failure"] is True


def test_hypothetical_configurations_are_registered_with_two_calls_per_case():
    from scientific_dss_kag.evaluation import CONFIGURATIONS, STRATEGY_CONFIGURATIONS
    for name in ("hypo-vista-xrerank64", "hypo-vista-xrerank64-cap2", "hypo-vista-xrerank64-cap1"):
        assert CONFIGURATIONS[name]["strategy"] == "hypothetical" and name in STRATEGY_CONFIGURATIONS
    assert CONFIGURATIONS["hypo-vista-xrerank64-cap1"]["per_source_cap"] == 1


def test_facets_strategy_reserves_half_for_the_question_and_fills_from_facets(dss_layer, tmp_path):
    from scientific_dss_kag.models import RetrievalRequest
    from scientific_dss_kag.retrieval import Retriever
    from scientific_dss_kag.strategies import RetrievalStrategies
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    asked, reranked = [], []

    class Reply:
        def __init__(self, content): self.content = content

    def fake_chat(messages, max_tokens=300, timeout=120):
        asked.append(messages[-1]["content"])
        return Reply('{"shape": "enumeration", "sub_questions": ["which highlighting interventions distract novices", "which adaptive guidance reduces distraction", "ignored", "ignored too", "fifth is dropped"]}')

    def fake_rerank(query, documents, top_n=None):
        reranked.append(query)
        return [(i, 1.0 - i * 0.01) for i in range(len(documents))][: (top_n or len(documents))]

    cache = tmp_path / "facets.json"
    base = RetrievalRequest(query="What distracts novice users of adaptive visualizations?", k=4, layers=["dss"], mode="hybrid")
    strat = RetrievalStrategies(r, chat=fake_chat, rerank=fake_rerank, candidates=8, per_source_cap=0, facets_cache=cache)
    out = strat.run(base, "facets")
    rec = out["strategy"]
    assert rec["name"] == "facets" and rec["shape"] == "enumeration" and len(rec["sub_queries"]) == 4  # MAX_FACETS
    assert rec["facets_cached"] is False and rec["parse_failure"] is False and rec["error"] is None
    assert rec["calls"] == 1 + 1 + 4 and rec["reranked"] == 5  # one chat, one rerank for the question, one per facet
    assert reranked[0] == base.query and reranked[1] == "which highlighting interventions distract novices"  # each facet is reranked against itself
    assert len(out["results"]) <= 4 and len({x["evidence"]["id"] for x in out["results"]}) == len(out["results"])  # deduplicated
    assert rec["slots"]["original"] + rec["slots"]["facets"] == len(out["results"]) and rec["slots"]["original"] >= 1
    # the typing is cached: a new runner on the same cache file spends no chat call
    again = RetrievalStrategies(r, chat=lambda *a, **k: (_ for _ in ()).throw(AssertionError("chat must not be called")), rerank=fake_rerank, candidates=8, facets_cache=cache)
    out2 = again.run(base, "facets")
    assert out2["strategy"]["facets_cached"] is True and out2["strategy"]["calls"] == 5 and len(asked) == 1
    stored = json.loads(cache.read_text())
    assert len(stored) == 1 and list(stored.values())[0]["question"] == base.query  # auditable: the question sits beside its facets
    # a single-facet shape sharpens the question and reranks the fused pool against the original question
    single = RetrievalStrategies(r, chat=lambda *a, **k: Reply('{"shape": "specific", "sub_questions": ["highlighting distraction novices", "extra ignored"]}'), rerank=fake_rerank, candidates=8)
    reranked.clear()
    out3 = single.run(base, "facets")
    assert out3["strategy"]["shape"] == "specific" and out3["strategy"]["sub_queries"] == ["highlighting distraction novices"]
    assert out3["strategy"]["slots"] == {"original": len(out3["results"]), "facets": 0} and reranked == [base.query]
    # an unusable typing reply falls back to plain xrerank and is not cached
    bad_cache = tmp_path / "bad.json"
    bad = RetrievalStrategies(r, chat=lambda *a, **k: Reply('{"shape": "poem"}'), rerank=fake_rerank, candidates=8, facets_cache=bad_cache)
    out4 = bad.run(base, "facets")
    assert out4["strategy"]["parse_failure"] is True and out4["strategy"]["shape"] is None and out4["strategy"]["calls"] == 2 and not bad_cache.exists()
    # a facet whose rerank fails is skipped and named; the question's own ranking stands
    calls = {"n": 0}
    def flaky(query, documents, top_n=None):
        calls["n"] += 1
        if query.startswith("which adaptive"): raise RuntimeError("down")
        return fake_rerank(query, documents, top_n)
    out5 = RetrievalStrategies(r, chat=fake_chat, rerank=flaky, candidates=8).run(base, "facets")
    assert out5["strategy"]["error"] == "RuntimeError" and out5["strategy"]["parse_failure"] is False and len(out5["results"]) <= 4


def test_facets_configurations_are_registered_and_route_through_retrieve_for(dss_layer):
    from scientific_dss_kag.evaluation import CONFIGURATIONS, STRATEGY_CONFIGURATIONS, answer_cases, retrieve_for
    from scientific_dss_kag.retrieval import Retriever
    from scientific_dss_kag.strategies import RetrievalStrategies, STRATEGIES
    assert "facets" in STRATEGIES
    for name in ("facets-vista-xrerank64-cap1", "facets-vista-xrerank64-cap2"):
        assert CONFIGURATIONS[name]["strategy"] == "facets" and CONFIGURATIONS[name]["candidates"] == 64 and name in STRATEGY_CONFIGURATIONS
    assert CONFIGURATIONS["facets-vista-xrerank64-cap1"]["per_source_cap"] == 1
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    class Reply:
        def __init__(self, content): self.content = content
    strat = RetrievalStrategies(r, chat=lambda *a, **k: Reply('{"shape": "enumeration", "sub_questions": ["a", "b"]}'),
                                rerank=lambda q, d, top_n=None: [(i, 1.0) for i in range(min(top_n or len(d), len(d)))], candidates=8)
    case = answer_cases([{"id": "c1", "query": "highlighting distraction", "context": ["Evidence"], "expected_ids": ["ev-dk-primary-1-001"], "capability": "factual", "layers": ["dss"]}])[0]
    offline = {**CONFIGURATIONS["facets-vista-xrerank64-cap1"], "backend": "offline"}  # the vista backend needs an embedder; the routing is what is tested
    out = retrieve_for(r, case, offline, 3, None, strat)
    assert out["strategy"]["name"] == "facets" and out["strategy"]["per_source_cap"] == 1 and len(out["results"]) <= 3
