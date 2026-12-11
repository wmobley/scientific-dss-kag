"""Tapis job submission: disabled by default, host allowlist, token handling, audit rows. MockTransport only: no network."""
import json
import logging
from pathlib import Path

import httpx
import pytest

from scientific_dss_kag import tapis_submit
from scientific_dss_kag.settings import TapisSettings
from scientific_dss_kag.tapis_submit import SubmitError, TapisCredential

TOKEN = "eyJ.user-access-token.signature"
SETTINGS_TOKEN = "eyJ.settings-token-that-must-not-be-sent.sig"
UUID = "761e6531-1234-4abc-8def-0123456789ab-007"
SETTINGS = TapisSettings(base_url="https://public.tapis.io", token=SETTINGS_TOKEN)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def credential():
    return TapisCredential(username="alice", access_token=TOKEN)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("DSS_ALLOW_JOB_SUBMISSION", "1")
    monkeypatch.setenv("DSS_TAPIS_ALLOCATION", "BCS24008")


@pytest.fixture
def audit_rows():
    rows = []
    return rows


def recorder(audit_rows):
    return lambda action, detail: audit_rows.append((action, detail))


def server(responses, calls):
    def handler(request):
        calls.append(request)
        status, body = responses.get((request.method, request.url.path), (404, {"message": "no " + TOKEN}))
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handler)


def submit(credential, audit_rows, transport, **overrides):
    args = {"model": "Qwen/Qwen3-32B", "queue": "gh-dev", "max_minutes": 90, **overrides}
    return tapis_submit.submit_flexserv(credential, SETTINGS, args["model"], args["queue"], args["max_minutes"], audit=recorder(audit_rows), transport=transport)


def test_submission_is_disabled_by_default(credential, audit_rows, monkeypatch):
    monkeypatch.delenv("DSS_ALLOW_JOB_SUBMISSION", raising=False)
    calls = []
    assert tapis_submit.submissions_enabled() is False
    with pytest.raises(SubmitError) as err:
        submit(credential, audit_rows, server({}, calls))
    assert err.value.code == "disabled"
    assert "job submission is disabled; the user must approve real submissions" in str(err.value)
    assert calls == []  # nothing left the process
    assert [(a, d["outcome"], d["code"]) for a, d in audit_rows] == [("tapis.submit", "failed", "disabled")]


@pytest.mark.parametrize("value", ["", "0", "true", "yes", "2"])
def test_only_one_enables_submission(value, monkeypatch):
    monkeypatch.setenv("DSS_ALLOW_JOB_SUBMISSION", value)
    assert tapis_submit.submissions_enabled() is False


def test_submit_sends_user_token_and_flexserv_arguments(credential, audit_rows, enabled):
    calls = []
    transport = server({("POST", "/v3/jobs/submit"): (200, {"result": {"uuid": UUID, "status": "PENDING"}})}, calls)
    result = submit(credential, audit_rows, transport)
    assert result == {"job": UUID, "status": "PENDING"}
    request = calls[0]
    assert request.headers["X-Tapis-Token"] == TOKEN  # the credential's token, never the settings' one
    assert SETTINGS_TOKEN not in str(request.headers)
    body = json.loads(request.content)
    assert body["appId"] == "FlexServ-1.4.0" and body["execSystemId"] == "vista-flexserv-dss"
    assert body["execSystemLogicalQueue"] == "gh-dev" and body["maxMinutes"] == 90
    args = {a["name"]: a["arg"] for a in body["parameterSet"]["appArgs"]}
    assert args["modelName"] == "--model-name Qwen/Qwen3-32B" and args["enableHttps"] == "--enable-https"
    assert args["servingProfile"] == "--serving-profile decode" and args["quantization"] == "--quantization none"
    assert not any(name.startswith("arg") for name in args)  # the app's own names, so Tapis adds no second copy of a default
    scheduler = {o["name"]: o["arg"] for o in body["parameterSet"]["schedulerOptions"]}
    assert scheduler == {"TACC Scheduler Profile": "--tapis-profile tacc-apptainer", "TACC Resource Allocation": "-A BCS24008"}
    assert len(audit_rows) == 1 and audit_rows[0][0] == "tapis.submit"
    assert audit_rows[0][1] == {"user": "alice", "model": "Qwen/Qwen3-32B", "queue": "gh-dev", "max_minutes": 90, "outcome": "ok", "job": UUID, "status": "PENDING"}


