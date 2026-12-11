"""The only module that writes to Tapis: submit a FlexServ job on a user's behalf, check it, cancel it
(docs/design/2026-11-22-domain-evidence-service.md, "Vista jobs on a user's behalf").

Rules, each covered by tests/test_tapis_submit.py:
- Submitting is disabled unless the environment says DSS_ALLOW_JOB_SUBMISSION=1 (`submissions_enabled()`); a real submission
  spends a person's allocation, so the person running the service must approve it. Cancel and status are always allowed:
  cleaning up a job must never depend on that switch.
- Every call takes an explicit `TapisCredential`. This module never reads a token from the environment or the database.
- https only, on an allowlisted tenant host (ALLOWED_SUBMIT_HOSTS), no redirects (httpx would forward X-Tapis-Token), no proxy
  settings from the environment, bounded response size, short timeouts.
- The token is sent only in the X-Tapis-Token header. It is never logged, returned, put in an audit row or in an exception.
  Tapis response bodies are never copied into errors either: they can echo request headers.
- Every call, allowed or refused, writes one audit row through the `audit(action, detail)` callback, with outcome and job id only.
"""
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from .settings import MODEL_PATTERN
from .tapis_jobs import UUID

# Both tenants named in the design. Since 2026-12-11 FlexServ-1.4.0 is on `portals`, where the pods live, and runs on
# `vista-flexserv-dss` (deploy/tapis/vista-flexserv.system.json): the app names no system, and portals' own Vista systems run
# Singularity only, not the app's ZIP runtime. The system signs in as the submitting Tapis user with that user's TMS key.
ALLOWED_SUBMIT_HOSTS = frozenset({"public.tapis.io", "portals.tapis.io"})
ENABLE_ENV = "DSS_ALLOW_JOB_SUBMISSION"
ALLOCATION_ENV = "DSS_TAPIS_ALLOCATION"  # the TACC allocation charged (Slurm -A); required to submit
APP_ID, APP_VERSION, EXEC_SYSTEM = "FlexServ-1.4.0", "1.4.0", "vista-flexserv-dss"
# The app arguments that worked in the 2026-11 runs and the 2026-12-11 portals job, under the app's own argument names: an
# unnamed or differently named argument makes Tapis add the app's default as well, so the job gets the flag twice.
# `modelName` and `enableHttps` are added per job.
BASE_APP_ARGS = (("servingProfile", "--serving-profile decode"), ("attnImplementation", "--attn-implementation sdpa"),
                 ("dtype", "--dtype bfloat16"), ("continuousBatching", "--continuous-batching true"), ("cbHybridCache", "--cb-hybrid-cache auto"),
                 ("modelTimeout", "--model-timeout 186400"), ("quantization", "--quantization none"), ("trustRemoteCode", "--trust-remote-code false"))
# Scheduler options under the app's names, so they replace its defaults (the app's own allocation is a `<< allocation >>` placeholder).
SCHEDULER_PROFILE = ("TACC Scheduler Profile", "--tapis-profile tacc-apptainer")
ALLOCATION_OPTION = "TACC Resource Allocation"
QUEUE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
ALLOCATION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
MAX_MINUTES = 120  # the gh-dev queue's wall clock
MAX_RESPONSE_BYTES = 256 * 1024
TIMEOUT = 30
DISABLED_MESSAGE = "job submission is disabled; the user must approve real submissions"


