"""The extended (judged, dug, follow-up) retrieval strategy with a fake retriever, chat and re-scorer. Offline."""
import json
import pytest
from scientific_dss_kag import strategies as strategies_module
from scientific_dss_kag.evaluation import CONFIGURATIONS, STRATEGY_CONFIGURATIONS, request_for, strategy_for
from scientific_dss_kag.models import Evidence, RetrievalRequest
from scientific_dss_kag.strategies import RetrievalStrategies

HASH = "a" * 64


def ev(source, n, text=None, start=None):
    return Evidence(id=f"{source}-{n:03d}", source_id=source, source_hash=HASH, passage=text or f"{source} passage {n} SECRET", start=n * 10 if start is None else start,
                    end=n * 10 + 5, concepts=[], review_status="reviewed", origin="test")


def result(e, score=1.0):
    return {"score": score, "evidence": e.model_dump(), "source": {"id": e.source_id, "title": f"Title {e.source_id}"}, "layer": "dss"}


class FakeRetriever:
    """retrieve() returns the scripted ranking for the query; evidence_for() the whole pool."""
    def __init__(self, pool, rankings):
        self.pool, self.rankings, self.queries = pool, rankings, []

    def resolve_layers(self, names):
        return list(names)

    def evidence_for(self, names):
        return self.pool

    def retrieve(self, request, embedder=None):
        self.queries.append((request.query, request.k))
        return {"method": "fake", "results": [result(e) for e in self.rankings.get(request.query, [])][:request.k]}


class Reply:
    def __init__(self, content):
        self.content = content


def rerank_by_number(query, documents, top_n=None):
    """Scores a document by the number after 'score=' in it (default 0.5); highest first."""
    scored = []
    for i, d in enumerate(documents):
        scored.append((i, float(d.split("score=")[1].split()[0]) if "score=" in d else 0.5))
    scored.sort(key=lambda t: -t[1])
    return scored[: top_n or len(documents)]


def world(n_sources=3, per_source=3):
    pool = [ev(f"s{s}", n) for s in range(1, n_sources + 1) for n in range(1, per_source + 1)]
    first = [ev(f"s{s}", 2) for s in range(1, n_sources + 1)]
    return pool, first


def judge_reply(labels, follow_ups=("how does clay compaction work", "which rates matter"), missing="things"):
    return json.dumps({"useful": labels, "missing": missing, "follow_ups": list(follow_ups)})


def strat(retriever, reply, **kw):
    asked = []

    def chat(messages, max_tokens=300, timeout=120):
        asked.append(messages[-1]["content"])
        return Reply(reply)
    kw.setdefault("candidates", 8)
    kw.setdefault("per_source_cap", 1)
    s = RetrievalStrategies(retriever, chat, rerank=rerank_by_number, **kw)
    return s, asked


REQ = RetrievalRequest(query="q main", k=3, layers=["dss"], mode="hybrid")


def ids(out):
    return [r["evidence"]["id"] for r in out["results"]]


def test_registered_configuration_and_strategy_name():
    assert "extended" in strategies_module.STRATEGIES
    assert strategy_for("extended-vista-xrerank64-cap1") == ("extended", 64) and "extended-vista-xrerank64-cap1" in STRATEGY_CONFIGURATIONS
    assert CONFIGURATIONS["extended-vista-xrerank64-cap1"]["per_source_cap"] == 1
    assert request_for(type("C", (), {"query": "q", "layers": ["dss"], "entities": [], "exclude_sources": []})(), "extended-vista-xrerank64-cap1", 12).k == 12


def test_needs_a_reranker():
    pool, first = world()
    with pytest.raises(ValueError, match="rerank"):
        RetrievalStrategies(FakeRetriever(pool, {}), chat=None).run(REQ, "extended")


def test_kept_papers_are_the_yes_ones_and_get_extras_in_round_robin_order():
    pool, first = world()
    r = FakeRetriever(pool, {"q main": first})
    s, asked = strat(r, judge_reply(["yes", "no", "yes"], follow_ups=[]), extra_per_paper=2)
    out = s.run(REQ, "extended")
    rec = out["strategy"]
    assert rec["judgments"] == {"s1": "yes", "s2": "no", "s3": "yes"} and rec["kept_sources"] == ["s1", "s3"] and rec["kept"] == 2
    # kept first passages, then each kept paper's extras round-robin (s1-001, s3-001, s1-003, s3-003 by equal score and text order)
    first_ids = ids(out)[:2]
    assert first_ids == ["s1-002", "s3-002"]
    extras = ids(out)[2:]
    assert [e.split("-")[0] for e in extras] == ["s1", "s3", "s1", "s3"] and "s1-002" not in extras and rec["passages"] == 6
    assert len(asked) == 1 and "Paper summary" in asked[0] and "Title s1" in asked[0]  # one chat call, with titles and sections
    assert rec["calls"] == 1 + 1 + 2  # judge, first rerank, two digs


def test_nothing_useful_keeps_the_whole_first_search():
    pool, first = world()
    s, _ = strat(FakeRetriever(pool, {"q main": first}), judge_reply(["no", "no", "partly"], follow_ups=[]), extra_per_paper=0)
    out = s.run(REQ, "extended")
    assert ids(out) == ["s1-002", "s2-002", "s3-002"] and out["strategy"]["kept"] == 3


