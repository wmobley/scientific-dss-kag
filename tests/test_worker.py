"""Ingestion worker: job state machine, pipeline steps with fake models, Vista job lifecycle and the token vault.
MemoryStore, fake model clients and an httpx MockTransport: no network, no real Tapis, Vista or Tejas."""
import contextlib
import json
import sys

import httpx
import pytest

from scientific_dss_kag import pipelines, tapis_submit, token_vault, worker
from scientific_dss_kag.pipelines import Context, PipelineError
from scientific_dss_kag.settings import TapisSettings
from scientific_dss_kag.store import MemoryStore
from scientific_dss_kag.tapis_submit import TapisCredential

PROJECT, DOMAIN = "team-a", "gw"
UUID = "761e6531-1234-4abc-8def-0123456789ab-007"
TOKEN = "eyJ.user-access-token.signature"

REVIEW = "\n\n".join([
    "Introduction. This review summarises how groundwater pumping changes land elevation over several decades in many basins around the world, with attention to the monitoring methods used.",
    "Subsidence rates in confined aquifers were linked to head decline and clay thickness in earlier field work [Abc11], and the estimated compaction continued for years after pumping had stopped in the same wells [Def12]. "
    "Radar interferometry later mapped the same pattern across the whole basin at a much finer resolution than levelling surveys allowed [Abc11].",
    "Satellite radar measurements were compared against borehole extensometers at twelve sites, and the two methods agreed within a few millimetres per year at every site that had a long enough record [Def12]. "
    "The comparison also showed where the radar signal decorrelates over farmland and why that matters for monitoring programmes [Def12].",
])
PAPERS = {
    "u-review": REVIEW,
    "u-a": "Aquifer compaction under sustained pumping stress\n\nWe measured compaction of clay layers in a confined aquifer over thirty years of pumping, and found that compaction tracks head decline closely in the thick clay units. "
           "The study area covers a basin where agricultural pumping dominates and records of water levels are long.\n\nCompaction of the thin clay layers lagged head decline by several years in every well we examined.",
    "u-b": "Radar interferometry for basin scale subsidence mapping doi 10.5555/def.12\n\nWe compare radar interferometry with extensometer records at twelve sites in a subsiding basin and report agreement within a few millimetres. "
           "Decorrelation over farmland limits the usable area and we describe how to mask it in practice.\n\nExtensometers remain the reference measurement for compaction at depth in all cases we tested.",
    "u-c": " ".join("x q z w v k j" for _ in range(60)) + "\n\n" + " ".join("b c d f g h" for _ in range(60)),
}
REFERENCES = [{"key": "Abc11", "title": "Aquifer compaction under sustained pumping stress", "doi": "10.1000/abc.11"},
              {"key": "Def12", "title": "Radar interferometry for basin scale subsidence mapping", "doi": "10.5555/def.12"},
              {"key": "Ghi13", "title": "A paper nobody uploaded about land subsidence in deltas", "doi": "10.7777/ghi.13"}]
CARD = {"summary": "It studies compaction. It finds a lag.", "findings": [{"label": "Compaction lagged head decline", "passages": [1]}], "method_setting": "field study", "keywords": ["subsidence"]}
QUESTION = {"question": "Does compaction continue after pumping stops?", "reference_answer": "Yes, for years. It lagged head decline.", "capability": "factual", "grounded": True}


def fake_extract(data):
    return PAPERS[data.decode()], 7


def make_store(tmp_path, uploads=("u-review", "u-a", "u-b", "u-c")):
    store = MemoryStore()
    store.create_project(PROJECT, "Team A", "alice")
    store.create_domain(PROJECT, DOMAIN, "Groundwater", "alice")
    store.put_document(PROJECT, DOMAIN, "domain.json", {"name": DOMAIN, "title": "Groundwater", "layers": [], "references": REFERENCES, "review_upload": "u-review"})
    (tmp_path / PROJECT / DOMAIN).mkdir(parents=True)
    for n, up in enumerate(uploads):
        (tmp_path / PROJECT / DOMAIN / f"{up}.pdf").write_bytes(up.encode())
        store.put_upload(PROJECT, DOMAIN, {"id": up, "sha256": f"{n:064d}", "filename": f"{up}.pdf", "bytes": 10, "uploaded_by": "alice"})
    return store


class Calls:
    def __init__(self):
        self.cards = self.questions = self.marks = 0


def make_ctx(store, tmp_path, calls=None, **changes):
    calls = calls or Calls()

    def chat_a(messages, max_tokens):
        prompt = messages[0]["content"]
        if "compact card" in prompt:
            calls.cards += 1
            return "```json\n" + json.dumps(CARD) + "\n```"
        calls.questions += 1
        return json.dumps(QUESTION)

    def chat_b(messages, max_tokens):
        calls.marks += 1
        prompt = messages[0]["content"]
        if "1987" in prompt:  # the reference states a fact (a date) that no passage holds
            return json.dumps({"answerable": False, "states": [], "partly": [1], "missing": ["the 1987 date"]})
        return json.dumps({"answerable": True, "states": [1], "partly": [2], "missing": []})

    base = dict(store=store, upload_dir=tmp_path, chat_a=chat_a, chat_b=chat_b, extract=fake_extract,
                model_ids={"drafter": "model-a", "checker": "model-b", "answerer": "model-c", "judge": "model-b"})
    ctx = Context(**{**base, **changes})
    ctx.calls = calls
    return ctx


