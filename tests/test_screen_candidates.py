"""Screening: reply parsing, the one retry, unscreened never counting as include, pacing, the spot-check draw."""
import importlib.util
import random
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("screen_candidates", ROOT / "scripts" / "screen_candidates.py")
screen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(screen)


def item(pid, title="t"):
    return {"openalex_id": pid, "title": title, "abstract": "a", "found_by": [{"query": "q", "rank": 1}]}


class FakeClock:
    def __init__(self):
        self.now, self.sleeps = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


def reply(text):
    return SimpleNamespace(content=text, usage={"total_tokens": 10})


def test_parse_reads_a_fenced_array_and_drops_unknown_ids_and_decisions():
    text = '```json\n[{"id": "W1", "decision": "Include", "reason": "debris model"},' \
           ' {"id": "W9", "decision": "include"}, {"id": "W2", "decision": "maybe"}]\n```'
    assert screen.parse(text, {"W1", "W2"}) == {"W1": ("include", "debris model")}
    assert screen.parse("no json here", {"W1"}) == {}


def test_one_malformed_entry_costs_one_paper_not_the_batch():
    text = '[\n {"id": "W1", "decision": "exclude", "reason": "ecology"},\n' \
           ' {"id": "W2", "decision": "include", "reason": "insurance model."]\n]'
    got = screen.parse(text, {"W1", "W2"})
    assert got["W1"] == ("exclude", "ecology")
    assert got.get("W2", ("include",))[0] == "include"


def test_a_paper_missing_from_the_reply_is_asked_once_more_then_left_unscreened():
    calls = []

    def chat(messages, max_tokens):
        calls.append(messages[1]["content"])
        if len(calls) == 1:
            return reply('[{"id": "W1", "decision": "exclude", "reason": "ecology"}]')
        return reply("sorry")

    clock = FakeClock()
    decided, n, tokens = screen.screen([item("W1"), item("W2")], chat, lambda i: "theme",
                                       screen.Pace(20, clock, clock.sleep))
    assert decided == {"W1": ("exclude", "ecology")}
    assert n == 2 and "id: W2" in calls[1] and "id: W1" not in calls[1]
    assert tokens == 20


def test_calls_are_spaced_to_the_per_minute_limit():
    clock = FakeClock()
    pace = screen.Pace(20, clock, clock.sleep)
    for _ in range(3):
        pace.wait()
    assert clock.sleeps == [3.0, 3.0]


def test_spot_check_draws_from_each_decision_and_ignores_unscreened():
    items = [{"openalex_id": f"W{i}", "title": "t", "year": 2020, "doi": None,
              "screen": {"decision": d, "reason": "r"}}
             for i, d in enumerate(["include"] * 30 + ["exclude"] * 5 + ["unscreened"] * 4)]
    rows = screen.spot_check(items, random.Random(1))
    decisions = [r["model_decision"] for r in rows]
    assert decisions.count("include") == 20 and decisions.count("exclude") == 5
    assert all(r["your_decision"] == "" for r in rows)


def test_the_prompt_never_carries_more_than_the_trimmed_abstract():
    long = item("W1")
    long["abstract"] = "x" * 5000
    assert len(screen.prompt([long], lambda i: "theme")) < screen.ABSTRACT_CHARS + 200


def test_a_query_theme_replaces_the_query_text_when_given():
    spec = {"queries": [{"id": "a", "query": "debris volume after wildfire", "theme": "How much fire debris there is"},
                        {"id": "b", "query": "wildfire debris removal"}]}
    assert screen.themes(spec) == {"a": "How much fire debris there is", "b": "wildfire debris removal"}
