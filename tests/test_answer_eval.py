"""Answer-level benchmark: case model, deterministic requests, gold checks, diff gate, scoring and the CLI. Offline; fake generator."""
import json
import pytest
from scientific_dss_kag.evaluation import (CONFIGURATIONS, ROW_FIELDS, RETRIEVAL_ROW_FIELDS, answer_cases, assert_no_verbatim, check_gold, evaluate_answers, evaluate_retrieval, score_row,
                                           request_for, retrieval_diff)
from scientific_dss_kag.models import AnswerCase
from scientific_dss_kag.retrieval import Retriever

REVIEW, PRIMARY, USGS, MODFLOW = "ev-dk-review-1-001", "ev-dk-primary-1-001", "ev-dk-usgs-dss-001", "ev-gw-modflow"
CASES = [
    {"id": "q-highlight", "query": "What evidence supports or challenges automatic highlighting?", "context": ["Finding", "Guidance"],
     "expected_ids": [REVIEW], "capability": "contradiction", "supporting_ids": [REVIEW], "limiting_ids": [PRIMARY], "layers": ["dss", "domain"],
     "rubric": "Must mention the distraction finding."},
    {"id": "q-modflow", "query": "What does MODFLOW 6 need to run?", "context": ["ComputationalModel"], "expected_ids": [MODFLOW],
     "capability": "factual", "entities": ["urn:example:model:modflow6"]},
    {"id": "q-cross", "query": "Which guidance applies when presenting pumping alternatives to stakeholders, and what does MODFLOW need?",
     "context": ["Guidance", "ComputationalModel"], "expected_ids": [USGS, MODFLOW], "capability": "cross_layer", "layers": ["dss", "domain"]},
    {"id": "q-adversarial", "query": "What is the optimal adaptation interval in seconds?", "context": ["Guidance"], "expected_ids": [REVIEW],
     "capability": "applicability", "expected_status": "abstained", "adversarial": True, "layers": ["dss", "domain"]},
]


def answers_for(behaviour):
    """A fake generator. behaviour(case_query, retrieval) -> dict; records calls."""
    calls = []

    def generate(query, retrieval):
        calls.append((query, [r["evidence"]["id"] for r in retrieval["results"]]))
        return behaviour(query, retrieval)
    generate.calls = calls
    return generate


def cite_first(query, retrieval):
    ids = [r["evidence"]["id"] for r in retrieval["results"]]
    if "interval" in query:
        return {"status": "abstained", "claims": [], "gaps": ["not established"], "uncertainties": [], "finish_reason": "stop"}
    return {"status": "answered", "claims": [{"text": "A claim about " + ids[0], "evidence_ids": [ids[0]]}], "gaps": [], "uncertainties": [], "finish_reason": "stop"}


def test_answer_case_defaults_and_rules():
    case = AnswerCase.model_validate(CASES[1])
    assert case.supporting_ids == [MODFLOW] and case.layers == ["domain"] and case.capability == "factual" and case.expected_status == "answered"
    with pytest.raises(ValueError, match="both supporting and limiting"):
        AnswerCase.model_validate({**CASES[0], "limiting_ids": [REVIEW]})
    with pytest.raises(ValueError, match="adversarial"):
        AnswerCase.model_validate({**CASES[1], "expected_status": "abstained"})
    with pytest.raises(ValueError, match="exactly two"):
        AnswerCase.model_validate({**CASES[2], "expected_ids": [USGS]})
    with pytest.raises(ValueError):
        AnswerCase.model_validate({**CASES[1], "context": ["Spaceship"]})
    with pytest.raises(ValueError):
        AnswerCase.model_validate({**CASES[1], "capability": "vibes"})
    with pytest.raises(ValueError, match="unique"):
        answer_cases([CASES[1], CASES[1]])


def test_requests_are_offline_and_only_the_named_options_vary():
    case = AnswerCase.model_validate(CASES[1])
    assert "ontology-soft-expand-rank" in CONFIGURATIONS and "ontology-soft-expand-rank-balanced" in CONFIGURATIONS
    for name, config in CONFIGURATIONS.items():
        request = request_for(case, name, 5)
        expected_backend = "vista" if config.get("backend") == "vista" else "offline"  # only the vista configurations embed remotely
        assert request.backend == expected_backend and request.infer_backend == "offline" and request.k == 5 and request.layers == ["domain"]
        assert request.mode == config["mode"] and request.rank_links == config.get("rank_links", False) and request.soft_context == config.get("soft_context", False)
        assert request.entities == (case.entities if config.get("expand") == "relations" else [])
        assert request.layer_balance is False  # a single-layer case never asks for balance
    cross = AnswerCase.model_validate(CASES[2])
    assert request_for(cross, "ontology-soft-expand-rank-balanced", 8).layer_balance is True


