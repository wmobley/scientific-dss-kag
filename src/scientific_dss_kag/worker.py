"""Ingestion worker: claims jobs from the store and runs the domain lifecycle steps (pipelines.py).

Job kinds and their steps, in order:
- `process`: extract, match_references, cards, embed, draft_questions
- `check`: check_drafts
- `benchmark`: benchmark

Each step's result is recorded in the job's progress (`done_steps` and `steps.<name>`); a re-queued job skips the steps already
done, so a failure or an expired sign-in costs only the unfinished step. A job whose state was set to `cancelled` stops between
steps (and between items inside a step) and the worker never overwrites that state. Failed jobs carry a short error made of the
step name and a stable code or exception class: never passage text, model replies or tokens.

Steps that need a model on Vista (cards, embed, draft_questions; benchmark when its params say `answers_on: vista`) run inside a
`VistaRunner.session`: it submits a FlexServ job as the requesting user (tapis_submit.py, off unless DSS_ALLOW_JOB_SUBMISSION=1),
waits for it, finds its port and per-job token (tapis_jobs.py), and cancels the job in `finally`, whatever happened.

Environment: DSS_DB_* (store), DSS_UPLOAD_DIR (uploaded PDFs), DSS_WORKER_POLL_SECONDS (idle sleep, default 5), DSS_VISTA_MODEL,
DSS_VISTA_QUEUE, DSS_VISTA_MAX_MINUTES, DSS_VISTA_WAIT_MINUTES, DSS_ANSWER_MODEL, DSS_JUDGE_MODEL, DSS_ALLOW_JOB_SUBMISSION,
DSS_TOKEN_KEY (token_vault.py), plus the usual OPENAI_*/DSS_GATEWAY_* and DSS_TAPIS_BASE_URL.
"""
import argparse
import contextlib
import dataclasses
import json
import logging
import os
import signal
import time
from pathlib import Path

from . import pipelines, tapis_submit
from .pipelines import Cancelled, Context, PipelineError

log = logging.getLogger("dss.worker")

JOB_KINDS = {"process": ("extract", "match_references", "cards", "embed", "draft_questions"),
             "check": ("check_drafts",),
             "benchmark": ("benchmark",)}
VISTA_STEPS = frozenset({"cards", "embed", "draft_questions"})
ENDED_STATES = frozenset({"FINISHED", "FAILED", "CANCELLED", "STOPPED", "BLOCKED"})
SIGN_IN_AGAIN = "Tapis sign-in expired or was revoked; ask the user to sign in again, then resume the job"


