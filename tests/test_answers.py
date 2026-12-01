"""Shared answer parsing and the Vista answerer. Offline: the chat transport is a fake."""
import json
import pytest
from scientific_dss_kag.answers import (ANSWER_MAX_TOKENS, ANSWER_TIMEOUT, MAX_CLAIMS, MAX_CLAIM_CHARS, AnswerError, GeneratedAnswer,
                                        VistaAnswerer, build_context, build_messages, check_citations, parse_answer_text)
from scientific_dss_kag.inference import ChatReply
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.retrieval import Retriever

GOOD = {"status": "answered", "claims": [{"text": "Background selection affects interpretation.", "evidence_ids": ["ev-maxent"]}],
        "gaps": [], "uncertainties": ["Synthetic teaching notes."]}


def retrieval():
    return Retriever().retrieve(RetrievalRequest(query="MaxEnt background assumptions", mode="ontology", context=["ScientificMethod"]))


@pytest.mark.parametrize("text", [
    json.dumps(GOOD),
    "<think>let me reason\nabout this</think>\n" + json.dumps(GOOD),
    "```json\n" + json.dumps(GOOD) + "\n```",
    "Here is my answer:\n" + json.dumps(GOOD) + "\nHope that helps.",
    "<think>a</think>```" + json.dumps(GOOD) + "```",
])
def test_parse_tolerates_reasoning_blocks_fences_and_prose(text):
    answer = parse_answer_text(text)
    assert answer.status == "answered" and answer.claims[0].evidence_ids == ["ev-maxent"]


@pytest.mark.parametrize("text,code", [
    ("<think>still thinking", "truncated_thinking"),
    ("<think>a</think><think>b", "truncated_thinking"),
    ("no json here", "unparseable"),
    ("{not json}", "unparseable"),
    (json.dumps({**GOOD, "extra": 1}), "unparseable"),                      # extra keys are forbidden
    (json.dumps({**GOOD, "claims": [GOOD["claims"][0]] * (MAX_CLAIMS + 1)}), "unparseable"),
    (json.dumps({**GOOD, "claims": [{"text": "x" * (MAX_CLAIM_CHARS + 1), "evidence_ids": ["ev-maxent"]}]}), "unparseable"),
    (None, "unparseable"),
])
def test_parse_fails_closed_with_a_stable_code(text, code):
    with pytest.raises(AnswerError) as caught:
        parse_answer_text(text)
    assert caught.value.code == code and "<think>" not in str(caught.value)


def test_control_characters_are_stripped_from_claims_and_notes():
    answer = GeneratedAnswer.model_validate({**GOOD, "claims": [{"text": "a\x00b\x1fc", "evidence_ids": ["e"]}], "gaps": ["g\x07"]})
    assert answer.claims[0].text == "abc" and answer.gaps == ["g"]


def test_check_citations_fails_closed():
    allowed = {"ev-maxent": {}}
    assert check_citations(GeneratedAnswer.model_validate(GOOD), allowed) == {"ev-maxent"}
    with pytest.raises(AnswerError, match="not retrieved") as c1:
        check_citations(GeneratedAnswer.model_validate({**GOOD, "claims": [{"text": "x", "evidence_ids": ["ev-other"]}]}), allowed)
    assert c1.value.code == "unretrieved_citation"
    with pytest.raises(AnswerError) as c2:
        check_citations(GeneratedAnswer.model_validate({**GOOD, "status": "abstained"}), allowed)
    assert c2.value.code == "inconsistent_status"
    with pytest.raises(AnswerError) as c3:
        check_citations(GeneratedAnswer.model_validate({**GOOD, "claims": []}), allowed)
    assert c3.value.code == "inconsistent_status"


def test_build_context_and_messages_carry_the_allowed_ids_and_the_shape_hint():
    r = retrieval()
    context, allowed = build_context(r["results"])
    assert [c["id"] for c in context] == list(allowed) and set(context[0]) == {"id", "passage", "origin"}
    plain = build_messages("q", context, allowed)
    hinted = build_messages("q", context, allowed, strict_hint=True)
    assert plain[0]["content"] == hinted[0]["content"].split("Reply with exactly one JSON object")[0]
    assert json.dumps(sorted(allowed)) in hinted[0]["content"] and json.loads(hinted[1]["content"])["question"] == "q"
    r["results"][0]["evidence"]["passage"] = "x" * 24001
    with pytest.raises(AnswerError) as caught:
        build_context(r["results"])
    assert caught.value.code == "input_limit"


