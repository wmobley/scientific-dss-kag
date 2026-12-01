"""decomposition.py: plan parsing and caps, passage pooling, the compose citation rule, failures and the call budget."""
import json

import pytest

from scientific_dss_kag.decomposition import MAX_PARTS, Decomposer, DecompositionError, parse_plan, pool_results
from scientific_dss_kag.inference import ChatReply


def result(eid, source):
    return {"evidence": {"id": eid, "passage": f"passage {eid}", "origin": "test", "source_id": source}, "source": {"title": source}, "layer": "dss", "score": 1.0}


def fake_search(query):
    # two papers per query, one shared across queries to exercise de-duplication
    slug = "".join(w[0] for w in query.split()[:3]).lower()
    return {"results": [result(f"ev-{slug}-1", f"p-{slug}"), result("ev-shared", "p-shared"), result(f"ev-{slug}-2", f"p-{slug}")], "corpus_hash": "h"}


class FakeChat:
    def __init__(self, plan=None, compose_text=None, fail_on=None):
        self.calls, self.plan, self.compose_text, self.fail_on = [], plan, compose_text, fail_on

    def __call__(self, messages, max_tokens=1500, timeout=None):
        system = messages[0]["content"]
        kind = "plan" if "You plan how to answer" in system else "compose" if "answers to its parts" in system else "part"
        self.calls.append(kind)
        if kind == self.fail_on:
            raise RuntimeError("endpoint down")
        if kind == "plan":
            return ChatReply(self.plan or json.dumps({"parts": [
                {"label": "Interactions", "question": "What can clicks reveal about users?", "facets": ["What do clicks capture?", "What are the limits of clicks?"]},
                {"label": "Biometric data", "question": "What can eye tracking reveal about users?", "facets": ["What does gaze capture?"]}]}), "stop", "fake")
        if kind == "part":
            ids = [e["id"] for e in json.loads(messages[1]["content"])["evidence"]]
            return ChatReply(json.dumps({"status": "answered", "answer": f"Part finding [{ids[0]}].", "gaps": []}), "stop", "fake")
        allowed = json.loads(system.rsplit("Every evidence ID must be one of: ", 1)[1])
        text = self.compose_text or " ".join(f"Combined point [{eid}]." for eid in allowed)
        return ChatReply(json.dumps({"status": "answered", "answer": text, "gaps": []}), "stop", "fake")


def test_parse_plan_caps_and_cleans():
    raw = json.dumps({"parts": [{"label": f"L{i}", "question": f"What about kind number {i}?", "facets": ["What does it capture?"] * 5} for i in range(9)]
                     + [{"label": "bad", "question": "short"}]})
    parts = parse_plan("<think>x</think>" + raw)
    assert len(parts) == MAX_PARTS and all(len(p["facets"]) == 3 for p in parts)
    with pytest.raises(DecompositionError):
        parse_plan('{"parts": []}')
    with pytest.raises(DecompositionError):
        parse_plan("not json")


def test_pool_puts_one_passage_per_paper_first_without_repeats():
    pooled = pool_results([fake_search("What can clicks reveal"), fake_search("What do clicks capture")], limit=10)
    ids = [r["evidence"]["id"] for r in pooled]
    assert len(ids) == len(set(ids)) and ids.count("ev-shared") == 1
    sources = [r["evidence"]["source_id"] for r in pooled]
    first_repeat = next(i for i, s in enumerate(sources) if s in sources[:i])
    assert len(set(sources[:first_repeat])) == first_repeat   # every paper once before any paper twice


def test_decomposed_answer_end_to_end_within_the_call_budget():
    chat = FakeChat()
    out = Decomposer(fake_search, chat, "fake").answer("What kinds of information about a user can a system collect?")
    assert out["status"] == "answered" and [p["label"] for p in out["parts"]] == ["Interactions", "Biometric data"]
    assert chat.calls == ["plan", "part", "part", "compose"] and out["model_calls"] == 4 <= 1 + MAX_PARTS + 1
    cited_by_parts = {eid for p in out["parts"] for eid in p["cited"]}
    assert {c["evidence"]["id"] for c in out["citations"]} == cited_by_parts   # compose may only use what the parts cited
    assert all(p["passages"] and p["status"] == "answered" for p in out["parts"])


def test_compose_cannot_cite_beyond_the_parts():
    chat = FakeChat(compose_text="An invented point [ev-not-given].")
    out = Decomposer(fake_search, chat, "fake").answer("What kinds of information about a user can a system collect?")
    assert out["status"] == "failed" and out["failure"] == "compose_unretrieved_citation" and len(out["parts"]) == 2


@pytest.mark.parametrize("fail_on, code", [("plan", "plan_endpoint_error"), ("compose", "compose_endpoint_error")])
def test_failures_come_back_with_a_code(fail_on, code):
    out = Decomposer(fake_search, FakeChat(fail_on=fail_on), "fake", transport_error=RuntimeError).answer("What kinds of information can be collected?")
    assert out["status"] == "failed" and out["failure"] == code