class VistaError(RuntimeError):
    """A Vista job that never became usable. The message is fixed text: no log lines, no tokens."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def needs_vista(job, step):
    return step in VISTA_STEPS or (step == "benchmark" and (job.get("params") or {}).get("answers_on") == "vista")


def is_cancelled(store, job):
    current = store.job(job["project_id"], job["id"])
    return current is not None and current["state"] == "cancelled"


def _set_state(store, job, **changes):
    """update_job only while the job is still running, so a cancel made meanwhile is never overwritten."""
    for expected in ("running", "waiting"):  # the two states a worker-owned job can be in
        if store.update_job(job["id"], expected_state=expected, **changes):
            return
    raise Cancelled()


def _error_text(step, exc):
    if isinstance(exc, tapis_submit.SubmitError):
        return SIGN_IN_AGAIN if exc.code == "unauthorized" else f"{step}: vista job {exc.code}: {exc}"
    if isinstance(exc, (PipelineError, VistaError)):
        return f"{step}: {exc.code}: {exc}"
    return f"{step}: {type(exc).__name__}"


def run_once(store, ctx, vista=None, skip_steps=frozenset(), job_id=None):
    """Claim one job and run its remaining steps. Returns the job as stored afterwards, or None when nothing was queued.
    `skip_steps` (operator option, e.g. draft_questions for a domain built from a paper list with no review) are recorded
    as done with {"skipped": "operator"} instead of running."""
    job = store.claim_job(kinds=list(JOB_KINDS), job_id=job_id)
    if job is None:
        return None
    steps = JOB_KINDS.get(job["kind"])
    progress = job.get("progress") or {}
    done, details = list(progress.get("done_steps", [])), dict(progress.get("steps", {}))
    step = job.get("step")
    try:
        if steps is None:
            raise PipelineError("unknown_kind", "this worker does not run that kind of job")
        with contextlib.ExitStack() as stack:
            session_ctx = None
            for step in [s for s in steps if s not in done]:
                _set_state(store, job, state="running", step=step)
                if step in skip_steps:
                    done.append(step)
                    details[step] = {"skipped": "operator"}
                    continue
                step_ctx = ctx
                if needs_vista(job, step):
                    if vista is None:
                        raise PipelineError("vista_unavailable", "this step needs a Vista job and job submission is not set up")
                    if session_ctx is None:
                        session_ctx = stack.enter_context(vista.session(job, ctx))
                    step_ctx = session_ctx
                result = pipelines.STEPS[step](step_ctx, job)
                done.append(step)
                details[step] = result
                _set_state(store, job, progress={"done_steps": done, "steps": details})
        _set_state(store, job, state="done", step=None if not done else done[-1])
        log.info("job %s (%s) done", job["id"], job["kind"])
    except Cancelled:
        log.info("job %s (%s) cancelled at step %s", job["id"], job["kind"], step)
    except Exception as exc:  # noqa: BLE001 - every failure is recorded on the job; the loop must keep running
        log.warning("job %s (%s) failed at step %s: %s", job["id"], job["kind"], step, type(exc).__name__)
        with contextlib.suppress(Cancelled):
            _set_state(store, job, state="failed", step=step, error=_error_text(step, exc))
    return store.job(job["project_id"], job["id"])


# ---------------------------------------------------------------------------------------------------------------------
# Vista jobs on a user's behalf

class VistaRunner:
    """Opens a FlexServ job for the requesting user, yields a Context wired to it, and always cancels the job afterwards.

    Injected so tests use fakes: `credential_for(username) -> TapisCredential` (decrypts the user's refresh token and exchanges it
    for a bounded access token; the deployment supplies this), `submit/status/cancel` (default tapis_submit), `discover(credential,
    job_uuid) -> (base_url, job_token)` (default: tapis_jobs; either may be None until the job's log and access file exist) and
    `clients(base_url, job_token, ctx) -> Context` (default: the Vista InferenceClient)."""

    def __init__(self, store, settings, credential_for, discover=None, clients=None, model="Qwen/Qwen3-32B", queue="gh-dev", max_minutes=120,
                 wait_seconds=1800, poll_seconds=15, sleep=time.sleep, clock=time.monotonic, transport=None,
                 submit=tapis_submit.submit_flexserv, status=tapis_submit.status, cancel=tapis_submit.cancel):
        self.store, self.settings, self.credential_for = store, settings, credential_for
        self.discover, self.clients = discover or _tapis_discover(settings, transport), clients or _inference_clients
        self.model, self.queue, self.max_minutes = model, queue, max_minutes
        self.wait_seconds, self.poll_seconds, self.sleep, self.clock, self.transport = wait_seconds, poll_seconds, sleep, clock, transport
        self.submit, self.status, self.cancel = submit, status, cancel

    @contextlib.contextmanager
    def session(self, job, ctx):
        credential = self.credential_for(job["requested_by"])
        audit = lambda action, detail: self.store.audit(job["project_id"], job["requested_by"], action, {**detail, "pipeline_job": job["id"]})  # noqa: E731
        info = self.submit(credential, self.settings, self.model, self.queue, self.max_minutes, audit=audit, transport=self.transport)
        uuid, closer = info["job"], None
        try:
            base_url, token = self._wait(job, credential, uuid, audit)
            vista_ctx = self.clients(base_url, token, ctx)
            closer = getattr(vista_ctx, "close", None)
            yield vista_ctx
        finally:
            try:
                self.cancel(credential, self.settings, uuid, audit=audit, transport=self.transport)
            except tapis_submit.SubmitError:
                log.warning("job %s: could not cancel the Vista job", job["id"])  # cancel() has already audited the failure
            if closer:
                closer()

    def _wait(self, job, credential, uuid, audit):
        """Poll until the job runs and its endpoint and token are readable. The job shows state `waiting` meanwhile."""
        _set_state(self.store, job, state="waiting")
        deadline = self.clock() + self.wait_seconds
        while True:
            if is_cancelled(self.store, job):
                raise Cancelled()
            state = self.status(credential, self.settings, uuid, audit=audit, transport=self.transport)["status"]
            if state in ENDED_STATES:
                raise VistaError("job_ended", "the Vista job ended before it was ready")
            if state == "RUNNING":
                base_url, token = self.discover(credential, uuid)
                if base_url and token:
                    _set_state(self.store, job, state="running")
                    return base_url, token
            if self.clock() > deadline:
                raise VistaError("start_timeout", "the Vista job did not become ready in time")
            self.sleep(self.poll_seconds)


def _tapis_discover(settings, transport):
    """The default discover: read the running job's Vista port and its own FlexServ token through tapis_jobs.py (GET only)."""
    def discover(credential, uuid):
        from .settings import TapisSettings
        from .tapis_jobs import TapisJobs
        reader = TapisJobs(TapisSettings(base_url=settings.base_url, token=credential.access_token), transport=transport)
        try:
            info = reader.discover(uuid)
            return info.get("base_url"), (reader.access_token(uuid) if info.get("base_url") else None)
        finally:
            reader.close()
    return discover


def _inference_clients(base_url, job_token, ctx):
    """The default clients: the job's chat model as model A and its embedder, through the audited InferenceClient."""
    from .inference import MAX_ATTEMPT_BUDGET, InferenceClient
    from .settings import InferenceSettings
    model = ctx.model_ids.get("drafter") or "Qwen/Qwen3-32B"
    embedding_model = os.environ.get("DSS_INFER_EMBEDDING_MODEL", "").strip()
    client = InferenceClient(InferenceSettings(base_url=base_url, model=model, api_key=job_token, embedding_model=embedding_model), attempt_budget=MAX_ATTEMPT_BUDGET)
    derived = ctx.with_models(chat_a=lambda messages, max_tokens: client.chat(messages, max_tokens=max_tokens, timeout=300).content,
                              embed_texts=(lambda texts: client.embed(texts)[0]) if embedding_model else ctx.embed_texts,
                              embedding_model=embedding_model or ctx.embedding_model)
    derived = derived.with_models(embed_client=client if embedding_model else None)
    derived.close = client.close
    return derived


class AttachedVista:
    """Use a FlexServ job the operator already started and found with `scientific-dss vista-discover --write-env FILE`,
    instead of submitting one: for running the worker from the operator's machine while the deployed worker cannot submit
    (no stored refresh token; FlexServ runs on the `public` tenant). It never submits, waits for or cancels a job; the
    operator owns the job. FILE must be a 0600 regular file with DSS_INFER_BASE_URL, DSS_INFER_MODEL, DSS_INFER_API_KEY and
    DSS_INFER_EMBEDDING_MODEL (vista-discover writes the first three; add the embedder's name). The token is never logged."""

    def __init__(self, store, env_file, clients=None):
        self.store, self.env_file, self.clients = store, Path(env_file), clients or _attached_clients
        self.settings = read_attach_env(self.env_file)

    @contextlib.contextmanager
    def session(self, job, ctx):
        self.store.audit(job["project_id"], job["requested_by"], "vista.attached",
                         {"pipeline_job": job["id"], "model": self.settings.model, "embedding_model": self.settings.embedding_model})
        vista_ctx = self.clients(self.settings, ctx)
        try:
            yield vista_ctx
        finally:
            closer = getattr(vista_ctx, "close", None)
            if closer:
                closer()


def read_attach_env(path):
    """InferenceSettings from an attach file; refuses a symlink, a file others can read, or a missing key."""
    import stat
    from dotenv import dotenv_values
    from .settings import InferenceSettings
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise VistaError("attach_file", "the attach file must be a regular file, not a symlink")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise VistaError("attach_file", "the attach file must have mode 0600")
    values = dotenv_values(path)
    keys = ("DSS_INFER_BASE_URL", "DSS_INFER_MODEL", "DSS_INFER_API_KEY", "DSS_INFER_EMBEDDING_MODEL")
    missing = [k for k in keys if not (values.get(k) or "").strip()]
    if missing:
        raise VistaError("attach_file", f"the attach file lacks {', '.join(missing)}")
    try:
        return InferenceSettings(base_url=values["DSS_INFER_BASE_URL"].strip(), model=values["DSS_INFER_MODEL"].strip(),
                                 api_key=values["DSS_INFER_API_KEY"].strip(), embedding_model=values["DSS_INFER_EMBEDDING_MODEL"].strip())
    except ValueError:
        raise VistaError("attach_file", "the attach file has an invalid URL or model name") from None


def _attached_clients(settings, ctx):
    """The attached job's chat model as model A and its embedder, through the audited InferenceClient. Its call budget is the
    client's maximum (600): ~19,000 passages at 32 per call fit; a run that uses it up is resumed by the next run."""
    from .inference import MAX_ATTEMPT_BUDGET, InferenceClient
    client = InferenceClient(settings, attempt_budget=MAX_ATTEMPT_BUDGET)
    derived = ctx.with_models(chat_a=lambda messages, max_tokens: client.chat(messages, max_tokens=max_tokens, timeout=300).content,
                              embed_texts=lambda texts: client.embed(texts)[0], embedding_model=settings.embedding_model,
                              embed_client=client)
    derived.close = client.close
    return derived


# ---------------------------------------------------------------------------------------------------------------------
# wiring from the environment, and the loop

class _Rotating:
    """Tejas providers carry a per-instance call budget; a long job takes a fresh one every `calls` calls."""

    def __init__(self, settings, calls=50):
        from .openai_provider import OpenAIProvider
        self._make, self._calls, self._n, self._provider = lambda: OpenAIProvider(settings), calls, 0, None

    def provider(self):
        if self._provider is None or self._n >= self._calls:
            self._provider, self._n = self._make(), 0
        self._n += 1
        return self._provider

    def chat(self, messages, max_tokens):
        return self.provider().chat_text(messages, max_tokens=max_tokens)

    def answer(self, query, retrieval):
        return self.provider().answer(query, retrieval)


def context_from_env(store):
    """A Context with Tejas (answerer, checker and judge) wired from the environment; Vista pieces arrive per job."""
    from .settings import OpenAISettings
    base = OpenAISettings.from_env()
    ctx = Context(store=store)
    if base.enabled and base.api_key:
        answer = dataclasses.replace(base, response_model=os.environ.get("DSS_ANSWER_MODEL", "").strip() or "Qwen3-32B")
        judge = dataclasses.replace(base, response_model=os.environ.get("DSS_JUDGE_MODEL", "").strip() or base.response_model)
        judge_chat = _Rotating(judge).chat
        ctx = ctx.with_models(chat_b=judge_chat, judge=pipelines.judge_with_chat(judge_chat), answerer=_Rotating(answer),
                              model_ids={"drafter": os.environ.get("DSS_VISTA_MODEL", "").strip() or "Qwen/Qwen3-32B", "checker": judge.response_model,
                                         "judge": judge.response_model, "answerer": answer.response_model,
                                         "embedder": os.environ.get("DSS_INFER_EMBEDDING_MODEL", "").strip() or None})
    return with_service_search(ctx)


def with_service_search(ctx, models=None):
    """Benchmark the path users get: the service's search models and Tejas answer model, plain and in-depth, with the same
    per-domain vector caches. Left offline only when the search models are not configured (then the scorecard says so)."""
    from .service_api import IN_DEPTH_CONFIG, PLAIN_CONFIG, _documents, models_from_env
    from .strategies import RetrievalStrategies
    try:
        models = models or models_from_env()
    except (ImportError, ValueError, RuntimeError) as exc:
        log.warning("benchmark search models unavailable (%s); benchmark runs offline", type(exc).__name__)
        return ctx

    def strategies_for(retriever):
        summaries = {c["source_id"]: c["summary"] for d in _documents(retriever, "cards.json") for c in d.get("cards", [])
                     if c.get("source_id") and c.get("summary")}
        return RetrievalStrategies(retriever, models.answer_chat, models.embedder_of(retriever.domain), rerank=models.rerank,
                                   candidates=64, per_source_cap=1, summaries=summaries)
    return ctx.with_models(search_provider=lambda retriever: models.embedder_of(retriever.domain), strategies_factory=strategies_for,
                           configurations=(PLAIN_CONFIG, IN_DEPTH_CONFIG))


def vista_from_env(store, credential_for):
    """A VistaRunner when job submission is approved (DSS_ALLOW_JOB_SUBMISSION=1) and a tenant is configured, else None."""
    from .settings import TapisSettings
    if not tapis_submit.submissions_enabled():
        return None
    base_url = os.environ.get("DSS_TAPIS_BASE_URL", "").strip()
    if not base_url:
        return None
    return VistaRunner(store, TapisSettings(base_url=base_url, token="unused-the-credential-carries-the-token"), credential_for,
                       model=os.environ.get("DSS_VISTA_MODEL", "").strip() or "Qwen/Qwen3-32B", queue=os.environ.get("DSS_VISTA_QUEUE", "").strip() or "gh-dev",
                       max_minutes=int(os.environ.get("DSS_VISTA_MAX_MINUTES", "") or 120), wait_seconds=60 * int(os.environ.get("DSS_VISTA_WAIT_MINUTES", "") or 30))


def run_forever(store, ctx, vista=None, poll=5.0, max_backoff=60.0, sleep=time.sleep, stop=lambda: False, skip_steps=frozenset()):
    """Claim and run jobs until `stop()`; idle sleeps `poll` seconds; unexpected errors back off exponentially up to `max_backoff`."""
    delay = poll
    while not stop():
        try:
            job = run_once(store, ctx, vista, skip_steps)
            delay = poll
            if job is not None:
                continue
        except Exception as exc:  # noqa: BLE001 - e.g. the database is briefly unreachable
            log.warning("worker loop error: %s", type(exc).__name__)
            delay = min(max_backoff, delay * 2)
        sleep(delay)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the domain ingestion worker.")
    parser.add_argument("--once", action="store_true", help="run at most one job and exit")
    parser.add_argument("--attach-env", type=Path, help="use the running FlexServ job in this 0600 env file instead of submitting one (implies --once)")
    parser.add_argument("--job", help="claim only this job id (required with --attach-env, so an operator run never takes another job)")
    parser.add_argument("--skip-steps", default="", help="comma-separated steps to record as skipped, e.g. draft_questions")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if args.attach_env and not args.job:
        parser.error("--attach-env needs --job: name the job this run may claim")
    skip = frozenset(s.strip() for s in args.skip_steps.split(",") if s.strip())
    unknown = skip - {step for steps in JOB_KINDS.values() for step in steps}
    if unknown:
        parser.error(f"unknown steps: {', '.join(sorted(unknown))}")
    from .service_api import vector_cache_root
    from .store import store_from_env
    store = store_from_env()
    ctx = context_from_env(store).with_models(vector_cache_root=vector_cache_root())

    def no_credentials(username):
        raise PipelineError("no_credential_provider", "this deployment has no way to turn a stored refresh token into an access token yet")
    vista = AttachedVista(store, args.attach_env) if args.attach_env else vista_from_env(store, no_credentials)
    if args.once or args.attach_env:
        job = run_once(store, ctx, vista, skip_steps=skip, job_id=args.job)
        print(json.dumps({"job": (job or {}).get("id"), "state": (job or {}).get("state"), "error": (job or {}).get("error")}))
        return 0
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(True))
    run_forever(store, ctx, vista, skip_steps=skip, poll=float(os.environ.get("DSS_WORKER_POLL_SECONDS", "") or 5), stop=lambda: bool(stopping))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