def queue(store, kind, params=None):
    return store.create_job(PROJECT, DOMAIN, kind, params or {}, "alice")


class FakeVista:
    """Stands in for VistaRunner: yields the context with the model clients wired, and records the open and the close."""

    def __init__(self, fail_embed=False):
        self.opened = self.closed = 0
        self.fail_embed = fail_embed

    @contextlib.contextmanager
    def session(self, job, ctx):
        self.opened += 1
        try:
            def boom(texts):
                raise RuntimeError("secret passage text must not reach the job error")
            yield ctx.with_models(embed_texts=boom if self.fail_embed else (lambda texts: [[1.0, 0.0] for _ in texts]), embedding_model="embedder-1")
        finally:
            self.closed += 1


class FakeVectors:
    def __init__(self):
        self.replaced = []

    def status(self, domain):
        return []

    def replace_domain(self, domain, model, corpus_hash, rows):
        self.replaced.append((domain, model, corpus_hash, len(rows)))
        return len(rows)


def run_extract_and_match(store, tmp_path):
    ctx = make_ctx(store, tmp_path)
    job = queue(store, "process")
    pipelines.extract(ctx, job)
    pipelines.match_references(ctx, job)
    store.update_job(job["id"], state="done")  # the helper only prepares the corpus; the worker must not pick this job up
    return ctx, job


def source_of(store, upload):
    return next(u for u in store.domain_uploads(PROJECT, DOMAIN) if u["id"] == upload)["extraction"]["source_id"]


# ---------------------------------------------------------------------------------------------------------------------
# pipeline steps

def test_extraction_records_quality_per_upload(tmp_path):
    store = make_store(tmp_path)
    ctx = make_ctx(store, tmp_path)
    progress = pipelines.extract(ctx, queue(store, "process"))
    by_id = {u["id"]: u for u in store.domain_uploads(PROJECT, DOMAIN)}
    for good in ("u-review", "u-a", "u-b"):
        q = by_id[good]["extraction"]
        assert q["status"] == "ok" and q["pages"] == 7 and q["passages"] >= 2 and q["characters"] > 200 and q["garbled_ratio"] < 0.05
        assert q["source_id"].startswith("up-") and by_id[good]["pages"] == 7
    bad = by_id["u-c"]["extraction"]
    assert bad["status"] == "garbled" and bad["garbled_ratio"] > pipelines.MAX_GARBLED and "source_id" not in bad
    corpus = store.document(PROJECT, DOMAIN, "corpus.json")
    assert len(corpus["sources"]) == 3  # the garbled paper stays out of the corpus
    assert progress["ok"] == 3 and progress["garbled"] == 1
    assert "Aquifer compaction" not in json.dumps(by_id["u-a"]["extraction"])  # quality holds numbers, never text


def test_extraction_is_idempotent_and_does_not_bump_the_corpus_version_again(tmp_path):
    store = make_store(tmp_path)
    ctx = make_ctx(store, tmp_path)
    job = queue(store, "process")
    pipelines.extract(ctx, job)
    version = store.domain(PROJECT, DOMAIN)["corpus_version"]
    again = pipelines.extract(ctx, job)
    assert again["skipped"] == 3 and store.domain(PROJECT, DOMAIN)["corpus_version"] == version


def test_extraction_reports_file_problems_by_code_only(tmp_path):
    store = make_store(tmp_path, uploads=("u-review", "u-a"))
    (tmp_path / PROJECT / DOMAIN / "u-a.pdf").unlink()
    ctx = make_ctx(store, tmp_path, max_upload_bytes=5)
    pipelines.extract(ctx, queue(store, "process"))
    codes = {u["id"]: u["extraction"]["error_code"] for u in store.domain_uploads(PROJECT, DOMAIN)}
    assert codes == {"u-review": "file_too_large", "u-a": "file_missing"}


def test_extraction_time_limit_keeps_finished_work_and_fails_resumably(tmp_path):
    store = make_store(tmp_path)
    ticks = iter(range(0, 1000, 10))
    ctx = make_ctx(store, tmp_path, max_extract_seconds=15, clock=lambda: next(ticks))
    with pytest.raises(PipelineError) as err:
        pipelines.extract(ctx, queue(store, "process"))
    assert err.value.code == "time_limit"
    done = [u["id"] for u in store.domain_uploads(PROJECT, DOMAIN) if u.get("extraction")]
    assert 0 < len(done) < 4 and len(store.document(PROJECT, DOMAIN, "corpus.json")["sources"]) == len(done)


def test_upload_paths_cannot_leave_the_upload_directory(tmp_path):
    ctx = make_ctx(MemoryStore(), tmp_path)
    for bad in ("../x", "a/b", "", ".hidden", "x" * 90):
        with pytest.raises(PipelineError):
            pipelines.upload_path(ctx, PROJECT, DOMAIN, bad)
    assert pipelines.upload_path(ctx, PROJECT, DOMAIN, "u-a") == (tmp_path / PROJECT / DOMAIN / "u-a.pdf").resolve()