def test_unparseable_or_malformed_judge_reply_keeps_everything_and_records_it():
    pool, first = world()
    for bad in ("not json", judge_reply(["yes", "no"]), judge_reply(["yes", "maybe", "no"]), '{"useful": "yes"}'):
        s, _ = strat(FakeRetriever(pool, {"q main": first}), bad, extra_per_paper=0)
        out = s.run(REQ, "extended")
        rec = out["strategy"]
        assert rec["parse_failure"] is True and rec["kept"] == 3 and rec["follow_ups"] == [] and rec["added"] == 0 and ids(out) == ["s1-002", "s2-002", "s3-002"]


def test_dig_scores_every_passage_of_a_long_paper_in_chunks_and_takes_the_top():
    first = [ev("long", 1, "long passage 1")]
    pool = [first[0]] + [ev("long", n, f"long passage {n} score=0.1") for n in range(2, 300)]
    pool.append(ev("long", 299 + 1, "best late passage score=0.99"))  # beyond the first 128 and the second chunk
    pool.append(ev("long", 301, "second best score=0.98"))
    r = FakeRetriever(pool, {"q main": first})
    s, _ = strat(r, judge_reply(["yes"], follow_ups=[]), extra_per_paper=2)
    chunk_sizes = []
    inner = s.rerank

    def counting(query, docs, top_n=None):
        chunk_sizes.append(len(docs))
        return inner(query, docs, top_n)
    s.rerank = counting
    out = s.run(RetrievalRequest(query="q main", k=1, layers=["dss"], mode="hybrid"), "extended")
    assert ids(out) == ["long-001", "long-300", "long-301"]
    assert chunk_sizes[0] == 1 and chunk_sizes[1:] == [128, 128, 44]  # 298 + 2 = 300 further passages, in chunks of at most 128


def test_follow_ups_drop_seen_sources_and_merge_round_robin_up_to_the_new_cap():
    pool, first = world()
    extra = {f"n{i}": ev(f"n{i}", 1) for i in range(1, 8)}
    rankings = {"q main": first,
                "fa": [ev("s1", 1), extra["n1"], extra["n2"], extra["n3"]],      # s1 already seen, dropped locally
                "fb": [extra["n4"], extra["n1"], extra["n5"], extra["n6"], extra["n7"]]}
    s, _ = strat(FakeRetriever(pool, rankings), judge_reply(["yes", "yes", "yes"], follow_ups=["fa", "fb"]), extra_per_paper=0, new_papers=4, per_follow=3)
    out = s.run(REQ, "extended")
    # per follow-up (3 kept after dropping seen): fa -> n1 n2 n3, fb -> n4 n1 n5; round-robin: n1 n4 | n2 (fb's n1 repeat skipped) | n3 n5, capped at 4
    assert ids(out)[3:] == ["n1-001", "n4-001", "n2-001", "n3-001"] and out["strategy"]["added"] == 4
    assert out["strategy"]["follow_ups"] == ["fa", "fb"]
    assert ("fa", 8) in s.retriever.queries  # a follow-up asks for k + per_follow results, widened to the candidate count (8)


def test_context_trimming_stops_adding_extras_at_the_limit_then_pops_to_fit(monkeypatch):
    pool, first = world()
    r = FakeRetriever(pool, {"q main": first})
    s, _ = strat(r, judge_reply(["yes", "yes", "yes"], follow_ups=[]), extra_per_paper=2)
    # room for 5 passages only: the 3 first passages and the two best extras (one each from s1 and s2), none from s3
    real = strategies_module.build_context

    def limited(results):
        if len(results) > 5:
            raise strategies_module.AnswerError("input_limit")
        return real(results)
    monkeypatch.setattr(strategies_module, "build_context", limited)
    out = s.run(REQ, "extended")
    assert len(ids(out)) == 5 and ids(out)[:3] == ["s1-002", "s2-002", "s3-002"] and [i.split("-")[0] for i in ids(out)[3:]] == ["s1", "s2"]
    # a first search that alone does not fit is popped from the end until it does
    monkeypatch.setattr(strategies_module, "build_context", lambda results: limited(results) if len(results) <= 2 else (_ for _ in ()).throw(strategies_module.AnswerError("input_limit")))
    out2 = strat(r, judge_reply(["yes", "yes", "yes"], follow_ups=[]), extra_per_paper=2)[0].run(REQ, "extended")
    assert ids(out2) == ["s1-002", "s2-002"] and out2["strategy"]["passages"] == 2


def test_trace_has_ids_and_counts_never_passage_text():
    pool, first = world()
    s, _ = strat(FakeRetriever(pool, {"q main": first, "f1": [ev("n1", 1)]}), judge_reply(["yes", "partly", "no"], follow_ups=["f1"], missing="MISSING TEXT"), extra_per_paper=1)
    rec = s.run(REQ, "extended")["strategy"]
    blob = json.dumps(rec)
    assert "SECRET" not in blob and " passage " not in blob and "MISSING TEXT" not in blob
    assert rec["name"] == "extended" and rec["added"] == 1 and rec["extras_found"] == 1 and rec["passages"] == 3 and rec["error"] is None
