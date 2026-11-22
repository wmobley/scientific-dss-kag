import importlib.util, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("judge_answers", ROOT / "scripts" / "judge_answers.py")
judge_answers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(judge_answers)


def test_verbatim_claims_are_withheld_and_summary_counts(tmp_path):
    passage = "highlighting distracted half of the participants from their primary reading task in the second study"
    grams = judge_answers._grams(passage, judge_answers.VERBATIM_N)
    results = tmp_path / "experiments" / "results"; results.mkdir(parents=True)
    rp = results / "r.json"
    rp.write_text(json.dumps({"header": {"benchmark": "b", "model": "m"}, "rows": [
        {"case_id": "c1", "configuration": "x", "repetition": 1, "status": "answered"},
        {"case_id": "c2", "configuration": "x", "repetition": 1, "status": "abstained"},
        {"case_id": "c3", "configuration": "x", "repetition": 1, "status": "answered"}]}))
    raw = tmp_path / "r.raw.jsonl"
    raw.write_text("\n".join(json.dumps(r) for r in [
        {"case_id": "c1", "configuration": "x", "repetition": 1, "claims": [{"text": "Highlighting helped nobody overall."}, {"text": passage}]},
        {"case_id": "c2", "configuration": "x", "repetition": 1, "claims": []},
        {"case_id": "c3", "configuration": "x", "repetition": 1, "claims": [{"text": "Locus of control predicts speed."}]}]))
    cases = {"c1": {"query": "q1", "rubric": "No overall gain.", "capability": "contradiction"}, "c2": {"query": "q2", "rubric": "r2"}, "c3": {"query": "q3", "rubric": "r3", "capability": "factual"}}
    seen = []
    def fake_judge(question, reference, answer):
        seen.append(answer)
        return {"verdict": "agrees" if question == "q1" else "disagrees", "reason": "ok", "judge_model": "fake"}
    out = judge_answers.judge_results(rp, raw, cases, grams, fake_judge, pause=0, on_row=lambda s: None)
    assert seen == ["Highlighting helped nobody overall.", "Locus of control predicts speed."]  # the verbatim claim never reached the judge
    assert out["header"]["verbatim_claims_dropped"] == 1
    verdicts = {r["case_id"]: r["verdict"] for r in out["rows"]}
    assert verdicts == {"c1": "agrees", "c2": "abstained", "c3": "disagrees"}
    assert out["summary"]["x"]["judged"] == 2 and out["summary"]["x"]["agreement_rate"] == 0.5
    assert out["summary"]["x"]["by_capability"]["contradiction"] == {"agrees": 1}
    assert "passage" not in json.dumps(out).lower().replace("passage text", "")  # ids, verdicts and reasons only