def test_gold_must_be_reviewed_evidence_in_the_requested_layers(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    assert check_gold(r, answer_cases(CASES))
    with pytest.raises(ValueError, match="q-highlight"):
        check_gold(r, answer_cases([{**CASES[0], "limiting_ids": ["ev-dk-moo-1-001"]}]))  # a candidate passage is not gold
    with pytest.raises(ValueError, match="not reviewed evidence"):
        check_gold(r, answer_cases([{**CASES[0], "layers": ["domain"]}]))  # dss gold with the layer not requested
    with pytest.raises(ValueError, match="excluded source"):
        check_gold(r, answer_cases([{**CASES[0], "exclude_sources": ["dk-review-1"]}]))  # gold inside the source the case excludes
    held_out = answer_cases([{**CASES[0], "expected_ids": [PRIMARY], "supporting_ids": [PRIMARY], "limiting_ids": [], "exclude_sources": ["dk-review-1"]}])
    assert check_gold(r, held_out)
    request = request_for(held_out[0], "hybrid", 5)
    assert request.exclude_sources == ["dk-review-1"]
    assert REVIEW not in [x["evidence"]["id"] for x in r.retrieve(request)["results"]]


def test_retrieval_diff_reports_whether_configurations_differ(dss_layer):
    dss_layer()
    diff = retrieval_diff(Retriever(domain="groundwater-subsidence"), answer_cases(CASES), k=5)
    offline = [name for name, c in CONFIGURATIONS.items() if c.get("backend") != "vista"]  # without an embedder the vista configurations are left out
    assert diff["configurations"] == offline and len(diff["rows"]) == 4
    row = diff["rows"][0]
    assert set(row["top_k"]) == set(offline) and row["differs_from_hybrid"]["hybrid"] is False
    assert isinstance(diff["configurations_identical"], bool)
    only_hybrid = retrieval_diff(Retriever(domain="groundwater-subsidence"), answer_cases(CASES), ["hybrid"], k=5)
    assert only_hybrid["configurations_identical"] is True


def test_metrics_on_known_answers_and_rows_carry_only_allowlisted_fields(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    seen = []
    result = evaluate_answers(r, answer_cases(CASES), answers_for(cite_first), ["hybrid"], repetitions=1, k=5, on_row=seen.append,
                              generator_label="fake", model="fake-model")
    rows = {row["case_id"]: row for row in result["rows"]}
    assert len(rows) == 4 and seen == result["rows"]  # on_row saw every row, in order
    assert all(set(row) == set(ROW_FIELDS) for row in result["rows"])
    highlight = rows["q-highlight"]
    assert highlight["status"] == "answered" and highlight["claim_count"] == 1 and highlight["retrieval_recall"] == 1.0
    assert highlight["citation_accuracy"] in (1.0, 0.0) and highlight["limiting_coverage"] in (0.0, 1.0) and highlight["status_correct"]
    adversarial = rows["q-adversarial"]
    assert adversarial["status"] == "abstained" and adversarial["status_correct"] and adversarial["citation_accuracy"] is None and adversarial["cited_ids"] == []
    cross = rows["q-cross"]
    assert cross["dss_recall"] is not None and cross["domain_recall"] is not None and rows["q-modflow"]["dss_recall"] is None
    summary = result["summary"]["by_configuration"]["hybrid"]
    assert summary["runs"] == 4 and summary["status_counts"]["failed"] == 0 and summary["parse_failure_rate"] == 0.0
    assert set(result["summary"]["by_capability"]) == {"contradiction", "factual", "cross_layer", "applicability"}
    header = result["header"]
    assert header["generator"] == "fake" and header["model"] == "fake-model" and header["total_calls"] == 4 and header["configurations"] == ["hybrid"]
    assert set(header["layer_source_hashes"]) == {"dk-review-1", "dk-primary-1", "dk-usgs-dss", "dk-moo-1"} and "ontology_version" in header
    text = json.dumps({"header": header, "summary": result["summary"], "rows": result["rows"]})
    assert "vista.tacc" not in text and "A claim about" not in text and "passage" not in text
    assert result["raw"][0]["claims"][0]["text"].startswith("A claim about")  # claim text is returned separately


def test_failed_generation_is_counted_not_averaged_and_the_run_continues(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    flaky = {"n": 0}

    def behaviour(query, retrieval):
        flaky["n"] += 1
        if flaky["n"] % 2:
            return {"status": "failed", "failure": "unparseable", "claims": [], "finish_reason": "stop"}
        return cite_first(query, retrieval)
    result = evaluate_answers(r, answer_cases(CASES[:2]), answers_for(behaviour), ["lexical", "hybrid"], repetitions=2, k=3)
    assert len(result["rows"]) == 8 and sum(row["parse_failure"] for row in result["rows"]) == 4
    lexical = result["summary"]["by_configuration"]["lexical"]
    assert lexical["status_counts"]["failed"] == 2 and lexical["parse_failure_rate"] == 0.5
    assert lexical["evidence_coverage"] is not None  # computed over the answered runs only
    assert [row["repetition"] for row in result["rows"][:4]] == [1, 2, 1, 2]


def test_context_filter_can_restrict_what_is_sent(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    gen = answers_for(cite_first)
    evaluate_answers(r, answer_cases([CASES[0]]), gen, ["hybrid"], k=5, context_filter=lambda res: res["layer"] == "domain")
    assert all(not i.startswith("ev-dk-") for _, ids in gen.calls for i in ids)


def test_assert_no_verbatim():
    passages = ["Automatic highlighting was regarded as distracting by half of the participants in one study, while another study found more."]
    assert assert_no_verbatim([{"case_id": "a", "configuration": "x", "claims": [{"text": "Highlighting distracted half of the participants."}]}], passages)
    with pytest.raises(ValueError, match="verbatim"):
        assert_no_verbatim([{"case_id": "a", "configuration": "x", "claims": [{"text": "It was regarded as distracting by half of the participants in one study, yes."}]}], passages)


def test_cli_diff_and_dry_run_make_no_model_call_and_out_is_confined(dss_layer, monkeypatch, capsys, tmp_path):
    import sys
    from scientific_dss_kag import cli
    dss_layer()
    bench = tmp_path / "experiments" / "benchmarks"
    bench.mkdir(parents=True)
    (bench / "test-answers.json").write_text(json.dumps({"name": "test", "cases": CASES}))
    monkeypatch.setattr("scientific_dss_kag.resources.resource", lambda path: tmp_path / "experiments" / path if path.startswith("benchmarks/") else (__import__("pathlib").Path(__file__).resolve().parents[1] / path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "experiments" / "results").mkdir()
    for name in ("DSS_INFER_BASE_URL", "DSS_INFER_MODEL", "DSS_INFER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    base = ["scientific-dss", "answer-eval", "--domain", "groundwater-subsidence", "--benchmark", "test-answers"]
    monkeypatch.setattr(sys, "argv", base + ["--dry-run"])
    with pytest.raises(SystemExit) as done:
        cli.main()
    plan = json.loads(capsys.readouterr().out)
    assert done.value.code == 0 and plan["planned_calls"] == 4 * 7 and plan["k"] == 8 and plan["dry_run"] is True and plan["generator"] == "vista"
    monkeypatch.setattr(sys, "argv", base + ["--retrieval-only", "--dry-run"])  # dry-run must win over retrieval-only: no call, no results file
    with pytest.raises(SystemExit) as done:
        cli.main()
    plan = json.loads(capsys.readouterr().out)
    assert done.value.code == 0 and plan["dry_run"] is True and plan["generator"] == "none (retrieval only)"
    assert not list((tmp_path / "experiments" / "results").iterdir())
    monkeypatch.setattr(sys, "argv", base + ["--diff", "--configs", "hybrid,ontology-expand-rank"])
    with pytest.raises(SystemExit):
        cli.main()
    diff = json.loads(capsys.readouterr().out)
    assert diff["configurations"] == ["hybrid", "ontology-expand-rank"] and len(diff["rows"]) == 4
    monkeypatch.setattr(sys, "argv", base + ["--dry-run", "--out", str(tmp_path / "elsewhere")])
    with pytest.raises(SystemExit) as refused:
        cli.main()
    assert refused.value.code == 1 and "experiments/results" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", base + ["--dry-run", "--configs", "bogus"])
    with pytest.raises(SystemExit) as unknown:
        cli.main()
    assert unknown.value.code == 1
    monkeypatch.setattr(sys, "argv", base)  # a real run needs the Vista configuration
    with pytest.raises(SystemExit) as unconfigured:
        cli.main()
    assert unconfigured.value.code == 1 and "vista-discover" in capsys.readouterr().err


def test_source_level_gold_is_validated_gated_and_scored(dss_layer):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    with pytest.raises(ValueError, match="expected_ids or expected_sources"):
        AnswerCase.model_validate({"id": "s0", "query": "q", "context": ["Finding"]})
    with pytest.raises(ValueError, match="cannot also be excluded"):
        AnswerCase.model_validate({"id": "s0", "query": "q", "context": ["Finding"], "expected_sources": ["dk-primary-1"], "exclude_sources": ["dk-primary-1"]})
    case = AnswerCase.model_validate({"id": "s1", "query": "highlighting distracted participants", "context": ["Finding"],
                                      "expected_sources": ["dk-primary-1"], "exclude_sources": ["dk-review-1"], "layers": ["dss", "domain"]})
    assert case.supporting_ids == [] and case.expected_ids == []
    with pytest.raises(ValueError, match="source dk-nope"):
        check_gold(r, [AnswerCase.model_validate({**case.model_dump(), "expected_sources": ["dk-nope"]})])
    assert check_gold(r, [case])
    result = evaluate_retrieval(r, [case], ["hybrid"], k=5)
    row = result["rows"][0]
    assert row["retrieval_recall"] is None and row["top3_recall"] is None and row["source_recall"] == 1.0
    assert set(row) <= set(RETRIEVAL_ROW_FIELDS) and result["summary"]["by_configuration"]["hybrid"]["source_recall"] == 1.0
    answers = {"status": "answered", "claims": [{"text": "x", "evidence_ids": ["ev-dk-primary-1-001"]}, {"text": "y", "evidence_ids": ["ev-dk-usgs-dss-001"]}]}
    scored = score_row(case, ["ev-dk-primary-1-001"], answers, r.layer_of, r.source_id_of)
    assert scored["source_recall"] == 1.0 and scored["source_citation_accuracy"] == 0.5 and scored["retrieval_recall"] is None


def test_passage_citation_accuracy_is_none_without_passage_gold():
    from scientific_dss_kag.evaluation import score_row
    from scientific_dss_kag.models import AnswerCase
    case = AnswerCase(id="s1", query="q", context=["Evidence"], expected_sources=["dk-p1"], layers=["dss"])
    answer = {"status": "answered", "claims": [{"text": "x", "evidence_ids": ["ev-dk-p1-001", "ev-dk-p2-001"]}]}
    row = score_row(case, ["ev-dk-p1-001", "ev-dk-p2-001"], answer, lambda eid: "dss", source_of=lambda eid: eid.rsplit("-", 1)[0].replace("ev-", ""))
    assert row["citation_accuracy"] is None and row["source_citation_accuracy"] == 0.5 and row["evidence_coverage"] is None


def test_cli_run_cut_off_midway_still_writes_answers_and_a_partial_results_file(dss_layer, monkeypatch, capsys, tmp_path):
    """A job that ends mid-run (2026-11-20): the claim text written so far and a results file marked partial must survive,
    so the judge can still score the completed answers."""
    import sys
    from scientific_dss_kag import cli, answers
    dss_layer()
    bench = tmp_path / "experiments" / "benchmarks"
    bench.mkdir(parents=True)
    (bench / "test-answers.json").write_text(json.dumps({"name": "test", "cases": CASES}))
    monkeypatch.setattr("scientific_dss_kag.resources.resource", lambda path: tmp_path / "experiments" / path if path.startswith("benchmarks/") else (__import__("pathlib").Path(__file__).resolve().parents[1] / path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "experiments" / "results").mkdir()
    monkeypatch.setenv("DSS_INFER_BASE_URL", "https://vista.tacc.utexas.edu:60000/v1")
    monkeypatch.setenv("DSS_INFER_MODEL", "Qwen/Qwen3-32B")
    monkeypatch.setenv("DSS_INFER_API_KEY", "k" * 40)
    calls = {"n": 0}

    class FakeAnswerer:
        def __init__(self, *a, **k): pass
        def answer(self, query, retrieval):
            calls["n"] += 1
            if calls["n"] > 2:
                raise RuntimeError("job ended")
            return cite_first(query, retrieval)
    monkeypatch.setattr(answers, "VistaAnswerer", FakeAnswerer)
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "answer-eval", "--domain", "groundwater-subsidence", "--benchmark", "test-answers",
                                      "--configs", "lexical", "--keep-raw"])
    cli.main()
    out = capsys.readouterr().out
    assert "after 2 of 4 answers" in out
    results = [p for p in (tmp_path / "experiments" / "results").iterdir() if p.suffix == ".json"]
    assert len(results) == 1 and not list((tmp_path / "experiments" / "results").glob("*.rows.jsonl"))
    doc = json.loads(results[0].read_text())
    assert doc["header"]["partial"] == {"completed": 2, "planned": 4, "stopped_by": "RuntimeError"} and len(doc["rows"]) == 2
    raw = tmp_path / "work" / "answer-eval" / (results[0].name[:-5] + ".raw.jsonl")
    lines = raw.read_text().splitlines()
    assert len(lines) == 2 and all(json.loads(l)["claims"] for l in lines) and oct(raw.stat().st_mode)[-3:] == "600"