class SubmitError(RuntimeError):
    """A refused or failed Tapis call. `code` is stable; the message never contains the token or a response body."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def submissions_enabled():
    return os.environ.get(ENABLE_ENV, "").strip() == "1"


def allocation():
    """DSS_TAPIS_ALLOCATION, or SubmitError: without -A Slurm on Vista refuses the job (the app's default is a placeholder)."""
    value = os.environ.get(ALLOCATION_ENV, "").strip()
    if not ALLOCATION_PATTERN.fullmatch(value):
        raise SubmitError("no_allocation", f"Set {ALLOCATION_ENV} to the TACC allocation the job is charged to.")
    return value


@dataclass(frozen=True)
class TapisCredential:
    """A user's short-lived Tapis access token. Constructed by the caller (from the refresh-token vault); repr hides the token."""
    username: str
    access_token: str = field(repr=False)

    def __post_init__(self):
        token = self.access_token
        if not isinstance(token, str) or not token or len(token) > 8192 or re.search(r"\s", token):
            raise ValueError("invalid Tapis credential")
        if not isinstance(self.username, str) or not self.username:
            raise ValueError("invalid Tapis credential")

    def __str__(self):
        return f"TapisCredential({self.username})"


def tenant_origin(base_url):
    """https origin of an allowlisted tenant host, or SubmitError. Host comes from urlsplit().hostname only."""
    try:
        parts = urlsplit((base_url or "").strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        raise SubmitError("bad_host", "The Tapis URL is not valid.") from None
    if (parts.scheme != "https" or host not in ALLOWED_SUBMIT_HOSTS or parts.username or parts.password or parts.query or parts.fragment
            or parts.path not in ("", "/") or port not in (None, 443)):
        raise SubmitError("bad_host", "The Tapis URL must be https on an allowlisted tenant host.")
    return f"https://{host}"


def _check_uuid(value):
    if not isinstance(value, str) or not UUID.fullmatch(value):
        raise SubmitError("bad_job", "The job must be a Tapis job UUID.")
    return value


def flexserv_request(model, queue, max_minutes, account, name="dss-flexserv"):
    """The job submission body. Validates every value that reaches Tapis."""
    if not isinstance(model, str) or not re.fullmatch(MODEL_PATTERN, model):
        raise SubmitError("bad_request", "The model is not a valid model identifier.")
    if not isinstance(queue, str) or not QUEUE_PATTERN.fullmatch(queue):
        raise SubmitError("bad_request", "The queue name is not valid.")
    if type(max_minutes) is not int or not 1 <= max_minutes <= MAX_MINUTES:
        raise SubmitError("bad_request", f"max_minutes must be a whole number from 1 to {MAX_MINUTES}.")
    if not isinstance(account, str) or not ALLOCATION_PATTERN.fullmatch(account):
        raise SubmitError("no_allocation", "The allocation name is not valid.")
    args = list(BASE_APP_ARGS) + [("modelName", f"--model-name {model}"), ("enableHttps", "--enable-https")]
    scheduler = [SCHEDULER_PROFILE, (ALLOCATION_OPTION, f"-A {account}")]
    return {"name": name, "appId": APP_ID, "appVersion": APP_VERSION, "execSystemId": EXEC_SYSTEM, "execSystemLogicalQueue": queue,
            "maxMinutes": max_minutes, "parameterSet": {"appArgs": [{"name": n, "arg": a} for n, a in args],
                                                        "schedulerOptions": [{"name": n, "arg": a} for n, a in scheduler]}}


class _Call:
    """One authenticated request. Closed after use; the token lives only in this client's default headers."""

    def __init__(self, credential, settings, transport):
        if not isinstance(credential, TapisCredential):
            raise SubmitError("no_credential", "An explicit Tapis credential is required.")
        origin = tenant_origin(getattr(settings, "base_url", ""))
        self._client = httpx.Client(base_url=origin, timeout=TIMEOUT, follow_redirects=False, trust_env=False, transport=transport,
                                    headers={"X-Tapis-Token": credential.access_token, "Accept": "application/json"})

    def request(self, method, path, body=None):
        try:
            with self._client.stream(method, path, json=body) as response:
                status = response.status_code
                parts, size = [], 0
                for part in response.iter_bytes():
                    size += len(part)
                    if size > MAX_RESPONSE_BYTES:
                        raise SubmitError("too_large", "The Tapis response exceeded the size limit.")
                    parts.append(part)
        except SubmitError:
            raise
        except httpx.HTTPError:
            raise SubmitError("request_failed", "The Tapis request failed.") from None
        if status in (401, 403):
            raise SubmitError("unauthorized", "Tapis rejected the token (expired, revoked or wrong tenant); the user must sign in again.")
        if status == 404:
            raise SubmitError("not_found", "Tapis has no such job.")
        if not 200 <= status < 300:
            raise SubmitError("http_error", f"Tapis returned HTTP {status}.")
        try:
            data = json.loads(b"".join(parts))
        except ValueError:
            raise SubmitError("unreadable", "The Tapis reply was not readable.") from None
        return data if isinstance(data, dict) else {}

    def close(self):
        self._client.close()


def _audited(audit, action, detail, run):
    """Run `run()`; write exactly one audit row with the outcome whether it succeeds or fails."""
    if not callable(audit):
        raise TypeError("an audit callback is required for every Tapis call")
    try:
        result = run()
    except SubmitError as exc:
        audit(action, {**detail, "outcome": "failed", "code": exc.code})
        raise
    audit(action, {**detail, "outcome": "ok", **{k: v for k, v in result.items() if k in ("job", "status")}})
    return result


def submit_flexserv(credential, settings, model, queue, max_minutes, *, audit, transport=None):
    """Submit a FlexServ job as `credential`'s user. Returns {"job": uuid, "status": ...}. Raises SubmitError("disabled") unless
    DSS_ALLOW_JOB_SUBMISSION=1."""
    detail = {"user": getattr(credential, "username", None), "model": model if isinstance(model, str) else None, "queue": queue if isinstance(queue, str) else None,
              "max_minutes": max_minutes if type(max_minutes) is int else None}

    def run():
        if not submissions_enabled():
            raise SubmitError("disabled", DISABLED_MESSAGE)
        body = flexserv_request(model, queue, max_minutes, allocation())
        call = _Call(credential, settings, transport)
        try:
            data = call.request("POST", "/v3/jobs/submit", body)
        finally:
            call.close()
        result = data.get("result") if isinstance(data.get("result"), dict) else {}
        uuid = result.get("uuid")
        if not isinstance(uuid, str) or not UUID.fullmatch(uuid):
            raise SubmitError("unreadable", "The Tapis reply had no job id.")
        return {"job": uuid, "status": result.get("status") if isinstance(result.get("status"), str) else None}
    return _audited(audit, "tapis.submit", detail, run)


def cancel(credential, settings, job_uuid, *, audit, transport=None):
    """Cancel a job. Always allowed (cleanup). Returns {"job": uuid}."""
    detail = {"user": getattr(credential, "username", None), "job": job_uuid if isinstance(job_uuid, str) and UUID.fullmatch(job_uuid) else None}

    def run():
        call = _Call(credential, settings, transport)
        try:
            call.request("POST", f"/v3/jobs/{_check_uuid(job_uuid)}/cancel")
        finally:
            call.close()
        return {"job": job_uuid}
    return _audited(audit, "tapis.cancel", detail, run)


def status(credential, settings, job_uuid, *, audit, transport=None):
    """The job's status string (for example PENDING, RUNNING, FINISHED). Returns {"job": uuid, "status": str or None}."""
    detail = {"user": getattr(credential, "username", None), "job": job_uuid if isinstance(job_uuid, str) and UUID.fullmatch(job_uuid) else None}

    def run():
        call = _Call(credential, settings, transport)
        try:
            data = call.request("GET", f"/v3/jobs/{_check_uuid(job_uuid)}/status")
        finally:
            call.close()
        result = data.get("result") if isinstance(data.get("result"), dict) else {}
        value = result.get("status")
        return {"job": job_uuid, "status": value if isinstance(value, str) else None}
    return _audited(audit, "tapis.status", detail, run)