def test_coverage_counts_matched_papers_and_lists_the_missing(tmp_path):
    store = make_store(tmp_path)
    run_extract_and_match(store, tmp_path)
    coverage = store.document(PROJECT, DOMAIN, "domain.json")["coverage"]
    assert coverage["text"] == "2 of 3 cited papers" and (coverage["matched"], coverage["total"]) == (2, 3)
    assert [m["key"] for m in coverage["missing"]] == ["Ghi13"]
    by_id = {u["id"]: u for u in store.domain_uploads(PROJECT, DOMAIN)}
    assert by_id["u-a"]["reference_key"] == "Abc11" and by_id["u-a"]["match"]["by"] == "title"
    assert by_id["u-b"]["reference_key"] == "Def12" and by_id["u-b"]["match"]["by"] == "doi"
    assert by_id["u-c"].get("reference_key") is None and not by_id["u-c"].get("match")  # the garbled paper never counts toward coverage
    titles = {s["title"] for s in store.document(PROJECT, DOMAIN, "corpus.json")["sources"]}
    assert "Aquifer compaction under sustained pumping stress" in titles  # sources take the reference's title
    by_title = {s["title"]: s for s in store.document(PROJECT, DOMAIN, "corpus.json")["sources"]}
    assert by_title["Radar interferometry for basin scale subsidence mapping"]["doi"] == "10.5555/def.12"  # and its DOI


def test_coverage_without_a_reference_list_says_so(tmp_path):
    store = make_store(tmp_path)
    store.put_document(PROJECT, DOMAIN, "domain.json", {"name": DOMAIN, "layers": []})
    ctx = make_ctx(store, tmp_path)
    job = queue(store, "process")
    pipelines.extract(ctx, job)
    assert pipelines.match_references(ctx, job)["matched"] is None
    assert store.document(PROJECT, DOMAIN, "domain.json")["coverage"]["text"] == "no reference list yet"


