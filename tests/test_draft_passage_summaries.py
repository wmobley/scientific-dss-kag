"""Offline checks of the passage-summary script's reply parsing and batching (no endpoint)."""
import importlib.util
from collections import namedtuple
from pathlib import Path

spec = importlib.util.spec_from_file_location("draft_passage_summaries", Path(__file__).resolve().parents[1] / "scripts" / "draft_passage_summaries.py")
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
E = namedtuple("E", "id source_id")


def test_parse_summaries_requires_exactly_n_strings_and_cleans_them():
    assert mod.parse_summaries({"summaries": ["  a  finding\n here ", ""]}, 2) == ["a finding here", ""]
    assert mod.parse_summaries({"summaries": ["only one"]}, 2) is None
    assert mod.parse_summaries({"summaries": ["x", 3]}, 2) is None
    assert mod.parse_summaries(None, 1) is None
    assert len(mod.parse_summaries({"summaries": ["w " * 400]}, 1)[0]) <= mod.SUMMARY_CHARS


def test_batches_never_mix_sources_and_respect_the_size():
    passages = [E(f"a{i}", "src-a") for i in range(5)] + [E(f"b{i}", "src-b") for i in range(3)]
    out = mod.batches(passages, 2)
    assert [[e.id for e in b] for b in out] == [["a0", "a1"], ["a2", "a3"], ["a4"], ["b0", "b1"], ["b2"]]
    assert all(len({e.source_id for e in b}) == 1 for b in out)