def test_unusable_plan_is_a_coded_failure():
    out = Decomposer(fake_search, FakeChat(plan="I cannot plan this."), "fake").answer("What kinds of information can be collected?")
    assert out["status"] == "failed" and out["failure"] == "plan_unparseable" and out["model_calls"] == 1


def test_parts_answered_side_by_side_keep_the_plan_order():
    import threading
    chat, seen = FakeChat(), set()
    lock = threading.Lock()

    def search(query):
        with lock:
            seen.add(threading.current_thread().name)
        return fake_search(query)

    out = Decomposer(search, chat, "fake", workers=3).answer("What kinds of information about a user can a system collect?")
    assert out["status"] == "answered" and [p["label"] for p in out["parts"]] == ["Interactions", "Biometric data"]
    assert sorted(chat.calls) == sorted(["plan", "part", "part", "compose"]) and out["model_calls"] == 4


# ---- planner versions (2026-11-30) ----
from scientific_dss_kag.decomposition import AXIS_INSTRUCTIONS, PLAN_VARIANTS, evidence_digest, plan_axis  # noqa: E402


def test_planner_versions_and_their_prompts_are_general():
    assert set(PLAN_VARIANTS) == {"v0", "axis", "axis_lean", "axis_evidence", "notes"}
    # the worked example comes from outside both gold reviews, not from a test question
    assert "soil moisture" in AXIS_INSTRUCTIONS and "visualization" not in AXIS_INSTRUCTIONS.lower() and "decision support" not in AXIS_INSTRUCTIONS.lower()
    with pytest.raises(ValueError):
        Decomposer(fake_search, FakeChat(), "fake", plan_variant="tuned")


def test_axis_is_read_from_the_plan_and_returned():
    plan = json.dumps({"axis": "kinds of sensors", "parts": [{"label": "Probes", "question": "How do soil probes measure moisture?", "facets": []}]})
    assert plan_axis(plan) == "kinds of sensors" and plan_axis('{"parts": []}') is None
    out = Decomposer(fake_search, FakeChat(plan=plan), "fake", plan_variant="axis").answer("Which sensors measure soil moisture?")
    assert out["axis"] == "kinds of sensors" and out["plan_variant"] == "axis"


def test_evidence_planner_searches_once_and_sends_one_line_per_paper():
    searched, sent = [], {}

    def wide(query):
        searched.append(query)
        return {"results": [result("ev-a1", "p-a"), result("ev-a2", "p-a"), result("ev-b1", "p-b")]}

    class Spy(FakeChat):
        def __call__(self, messages, max_tokens=1500, timeout=None):
            if "You plan how to answer" in messages[0]["content"]:
                sent.update(json.loads(messages[1]["content"]))
            return super().__call__(messages, max_tokens, timeout)

    Decomposer(fake_search, Spy(), "fake", plan_variant="axis_evidence", evidence_search=wide).answer("Which sensors measure soil moisture?")
    assert searched == ["Which sensors measure soil moisture?"]
    assert [p["title"] for p in sent["papers"]] == ["p-a", "p-b"] and sent["papers"][0]["line"] == "passage ev-a1"
    assert len(evidence_digest({"results": [result(f"ev-{i}", f"p-{i}") for i in range(40)]})) == 16


# ---- notes planner (2026-12-01 explorer spec) ----
from scientific_dss_kag.decomposition import NOTES_ADDENDUM  # noqa: E402


def test_notes_planner_sends_the_digest_and_keeps_only_known_finding_ids():
    notes = [{"paper": "Probe study", "findings": [{"id": "p-a#f1", "finding": "Probes drift."}, {"id": "p-a#f2", "finding": "Probes are cheap."}]}]
    plan = json.dumps({"axis": "kinds of sensors", "parts": [
        {"label": "Probes", "question": "How do soil probes measure moisture?", "facets": [], "findings": ["p-a#f1", "invented#f9", "p-a#f1"]},
        {"label": "Satellites", "question": "How do satellites estimate soil moisture?", "facets": [], "findings": []}]})
    sent = {}

    class Spy(FakeChat):
        def __call__(self, messages, max_tokens=1500, timeout=None):
            sent["system"], sent["user"] = messages[0]["content"], json.loads(messages[1]["content"])
            return super().__call__(messages, max_tokens, timeout)

    axis, parts = Decomposer(fake_search, Spy(plan=plan), "fake", plan_variant="notes").plan("Which sensors measure soil moisture?", notes=notes)
    assert NOTES_ADDENDUM in sent["system"] and sent["user"]["notes"] == notes
    assert axis == "kinds of sensors" and parts[0]["findings"] == ["p-a#f1"] and parts[1]["findings"] == []


def test_notes_planner_without_notes_falls_back_to_the_axis_planner():
    sent = {}

    class Spy(FakeChat):
        def __call__(self, messages, max_tokens=1500, timeout=None):
            sent["system"], sent["user"] = messages[0]["content"], json.loads(messages[1]["content"])
            return super().__call__(messages, max_tokens, timeout)

    _, parts = Decomposer(fake_search, Spy(), "fake", plan_variant="notes").plan("Which sensors measure soil moisture?", notes=[])
    assert sent["system"] == AXIS_INSTRUCTIONS and "notes" not in sent["user"] and all("findings" not in p for p in parts)