@pytest.mark.parametrize("url", ["http://public.tapis.io", "https://evil.example.com", "https://public.tapis.io.evil.com", "https://evil.public.tapis.io",
                                 "https://public.tapis.io@evil.com", "https://user:pw@public.tapis.io", "https://public.tapis.io:8443",
                                 "https://public.tapis.io/v3", "https://127.0.0.1", "", "ftp://public.tapis.io"])
def test_host_allowlist(url, credential, audit_rows, enabled):
    calls = []
    settings = type("S", (), {"base_url": url})()
    with pytest.raises(SubmitError) as err:
        tapis_submit.submit_flexserv(credential, settings, "Qwen/Qwen3-32B", "gh-dev", 60, audit=recorder(audit_rows), transport=server({}, calls))
    assert err.value.code == "bad_host" and calls == []
    assert audit_rows[0][1]["outcome"] == "failed"


def test_portals_tenant_is_allowed(credential, audit_rows, enabled):
    calls = []
    settings = type("S", (), {"base_url": "https://portals.tapis.io/"})()
    transport = server({("POST", "/v3/jobs/submit"): (200, {"result": {"uuid": UUID, "status": "PENDING"}})}, calls)
    tapis_submit.submit_flexserv(credential, settings, "Qwen/Qwen3-32B", "gh-dev", 60, audit=recorder(audit_rows), transport=transport)
    assert calls[0].url.host == "portals.tapis.io"


def test_an_explicit_credential_is_required_and_the_environment_is_not_read(audit_rows, enabled, monkeypatch):
    monkeypatch.setenv("DSS_TAPIS_TOKEN", "env-token-must-not-be-used")
    calls = []
    for bad in (None, "just-a-string", {"access_token": TOKEN}):
        with pytest.raises(SubmitError) as err:
            submit(bad, audit_rows, server({}, calls))
        assert err.value.code == "no_credential"
    assert calls == []
    assert "DSS_TAPIS_TOKEN" not in (ROOT / "src/scientific_dss_kag/tapis_submit.py").read_text()


def test_credential_rejects_unusable_tokens():
    for bad in ("", "has space", "line\nbreak", "x" * 9000):
        with pytest.raises(ValueError):
            TapisCredential(username="alice", access_token=bad)


def test_token_never_appears_in_errors_logs_audit_or_repr(credential, audit_rows, enabled, caplog):
    caplog.set_level(logging.DEBUG)
    calls = []
    echo = {"message": f"bad request, header was {TOKEN}", "token": TOKEN}
    for status, code in ((500, "http_error"), (401, "unauthorized"), (403, "unauthorized"), (404, "not_found"), (400, "http_error")):
        with pytest.raises(SubmitError) as err:
            submit(credential, audit_rows, server({("POST", "/v3/jobs/submit"): (status, dict(echo))}, calls))
        assert err.value.code == code
        assert TOKEN not in str(err.value) and TOKEN not in repr(err.value)
    assert TOKEN not in repr(credential) and TOKEN not in str(credential)
    assert TOKEN not in json.dumps(audit_rows)
    assert TOKEN not in caplog.text
    assert len(audit_rows) == 5  # one row per call, failures included


def test_a_success_reply_without_a_job_id_is_an_error(credential, audit_rows, enabled):
    with pytest.raises(SubmitError) as err:
        submit(credential, audit_rows, server({("POST", "/v3/jobs/submit"): (200, {"result": {"uuid": "not-a-uuid"}})}, []))
    assert err.value.code == "unreadable"


def test_redirects_are_not_followed(credential, audit_rows, enabled):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example.com/steal"})
    with pytest.raises(SubmitError) as err:
        submit(credential, audit_rows, httpx.MockTransport(handler))
    assert err.value.code == "http_error"
    assert len(calls) == 1 and calls[0].url.host == "public.tapis.io"


def test_network_errors_become_submit_errors_without_the_original_text(credential, audit_rows, enabled):
    def handler(request):
        raise httpx.ConnectError(f"cannot reach, token {TOKEN}")
    with pytest.raises(SubmitError) as err:
        submit(credential, audit_rows, httpx.MockTransport(handler))
    assert err.value.code == "request_failed" and TOKEN not in str(err.value) and err.value.__cause__ is None