class FakeChat:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def __call__(self, messages, max_tokens, timeout):
        self.calls.append({"messages": messages, "max_tokens": max_tokens, "timeout": timeout})
        if self.error:
            raise self.error
        return self.reply


class Boom(Exception):
    pass


def test_vista_answerer_success_path_reports_model_and_citations():
    chat = FakeChat(ChatReply("<think>hm</think>```json\n" + json.dumps(GOOD) + "\n```", "stop", "Qwen/Qwen3-32B", {"total_tokens": 42}))
    out = VistaAnswerer(chat, "Qwen/Qwen3-32B", Boom).answer("What affects MaxEnt?", retrieval())
    assert out["status"] == "answered" and out["provider"] == "vista" and out["model"] == "Qwen/Qwen3-32B"
    assert [c["evidence"]["id"] for c in out["citations"]] == ["ev-maxent"] and out["usage"] == {"total_tokens": 42}
    assert out["scientifically_validated"] is False and "layer_hashes" in out
    call = chat.calls[0]
    assert call["max_tokens"] == ANSWER_MAX_TOKENS == 1800 and call["timeout"] == ANSWER_TIMEOUT == 180
    assert "Reply with exactly one JSON object" in call["messages"][0]["content"]


@pytest.mark.parametrize("chat,code", [
    (FakeChat(error=Boom("secret token abc")), "endpoint_error"),
    (FakeChat(ChatReply(json.dumps(GOOD)[:40], "length", "m")), "truncated"),
    (FakeChat(ChatReply("<think>still going", "stop", "m")), "truncated_thinking"),
    (FakeChat(ChatReply("garbage", "stop", "m")), "unparseable"),
    (FakeChat(ChatReply(json.dumps({**GOOD, "claims": [{"text": "x", "evidence_ids": ["ev-nope"]}]}), "stop", "m")), "unretrieved_citation"),
    (FakeChat(ChatReply(json.dumps({**GOOD, "status": "abstained"}), "stop", "m")), "inconsistent_status"),
])
def test_vista_answerer_never_raises_and_reports_the_failure_code(chat, code):
    out = VistaAnswerer(chat, "m", Boom).answer("q", retrieval())
    assert out["status"] == "failed" and out["failure"] == code and out["claims"] == [] and out["citations"] == []
    assert "secret" not in json.dumps(out)


def test_vista_answerer_abstains_locally_without_a_call_when_nothing_was_retrieved():
    chat = FakeChat(ChatReply("{}", "stop"))
    empty = Retriever().retrieve(RetrievalRequest(query="zzzzzz", mode="lexical"))
    out = VistaAnswerer(chat, "m", Boom).answer("zzzzzz", empty)
    assert out["status"] == "abstained" and out["provider"] == "local_abstention" and chat.calls == []


def test_a_reply_that_is_too_large_for_the_context_cap_fails_as_input_limit():
    r = retrieval()
    r["results"][0]["evidence"]["passage"] = "x" * 24001
    out = VistaAnswerer(FakeChat(ChatReply("{}", "stop")), "m", Boom).answer("q", r)
    assert out["status"] == "failed" and out["failure"] == "input_limit"


def test_prompt_variants_change_only_the_system_instructions():
    from scientific_dss_kag.answers import INSTRUCTIONS, INSTRUCTION_VARIANTS, VistaAnswerer, build_messages, instructions_for
    import pytest
    context = [{"id": "e1", "passage": "p", "origin": "o"}]
    plain = build_messages("q", context, ["e1"], strict_hint=True)
    exhaustive = build_messages("q", context, ["e1"], strict_hint=True, variant="exhaustive")
    assert plain[0]["content"].startswith(INSTRUCTIONS) and exhaustive[0]["content"].startswith(INSTRUCTIONS)
    assert INSTRUCTION_VARIANTS["exhaustive"].strip() in exhaustive[0]["content"] and INSTRUCTION_VARIANTS["exhaustive"].strip() not in plain[0]["content"]
    assert plain[1] == exhaustive[1]  # the user message (question and evidence) is identical
    eight = build_messages("q", context, ["e1"], strict_hint=True, variant="exhaustive8")
    assert "at most 8 brief claims" in eight[0]["content"] and "at most 5 brief claims" not in eight[0]["content"]
    assert "at most 5 brief claims" in exhaustive[0]["content"]  # the first variant left the base limit alone (recorded as such)
    assert instructions_for() == INSTRUCTIONS
    with pytest.raises(ValueError, match="prompt variant"):
        build_messages("q", context, ["e1"], variant="verbose")
    with pytest.raises(ValueError, match="prompt variant"):
        VistaAnswerer(lambda *a, **k: None, "m", variant="verbose")