def test_cards_draft_one_per_paper_and_skip_existing(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    first = pipelines.cards(ctx, job)
    assert first["drafted"] == 2 and first["cards"] == 2  # the review gets no card
    doc = store.document(PROJECT, DOMAIN, "cards.json")
    assert {c["review_status"] for c in doc["cards"]} == {"candidate"} and source_of(store, "u-review") not in {c["source_id"] for c in doc["cards"]}
    assert pipelines.cards(ctx, job)["drafted"] == 0 and ctx.calls.cards == 2


def test_draft_questions_from_citing_sentences_and_paragraphs(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    progress = pipelines.draft_questions(ctx, job)
    questions = store.domain_questions(PROJECT, DOMAIN)
    assert progress["drafted"] == len(questions) >= 3 and {q["question_set"] for q in questions} == {"sentences", "paragraphs"}
    review = source_of(store, "u-review")
    for q in questions:
        assert q["origin"] == "drafted" and q["case"]["exclude_sources"] == [review] and q["case"]["expected_sources"]
        assert review not in q["case"]["expected_sources"] and q["check"]["drafted_from"].startswith("ev-up-")
    assert pipelines.draft_questions(ctx, job)["drafted"] == 0  # idempotent: existing ids are skipped


def test_draft_questions_without_a_review_fails_clearly(tmp_path):
    store = make_store(tmp_path)
    store.put_document(PROJECT, DOMAIN, "domain.json", {"name": DOMAIN, "layers": []})
    ctx = make_ctx(store, tmp_path)
    job = queue(store, "process")
    pipelines.extract(ctx, job)
    with pytest.raises(PipelineError) as err:
        pipelines.draft_questions(ctx, job)
    assert err.value.code == "no_review"


def test_model_steps_need_their_clients(tmp_path):
    store = make_store(tmp_path)
    ctx = make_ctx(store, tmp_path, chat_a=None)
    with pytest.raises(PipelineError) as err:
        pipelines.cards(ctx, queue(store, "process"))
    assert err.value.code == "no_chat_a"


def test_embed_is_skipped_without_a_vector_database_and_writes_one_index_with_one(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    assert "skipped" in pipelines.embed(ctx, job)
    vectors = FakeVectors()
    ctx = ctx.with_models(vector_store=vectors, embed_texts=lambda texts: [[1.0, 0.0, 0.5] for _ in texts], embedding_model="embedder-1", embed_batch=4)
    progress = pipelines.embed(ctx, job)
    assert vectors.replaced[0][:2] == (DOMAIN, "embedder-1") and vectors.replaced[0][3] == progress["passages"] > 4 and progress["dimension"] == 3


def add_drafts(store):
    a, b = source_of(store, "u-a"), source_of(store, "u-b")
    store.put_question(PROJECT, DOMAIN, "q-ok", "sentences", "drafted", {"id": "q-ok", "query": "Does compaction lag head decline?", "context": ["Evidence"], "expected_sources": [a],
                                                                      "layers": ["domain"], "exclude_sources": [source_of(store, "u-review")], "rubric": "Compaction lagged head decline by years."})
    store.put_question(PROJECT, DOMAIN, "q-1987", "sentences", "drafted", {"id": "q-1987", "query": "How long was radar compared with extensometers?", "context": ["Evidence"],
                                                                        "expected_sources": [b], "layers": ["domain"], "rubric": "From 1987 to 2020 the methods agreed."})
    return a, b


def test_check_drafts_flags_drafts_that_no_passage_supports(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    add_drafts(store)
    progress = pipelines.check_drafts(ctx, job)
    ok, flagged = store.question(PROJECT, DOMAIN, "q-ok"), store.question(PROJECT, DOMAIN, "q-1987")
    assert progress == {"ok": 1, "flagged": 1}
    assert ok["check"]["flags"] == [] and ok["marks"]["states"] and ok["check"]["checker"] == "model-b"
    assert flagged["check"]["flags"] == ["no_stating_passage", "not_answerable"] and flagged["marks"]["states"] == [] and flagged["check"]["missing"] == ["the 1987 date"]
    assert all(m.startswith("ev-up-") for m in ok["marks"]["states"] + ok["marks"]["shortlist"])  # ids only, no text
    assert pipelines.check_drafts(ctx, job)["skipped"] == 2 and ctx.calls.marks == 2  # checked drafts are not checked again


def test_check_drafts_retries_unparseable_replies_and_refuses_a_checker_that_is_the_drafter(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    add_drafts(store)
    bad = ctx.with_models(chat_b=lambda messages, max_tokens: "no json here")
    assert pipelines.check_drafts(bad, job) == {"failed": 2}
    assert pipelines.check_drafts(ctx, job)["ok"] == 1  # failed ones are retried
    with pytest.raises(PipelineError) as err:
        pipelines.check_drafts(ctx.with_models(model_ids={"drafter": "same", "checker": "same"}), job)
    assert err.value.code == "same_model"


# ---------------------------------------------------------------------------------------------------------------------
# benchmark

class FakeAnswerer:
    def __init__(self):
        self.asked = []

    def answer(self, query, retrieval):
        self.asked.append(query)
        results = retrieval["results"]
        if not results:
            return {"status": "abstained", "claims": [], "gaps": ["none"], "uncertainties": []}
        return {"status": "answered", "claims": [{"text": "Compaction lagged head decline.", "evidence_ids": [results[0]["evidence"]["id"]]}], "gaps": [], "uncertainties": []}


def review_both(store, qid, first="accept", second="accept"):
    store.record_review(PROJECT, DOMAIN, qid, "rita", first)
    store.record_review(PROJECT, DOMAIN, qid, "raj", second)


def test_benchmark_runs_only_questions_both_reviewers_accepted(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    a, _ = add_drafts(store)
    case = store.question(PROJECT, DOMAIN, "q-ok")["case"]
    for qid in ("q-rejected", "q-one-reviewer", "q-edited", "q-conflict"):
        store.put_question(PROJECT, DOMAIN, qid, "sentences", "drafted", {**case, "id": qid})
    review_both(store, "q-ok")
    review_both(store, "q-rejected", "accept", "reject")
    store.record_review(PROJECT, DOMAIN, "q-one-reviewer", "rita", "accept")
    review_both(store, "q-1987", "reject", "reject")
    store.record_review(PROJECT, DOMAIN, "q-edited", "rita", "edit", {"query": "Edited: does compaction lag head decline?"})
    store.record_review(PROJECT, DOMAIN, "q-edited", "raj", "accept")
    store.record_review(PROJECT, DOMAIN, "q-conflict", "rita", "edit", {"query": "One edit?"})
    store.record_review(PROJECT, DOMAIN, "q-conflict", "raj", "edit", {"query": "Another edit?"})
    answerer = FakeAnswerer()
    judged = []
    ctx = ctx.with_models(answerer=answerer, judge=lambda q, ref, ans: judged.append(q) or {"verdict": "agrees", "reason": "ok"})
    progress = pipelines.benchmark(ctx, job)
    assert sorted(answerer.asked) == ["Does compaction lag head decline?", "Edited: does compaction lag head decline?"]
    assert progress["questions"] == 2 and progress["agreement"] == 1.0 and len(judged) == 2
    assert progress["skipped"] == {"accepted": 2, "not_reviewed_by_two": 1, "rejected": 2, "conflicting_edits": 1, "missing_source": 0}
    run = store.benchmark_runs(PROJECT, DOMAIN)[0]
    header = run["header"]
    assert header["corpus_version"] == store.domain(PROJECT, DOMAIN)["corpus_version"] and header["corpus_hash"] and "layer_hashes" in header
    assert header["models"] == ctx.model_ids and header["search"]["configurations"] == ["hybrid"] and header["review_excluded"] == [source_of(store, "u-review")]
    assert header["judge_prompt_sha256"] and header["questions"]["run"] == 2
    assert {r["case_id"] for r in run["rows"]} == {"q-ok", "q-edited"} and {r["verdict"] for r in run["rows"]} == {"agrees"}
    assert run["summary"]["agreement"]["by_question_set"] == {"sentences": 1.0}
    assert "Compaction lagged" not in json.dumps(run)  # no answer text is stored with the run


def test_benchmark_counts_abstentions_and_judge_failures_correctly(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    add_drafts(store)
    review_both(store, "q-ok")
    answerer = FakeAnswerer()
    answerer.answer = lambda query, retrieval: {"status": "abstained", "claims": [], "gaps": ["none"], "uncertainties": []}
    pipelines.benchmark(ctx.with_models(answerer=answerer, judge=lambda *a: pytest.fail("abstentions are not judged")), job)
    summary = store.benchmark_runs(PROJECT, DOMAIN)[0]["summary"]["agreement"]
    assert summary["overall"] == 0.0 and summary["judge_failed"] == 0  # no answer counts as 0
    def failing(*a):
        raise RuntimeError("judge down")
    pipelines.benchmark(ctx.with_models(answerer=FakeAnswerer(), judge=failing), job)
    summary = store.benchmark_runs(PROJECT, DOMAIN)[1]["summary"]["agreement"]
    assert summary["judge_failed"] == 1 and summary["overall"] is None  # a failed judgement is counted apart, not scored as 0


def test_benchmark_needs_accepted_questions_and_a_judge_unlike_the_drafter(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    ctx = ctx.with_models(answerer=FakeAnswerer(), judge=lambda *a: {"verdict": "agrees"})
    with pytest.raises(PipelineError) as err:
        pipelines.benchmark(ctx, job)
    assert err.value.code == "no_accepted_questions"
    with pytest.raises(PipelineError) as err:
        pipelines.benchmark(ctx.with_models(model_ids={"drafter": "m", "answerer": "m2", "judge": "m"}), job)
    assert err.value.code == "same_model"


# ---------------------------------------------------------------------------------------------------------------------
# the worker loop

def test_a_process_job_runs_every_step_and_records_progress(tmp_path):
    store = make_store(tmp_path)
    vista, vectors = FakeVista(), FakeVectors()
    ctx = make_ctx(store, tmp_path, vector_store=vectors)
    job = queue(store, "process")
    done = worker.run_once(store, ctx, vista)
    assert done["state"] == "done" and done["progress"]["done_steps"] == list(worker.JOB_KINDS["process"]) and done["error"] is None
    assert set(done["progress"]["steps"]) == set(worker.JOB_KINDS["process"])
    assert done["progress"]["steps"]["match_references"]["matched"] == 2
    assert vista.opened == 1 and vista.closed == 1  # one Vista job for all the model steps
    assert vectors.replaced and store.domain_questions(PROJECT, DOMAIN)
    assert worker.run_once(store, ctx, vista) is None  # nothing left to claim
    assert job["id"] == done["id"]


def test_check_and_benchmark_jobs_run_without_a_vista_job(tmp_path):
    store = make_store(tmp_path)
    ctx, _ = run_extract_and_match(store, tmp_path)
    add_drafts(store)
    queue(store, "check")
    assert worker.run_once(store, ctx, None)["state"] == "done"
    assert store.question(PROJECT, DOMAIN, "q-ok")["check"]["flags"] == []
    review_both(store, "q-ok")
    queue(store, "benchmark")
    done = worker.run_once(store, ctx.with_models(answerer=FakeAnswerer(), judge=lambda *a: {"verdict": "partially_agrees"}), None)
    assert done["state"] == "done" and done["progress"]["steps"]["benchmark"]["agreement"] == 0.5


def test_a_job_that_needs_vista_fails_clearly_when_submission_is_not_set_up(tmp_path):
    store = make_store(tmp_path)
    queue(store, "process")
    done = worker.run_once(store, make_ctx(store, tmp_path), None)
    assert done["state"] == "failed" and done["step"] == "cards" and "vista_unavailable" in done["error"]
    assert done["progress"]["done_steps"] == ["extract", "match_references"]  # finished steps are kept


def test_resume_skips_steps_recorded_done(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    ran = []
    for name in pipelines.STEPS:
        monkeypatch.setitem(pipelines.STEPS, name, lambda ctx, job, name=name: ran.append(name) or {"ran": name})
    job = queue(store, "process")
    claimed = store.claim_job()
    store.update_job(claimed["id"], state="queued", progress={"done_steps": ["extract", "match_references", "cards"], "steps": {"extract": {"uploads": 4}}})
    done = worker.run_once(store, make_ctx(store, tmp_path), FakeVista())
    assert ran == ["embed", "draft_questions"] and done["state"] == "done"
    assert done["progress"]["steps"]["extract"] == {"uploads": 4}  # earlier results are kept
    assert done["progress"]["done_steps"] == list(worker.JOB_KINDS["process"]) and job["id"] == done["id"]


def test_a_cancelled_job_stops_between_steps_and_stays_cancelled(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    ran = []

    def first(ctx, job):
        ran.append("extract")
        store.update_job(job["id"], state="cancelled")  # the admin cancels while the step runs
        return {}
    monkeypatch.setitem(pipelines.STEPS, "extract", first)
    monkeypatch.setitem(pipelines.STEPS, "match_references", lambda ctx, job: ran.append("match_references") or {})
    queue(store, "process")
    done = worker.run_once(store, make_ctx(store, tmp_path), FakeVista())
    assert ran == ["extract"] and done["state"] == "cancelled"
    assert done["progress"].get("done_steps", []) == []


def test_cancellation_inside_a_step_stops_between_items(tmp_path):
    store = make_store(tmp_path)
    seen = []

    def extract(data):
        seen.append(data)
        job = store.domain_jobs(PROJECT, DOMAIN)[0]
        store.update_job(job["id"], state="cancelled")
        return PAPERS[data.decode()], 3
    queue(store, "process")
    done = worker.run_once(store, make_ctx(store, tmp_path, extract=extract), FakeVista())
    assert done["state"] == "cancelled" and len(seen) == 1


def test_failure_messages_carry_no_content_and_a_failed_vista_step_still_cancels_the_job(tmp_path):
    store = make_store(tmp_path)
    vista = FakeVista(fail_embed=True)
    queue(store, "process")
    done = worker.run_once(store, make_ctx(store, tmp_path, vector_store=FakeVectors()), vista)
    assert done["state"] == "failed" and done["error"] == "embed: RuntimeError" and "secret" not in json.dumps(done)
    assert vista.opened == 1 and vista.closed == 1
    assert done["progress"]["done_steps"] == ["extract", "match_references", "cards"]


def test_unknown_job_kinds_fail_instead_of_looping(tmp_path):
    store = make_store(tmp_path)
    store.create_job(PROJECT, DOMAIN, "mystery", {}, "alice")
    assert worker.run_once(store, make_ctx(store, tmp_path), None) is None  # not claimed: the worker only claims its own kinds


def test_run_forever_backs_off_after_errors_and_stops(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    delays, stops = [], iter([False, False, False, True])

    def broken(*a, **k):
        raise ConnectionError("database down")
    monkeypatch.setattr(worker, "run_once", broken)
    worker.run_forever(store, make_ctx(store, tmp_path), poll=1, max_backoff=3, sleep=delays.append, stop=lambda: next(stops))
    assert delays == [2, 3, 3]


# ---------------------------------------------------------------------------------------------------------------------
# Vista jobs

def job_record(store):
    queue(store, "process")
    return store.claim_job()


def runner(store, calls, transport=None, statuses=("PENDING", "RUNNING"), **changes):
    credential = TapisCredential(username="alice", access_token=TOKEN)
    states = iter(statuses)

    def submit(credential_, settings, model, queue_, minutes, *, audit, transport=None):
        calls.append(("submit", model, queue_, minutes))
        audit("tapis.submit", {"outcome": "ok", "job": UUID})
        return {"job": UUID, "status": "PENDING"}

    def status(credential_, settings, uuid, *, audit, transport=None):
        calls.append(("status", uuid))
        return {"job": uuid, "status": next(states, "RUNNING")}

    def cancel(credential_, settings, uuid, *, audit, transport=None):
        calls.append(("cancel", uuid))
        audit("tapis.cancel", {"outcome": "ok", "job": uuid})
        return {"job": uuid}
    args = dict(credential_for=lambda username: credential, discover=lambda cred, uuid: ("https://vista.tacc.utexas.edu:60731/v1", "job-token"),
                clients=lambda base, token, ctx: ctx.with_models(embedding_model="vista-embedder"), sleep=lambda s: None,
                submit=submit, status=status, cancel=cancel)
    return worker.VistaRunner(store, TapisSettings(base_url="https://public.tapis.io", token="unused"), **{**args, **changes})


def test_vista_runner_waits_then_cancels_the_job_after_normal_use(tmp_path):
    store, calls = make_store(tmp_path), []
    job = job_record(store)
    with runner(store, calls).session(job, make_ctx(store, tmp_path)) as vista_ctx:
        assert vista_ctx.embedding_model == "vista-embedder" and store.job(PROJECT, job["id"])["state"] == "running"
    assert [c[0] for c in calls] == ["submit", "status", "status", "cancel"] and calls[0][1:] == ("Qwen/Qwen3-32B", "gh-dev", 120)
    assert [r["action"] for r in store.audit_rows if r["action"].startswith("tapis.")] == ["tapis.submit", "tapis.cancel"]
    assert all(r["detail"]["pipeline_job"] == job["id"] for r in store.audit_rows if r["action"].startswith("tapis."))


def test_vista_runner_cancels_the_job_when_the_body_raises(tmp_path):
    store, calls = make_store(tmp_path), []
    job = job_record(store)
    with pytest.raises(RuntimeError):
        with runner(store, calls).session(job, make_ctx(store, tmp_path)):
            raise RuntimeError("step failed")
    assert calls[-1] == ("cancel", UUID)


def test_vista_runner_cancels_when_the_job_never_becomes_ready_or_ends(tmp_path):
    store, calls = make_store(tmp_path), []
    job = job_record(store)
    with pytest.raises(worker.VistaError) as err:
        with runner(store, calls, statuses=("PENDING", "FAILED")).session(job, make_ctx(store, tmp_path)):
            pytest.fail("the job ended before it was ready")
    assert err.value.code == "job_ended" and calls[-1] == ("cancel", UUID)
    ticks = iter(range(0, 10000, 100))
    calls.clear()
    with pytest.raises(worker.VistaError) as err:
        with runner(store, calls, statuses=["PENDING"] * 50, wait_seconds=250, clock=lambda: next(ticks)).session(job, make_ctx(store, tmp_path)):
            pass
    assert err.value.code == "start_timeout" and calls[-1] == ("cancel", UUID)


def test_vista_runner_cancels_when_the_user_cancels_the_pipeline_job_while_waiting(tmp_path):
    store, calls = make_store(tmp_path), []
    job = job_record(store)
    store.update_job(job["id"], state="cancelled")
    with pytest.raises(pipelines.Cancelled):
        with runner(store, calls).session(job, make_ctx(store, tmp_path)):
            pass
    assert calls[-1] == ("cancel", UUID)


def test_a_failed_cancel_does_not_hide_the_original_error(tmp_path):
    store, calls = make_store(tmp_path), []
    job = job_record(store)

    def bad_cancel(*a, **k):
        raise tapis_submit.SubmitError("unauthorized", "expired")
    with pytest.raises(RuntimeError, match="step failed"):
        with runner(store, calls, cancel=bad_cancel).session(job, make_ctx(store, tmp_path)):
            raise RuntimeError("step failed")


def test_an_expired_sign_in_fails_the_step_resumably_with_a_clear_message(tmp_path):
    store, calls = make_store(tmp_path), []

    def expired(*a, **k):
        raise tapis_submit.SubmitError("unauthorized", "expired")
    queue(store, "process")
    done = worker.run_once(store, make_ctx(store, tmp_path), runner(store, calls, status=expired))
    assert done["state"] == "failed" and done["error"] == worker.SIGN_IN_AGAIN
    assert done["progress"]["done_steps"] == ["extract", "match_references"] and calls[-1] == ("cancel", UUID)


def test_real_submit_cancel_path_over_a_mock_transport(tmp_path, monkeypatch):
    """The worker's Vista session with the real tapis_submit module: disabled by default, then enabled, cancel in finally."""
    store = make_store(tmp_path)
    requests = []

    def handler(request):
        requests.append((request.method, request.url.path, request.headers.get("X-Tapis-Token")))
        if request.url.path == "/v3/jobs/submit":
            return httpx.Response(200, json={"result": {"uuid": UUID, "status": "PENDING"}})
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"result": {"status": "RUNNING"}})
        return httpx.Response(200, json={"result": {}})
    credential = TapisCredential(username="alice", access_token=TOKEN)
    real = worker.VistaRunner(store, TapisSettings(base_url="https://public.tapis.io", token="unused"), credential_for=lambda u: credential,
                              discover=lambda c, u: ("https://vista.tacc.utexas.edu:60731/v1", "job-token"), clients=lambda b, t, ctx: ctx,
                              sleep=lambda s: None, transport=httpx.MockTransport(handler))
    job = job_record(store)
    monkeypatch.delenv("DSS_ALLOW_JOB_SUBMISSION", raising=False)
    with pytest.raises(tapis_submit.SubmitError, match="disabled"):
        with real.session(job, make_ctx(store, tmp_path)):
            pytest.fail("must not run")
    assert requests == []  # nothing reached Tapis while disabled
    monkeypatch.setenv("DSS_ALLOW_JOB_SUBMISSION", "1")
    with pytest.raises(RuntimeError):
        with real.session(job, make_ctx(store, tmp_path)):
            raise RuntimeError("boom")
    assert [(m, p.rsplit("/", 1)[-1]) for m, p, _ in requests] == [("POST", "submit"), ("GET", "status"), ("POST", "cancel")]
    assert {t for _, _, t in requests} == {TOKEN}
    assert TOKEN not in json.dumps(store.audit_rows, default=str)


# ---------------------------------------------------------------------------------------------------------------------
# token vault

class ReverseEncryptor:
    """A stand-in Encryptor so the vault's behaviour is tested without the cryptography package."""

    def encrypt(self, plaintext):
        return b"enc:" + plaintext[::-1]

    def decrypt(self, ciphertext):
        return ciphertext[4:][::-1]


def test_vault_is_unavailable_without_cryptography(monkeypatch):
    monkeypatch.setitem(sys.modules, "cryptography", None)
    monkeypatch.setitem(sys.modules, "cryptography.fernet", None)
    monkeypatch.setenv("DSS_TOKEN_KEY", "a-key")
    assert token_vault.vault_available() is False
    store = MemoryStore()
    with pytest.raises(token_vault.VaultError, match="cryptography package is not installed"):
        token_vault.store_refresh_token(store, "alice", "refresh-token-value")
    with pytest.raises(token_vault.VaultError):
        token_vault.FernetEncryptor("a-key")
    assert store.user_token("alice") is None  # nothing is stored in the clear as a fallback


def test_vault_needs_a_key_from_the_environment(monkeypatch):
    monkeypatch.delenv("DSS_TOKEN_KEY", raising=False)
    monkeypatch.setattr(token_vault, "vault_available", lambda: True)
    with pytest.raises(token_vault.VaultError, match="DSS_TOKEN_KEY is not set"):
        token_vault.encryptor_from_env()


def test_vault_stores_ciphertext_only_and_round_trips():
    store = MemoryStore()
    encryptor = ReverseEncryptor()
    token_vault.store_refresh_token(store, "alice", "refresh-token-value", encryptor)
    assert store.user_token("alice") != b"refresh-token-value" and b"refresh-token-value" not in store.user_token("alice")
    assert token_vault.load_refresh_token(store, "alice", encryptor) == "refresh-token-value"
    assert token_vault.load_refresh_token(store, "nobody", encryptor) is None
    assert "refresh-token-value" not in json.dumps(store.audit_rows)
    for bad in ("", "has space", "x" * 9000, None):
        with pytest.raises(token_vault.VaultError):
            token_vault.store_refresh_token(store, "alice", bad, encryptor)
    token_vault.delete_refresh_token(store, "alice")
    assert store.user_token("alice") is None


def test_vault_round_trips_with_the_real_cipher_and_keeps_no_plaintext():
    pytest.importorskip("cryptography")
    from cryptography.fernet import Fernet
    from scientific_dss_kag.store import MemoryStore
    store = MemoryStore()
    key = Fernet.generate_key().decode()
    token_vault.store_refresh_token(store, "alice", "refresh-abc123", token_vault.encryptor_from_env({"DSS_TOKEN_KEY": key}))
    assert b"refresh-abc123" not in store.user_token("alice")
    assert token_vault.load_refresh_token(store, "alice", token_vault.encryptor_from_env({"DSS_TOKEN_KEY": key})) == "refresh-abc123"
    other = token_vault.encryptor_from_env({"DSS_TOKEN_KEY": Fernet.generate_key().decode()})
    with pytest.raises(token_vault.VaultError):
        token_vault.load_refresh_token(store, "alice", other)
    with pytest.raises(token_vault.VaultError):
        token_vault.encryptor_from_env({})


# ---------------------------------------------------------------------------------------------------------------------
# an operator-attached FlexServ job and the domain vector file (2026-12-10, wildfire-recovery ingest)

EMBEDDER = "Qwen/Qwen3-Embedding-0.6B"
JOB_TOKEN = "flexserv-job-token-abc"


class FakeEmbedClient:
    """InferenceClient's embedding surface: settings.embedding_model and embed(texts) -> (vectors, usage)."""

    def __init__(self):
        self.settings = type("S", (), {"embedding_model": EMBEDDER})()
        self.batches = 0

    def embed(self, texts):
        self.batches += 1
        return [[float(len(t) % 7), 1.0] for t in texts], {"prompt_tokens": len(texts)}


def test_embed_writes_the_vector_file_live_search_reads(tmp_path):
    store = make_store(tmp_path)
    ctx, job = run_extract_and_match(store, tmp_path)
    client = FakeEmbedClient()
    ctx = ctx.with_models(embed_client=client, vector_cache_root=tmp_path / "vectors")
    first = pipelines.embed(ctx, job)
    path = tmp_path / "vectors" / DOMAIN / "vista-Qwen-Qwen3-Embedding-0.6B.json"
    data = json.loads(path.read_text())
    assert first["vector_file"]["embedded"] == first["passages"] == len(data["rows"]) > 0
    assert data["embedding_model"] == EMBEDDER and set(data["rows"][0]) == {"id", "source_hash", "vector"}
    assert "compaction" not in path.read_text()  # ids, hashes and numbers only
    again = pipelines.embed(ctx, job)
    assert again["vector_file"] == {**first["vector_file"], "embedded": 0, "already": first["passages"]}


def _attach_file(tmp_path, mode=0o600, **drop):
    values = {"DSS_INFER_BASE_URL": "https://vista.tacc.utexas.edu:60706", "DSS_INFER_MODEL": "Qwen/Qwen3-32B",
              "DSS_INFER_API_KEY": JOB_TOKEN, "DSS_INFER_EMBEDDING_MODEL": EMBEDDER}
    path = tmp_path / "vista.env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items() if k not in drop))
    path.chmod(mode)
    return path


def test_attach_file_must_be_private_and_complete(tmp_path):
    assert worker.read_attach_env(_attach_file(tmp_path)).embedding_model == EMBEDDER
    with pytest.raises(worker.VistaError, match="0600"):
        worker.read_attach_env(_attach_file(tmp_path, mode=0o644))
    with pytest.raises(worker.VistaError, match="DSS_INFER_EMBEDDING_MODEL"):
        worker.read_attach_env(_attach_file(tmp_path, DSS_INFER_EMBEDDING_MODEL=1))


def test_an_attached_job_ingests_a_list_built_domain_without_submitting(tmp_path):
    store = make_store(tmp_path)
    store.put_document(PROJECT, DOMAIN, "domain.json", {"name": DOMAIN, "title": "Wildfire", "layers": [], "references": REFERENCES})  # no review
    client = FakeEmbedClient()
    seen = {}

    def clients(settings, ctx):
        seen["settings"] = settings
        return ctx.with_models(embed_client=client, embed_texts=lambda texts: client.embed(texts)[0], embedding_model=EMBEDDER)

    vista = worker.AttachedVista(store, _attach_file(tmp_path), clients=clients)
    ctx = make_ctx(store, tmp_path, vector_cache_root=tmp_path / "vectors")
    queue(store, "process")
    done = worker.run_once(store, ctx, vista, skip_steps=frozenset({"draft_questions"}))
    assert done["state"] == "done", done["error"]
    assert done["progress"]["steps"]["draft_questions"] == {"skipped": "operator"}
    assert done["progress"]["steps"]["embed"]["vector_file"]["embedded"] > 0
    assert seen["settings"].api_key == JOB_TOKEN
    attached = [r for r in store.audit_rows if r["action"] == "vista.attached"]
    assert len(attached) == 1 and JOB_TOKEN not in json.dumps(store.audit_rows)


def test_skip_steps_rejects_unknown_step_names():
    with pytest.raises(SystemExit):
        worker.main(["--skip-steps", "draft_question"])


def test_a_named_job_is_the_only_one_claimed(tmp_path):
    store = make_store(tmp_path)
    older = queue(store, "check")
    mine = queue(store, "benchmark")
    assert store.claim_job(kinds=list(worker.JOB_KINDS), job_id=mine["id"])["id"] == mine["id"]
    assert store.job(PROJECT, older["id"])["state"] == "queued"  # the older job is left alone
    assert store.claim_job(job_id="job-000000000000") is None


def test_attach_needs_a_named_job():
    with pytest.raises(SystemExit):
        worker.main(["--attach-env", "work/vista.env"])


def test_corpus_limit_can_be_raised_for_one_run(monkeypatch):
    assert pipelines._corpus_limit() == pipelines.MAX_CORPUS_BYTES
    monkeypatch.setenv("DSS_MAX_CORPUS_BYTES", "67108864")
    assert pipelines._corpus_limit() == 67108864
    monkeypatch.setenv("DSS_MAX_CORPUS_BYTES", "lots")
    assert pipelines._corpus_limit() == pipelines.MAX_CORPUS_BYTES


def test_attached_clients_build_a_real_inference_client(tmp_path):
    settings = worker.read_attach_env(_attach_file(tmp_path))
    ctx = worker._attached_clients(settings, Context(store=MemoryStore()))
    assert ctx.embed_client.settings.embedding_model == EMBEDDER and ctx.embedding_model == EMBEDDER
    ctx.close()


def test_submitted_vista_clients_build_a_real_inference_client(monkeypatch):
    monkeypatch.setenv("DSS_INFER_EMBEDDING_MODEL", EMBEDDER)
    ctx = worker._inference_clients("https://vista.tacc.utexas.edu:60303/v1", JOB_TOKEN, Context(store=MemoryStore()))
    assert ctx.embed_client is not None
    ctx.close()