def test_request_values_are_validated_before_anything_is_sent(credential, audit_rows, enabled):
    calls = []
    transport = server({}, calls)
    for overrides in ({"model": "../etc/passwd"}, {"model": "a b"}, {"queue": "gh dev; rm"}, {"queue": ""}, {"max_minutes": 0}, {"max_minutes": 121}, {"max_minutes": "60"}):
        with pytest.raises(SubmitError) as err:
            submit(credential, audit_rows, transport, **overrides)
        assert err.value.code == "bad_request"
    assert calls == []


def test_cancel_works_while_submission_is_disabled_and_is_audited(credential, audit_rows, monkeypatch):
    monkeypatch.delenv("DSS_ALLOW_JOB_SUBMISSION", raising=False)
    calls = []
    transport = server({("POST", f"/v3/jobs/{UUID}/cancel"): (200, {"result": {"message": "ok"}})}, calls)
    assert tapis_submit.cancel(credential, SETTINGS, UUID, audit=recorder(audit_rows), transport=transport) == {"job": UUID}
    assert calls[0].method == "POST" and calls[0].headers["X-Tapis-Token"] == TOKEN
    assert audit_rows == [("tapis.cancel", {"user": "alice", "job": UUID, "outcome": "ok"})]


def test_cancel_failure_is_audited_and_raised(credential, audit_rows):
    with pytest.raises(SubmitError):
        tapis_submit.cancel(credential, SETTINGS, UUID, audit=recorder(audit_rows), transport=server({}, []))
    assert audit_rows[0][0] == "tapis.cancel" and audit_rows[0][1]["outcome"] == "failed"
    with pytest.raises(SubmitError) as err:
        tapis_submit.cancel(credential, SETTINGS, "../../x", audit=recorder(audit_rows), transport=server({}, []))
    assert err.value.code == "bad_job" and len(audit_rows) == 2


def test_status_reads_the_job_status(credential, audit_rows):
    transport = server({("GET", f"/v3/jobs/{UUID}/status"): (200, {"result": {"status": "RUNNING"}})}, [])
    assert tapis_submit.status(credential, SETTINGS, UUID, audit=recorder(audit_rows), transport=transport) == {"job": UUID, "status": "RUNNING"}
    assert audit_rows[0][0] == "tapis.status" and audit_rows[0][1]["status"] == "RUNNING"


def test_an_audit_callback_is_mandatory(credential, enabled):
    with pytest.raises(TypeError):
        tapis_submit.submit_flexserv(credential, SETTINGS, "Qwen/Qwen3-32B", "gh-dev", 60, audit=None, transport=server({}, []))


def test_only_this_module_issues_write_requests():
    """tapis_jobs.py stays read only; the write verbs live here and nowhere else in the package."""
    for path in (ROOT / "src/scientific_dss_kag").glob("*.py"):
        if path.name in ("tapis_submit.py", "policy.py"):
            continue
        assert "/v3/jobs/submit" not in path.read_text(), path.name


@pytest.mark.parametrize("value", ["", "  ", "-A X", "BCS 24008", "a;rm", "x" * 41])
def test_submit_needs_a_valid_allocation(value, credential, audit_rows, enabled, monkeypatch):
    monkeypatch.setenv("DSS_TAPIS_ALLOCATION", value)
    calls = []
    with pytest.raises(SubmitError) as err:
        submit(credential, audit_rows, server({}, calls))
    assert err.value.code == "no_allocation" and calls == []
    assert audit_rows[0][1]["outcome"] == "failed" and audit_rows[0][1]["code"] == "no_allocation"


def test_the_exec_system_definition_matches_the_submitted_system():
    system = json.loads((ROOT / "deploy" / "tapis" / "vista-flexserv.system.json").read_text())
    assert system["id"] == tapis_submit.EXEC_SYSTEM
    assert {r["runtimeType"] for r in system["jobRuntimes"]} >= {"ZIP"}  # FlexServ-1.4.0 is a ZIP app
    assert system["effectiveUserId"] == "${apiUserId}" and system["defaultAuthnMethod"] == "TMS_KEYS"  # each user's own key
    assert "gh-dev" in {q["name"] for q in system["batchLogicalQueues"]}