def test_parse_accepts_a_reply_that_omits_the_empty_note_lists():
    from scientific_dss_kag.answers import parse_answer_text, check_citations
    out = parse_answer_text('{"status": "answered", "claims": [{"text": "A supported claim.", "evidence_ids": ["e1"]}]}')
    assert out.gaps == [] and out.uncertainties == [] and check_citations(out, ["e1"]) == {"e1"}



# ---- the service's written answer ("synthesis", 2026-11-30) ----
from scientific_dss_kag.answers import SYNTHESIS_INSTRUCTIONS, parse_synthesis, synthesis_claims


def test_synthesis_derives_claims_from_in_text_citations():
    text = ("Line charts suit continuous data over time, e.g. price trends [ev-a][ev-b]. Emphasize the key series [ev-c].\n\n"
            "Sources differ on point markers [ev-d, ev-e].")
    assert synthesis_claims(text) == [("Line charts suit continuous data over time, e.g. price trends", ["ev-a", "ev-b"]),
                                      ("Emphasize the key series", ["ev-c"]), ("Sources differ on point markers", ["ev-d", "ev-e"])]
    fields, cited = parse_synthesis(json.dumps({"status": "answered", "answer": text}), {"ev-a", "ev-b", "ev-c", "ev-d", "ev-e"})
    assert cited == {"ev-a", "ev-b", "ev-c", "ev-d", "ev-e"} and fields["text"] == text and len(fields["claims"]) == 3
    assert fields["gaps"] == [] and fields["uncertainties"] == []


@pytest.mark.parametrize("answer, allowed, code", [
    ("Cited [ev-a]. But this whole sentence states something without any citation.", {"ev-a"}, "uncited_text"),
    ("No citations anywhere in this answer at all.", {"ev-a"}, "uncited_text"),
    ("Claim [ev-x].", {"ev-a"}, "unretrieved_citation"),
    ("", {"ev-a"}, "inconsistent_status"),
])
def test_synthesis_fails_closed(answer, allowed, code):
    with pytest.raises(AnswerError) as info:
        parse_synthesis(json.dumps({"status": "answered", "answer": answer}), allowed)
    assert info.value.code == code


def test_synthesis_abstention_and_prompt():
    fields, cited = parse_synthesis('<think>x</think>{"status": "abstained", "answer": "", "gaps": ["nothing on axes"]}', {"ev-a"})
    assert fields["status"] == "abstained" and fields["claims"] == [] and cited == set() and fields["gaps"] == ["nothing on axes"]
    assert "Lead with the answer" in SYNTHESIS_INSTRUCTIONS and "square brackets" in SYNTHESIS_INSTRUCTIONS
    messages = build_messages("q", [{"id": "ev-a", "passage": "p", "origin": "o"}], {"ev-a"}, strict_hint=True, variant="synthesis")
    assert "Cite in the text" in messages[0]["content"] and '["ev-a"]' in messages[0]["content"]


def test_synthesis_accepts_line_breaks_inside_the_json_string():
    reply = '{"status": "answered", "answer": "First point [ev-a].\n\nSecond point [ev-b].", "gaps": []}'.replace("\\n", "\n")
    fields, cited = parse_synthesis(reply, {"ev-a", "ev-b"})
    assert cited == {"ev-a", "ev-b"} and fields["text"].count("\n") == 2 and len(fields["claims"]) == 2


def test_length_limits_have_their_own_code():
    from scientific_dss_kag.answers import MAX_COMPOSED_CHARS, MAX_SYNTHESIS_CHARS
    long_text = ("A supported point [ev-a]. " * 300)[: MAX_SYNTHESIS_CHARS + 500]
    reply = json.dumps({"status": "answered", "answer": long_text.rsplit(".", 1)[0] + " [ev-a]."})
    with pytest.raises(AnswerError) as info:
        parse_synthesis(reply, {"ev-a"})
    assert info.value.code == "too_long"   # a single answer keeps its limit, and says why
    fields, _ = parse_synthesis(reply, {"ev-a"}, max_chars=MAX_COMPOSED_CHARS)   # a decomposed answer may be longer
    assert len(fields["text"]) > MAX_SYNTHESIS_CHARS
