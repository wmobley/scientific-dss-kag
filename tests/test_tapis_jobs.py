"""Read-only Tapis job reader and vista-discover. MockTransport only: no network, no real tokens."""
import json
import re
from pathlib import Path
import httpx
import pytest
from scientific_dss_kag.policy import check_policy
from scientific_dss_kag.settings import TapisSettings, normalize_tapis_url
from scientific_dss_kag.tapis_jobs import TapisError, TapisJobs, model_from_app_args, port_from_log, redacted_tail

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "eyJ.not-a-real-jwt.signature"
UUID = "761e6531-1234-4abc-8def-0123456789ab-007"
SETTINGS = dict(base_url="https://public.tapis.io", token=TOKEN)
LOG = "\x1b[32mINFO\x1b[0m starting\nmodel loaded\nServing on https://vista.tacc.utexas.edu:60731/v1 (token=flex-secret-123)\nready\n"


OUT_DIR = "/scratch/06659/user/tapis/" + UUID + "/output"


def job_record(status="RUNNING", args=("--model-name Qwen/Qwen3-32B", "--enable-https")):
    return {"status": "success", "result": {"status": status, "appId": "FlexServ-1.4.0", "appVersion": "1.4.0", "execSystemId": "vista-test-nairr",
                                            "execSystemOutputDir": OUT_DIR,
                                            "parameterSet": {"appArgs": [{"name": f"a{i}", "arg": a} for i, a in enumerate(args)]}}}


def reader(responses, calls=None):
    calls = calls if calls is not None else []

    def handler(request):
        calls.append(request)
        path = request.url.path
        status, body = responses.get(path, (404, {"message": "nope " + TOKEN}))
        if isinstance(body, (dict, list)):
            return httpx.Response(status, json=body)
        return httpx.Response(status, content=body.encode() if isinstance(body, str) else body)
    return TapisJobs(TapisSettings(**SETTINGS), transport=httpx.MockTransport(handler)), calls


LISTING = {"result": [{"name": "tapisjob.out", "type": "file"}, {"name": "../etc/passwd"}, {"name": "tapisjob.err"}, {"name": "flexserv_access_info.txt"}]}
FLEX_TOKEN = "a" * 64
ACCESS_INFO = f"FlexServ address: https://vista.tacc.utexas.edu:60731  FlexServ token: {FLEX_TOKEN}\n"
FULL = {f"/v3/jobs/{UUID}": (200, job_record()),
        # running job: the Files API on the exec system
        f"/v3/files/ops/vista-test-nairr{OUT_DIR}": (200, LISTING),
        f"/v3/files/content/vista-test-nairr{OUT_DIR}/tapisjob.out": (200, LOG),
        f"/v3/files/content/vista-test-nairr{OUT_DIR}/flexserv_access_info.txt": (200, ACCESS_INFO),
        # finished job: the Jobs output routes
        f"/v3/jobs/{UUID}/output/list/": (200, LISTING),
        f"/v3/jobs/{UUID}/output/download/tapisjob.out": (200, LOG)}


def test_tapis_url_is_an_explicit_allowlist_not_a_suffix_match():
    assert normalize_tapis_url("https://public.tapis.io") == normalize_tapis_url("https://public.tapis.io:443/") == "https://public.tapis.io"
    for bad in ("https://evil-tapis.io", "https://public.tapis.io.evil.com", "https://a.tapis.io@evil.com", "http://public.tapis.io", "https://tapis.io",
                "https://public.tapis.io:8443", "https://public.tapis.io/v3", "https://public.tapis.io?x=1", "https://user:pw@public.tapis.io", "https://1.2.3.4"):
        with pytest.raises(ValueError):
            normalize_tapis_url(bad)


def test_settings_need_both_values_and_hide_the_token():
    s = TapisSettings(**SETTINGS)
    assert s.configured and s.origin == "https://public.tapis.io" and TOKEN not in repr(s)
    assert not TapisSettings().configured
    with pytest.raises(ValueError):
        TapisSettings(base_url="https://public.tapis.io")
    with pytest.raises(ValueError):
        TapisSettings(**{**SETTINGS, "token": "has space"})
    with pytest.raises(ValueError):
        TapisJobs(TapisSettings())


def test_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DSS_TAPIS_BASE_URL", raising=False)
    monkeypatch.delenv("DSS_TAPIS_TOKEN", raising=False)
    assert not TapisSettings.from_env().configured
    monkeypatch.setenv("DSS_TAPIS_BASE_URL", "https://public.tapis.io")
    monkeypatch.setenv("DSS_TAPIS_TOKEN", TOKEN)
    assert TapisSettings.from_env().configured


def test_model_comes_only_from_app_args_and_must_be_a_valid_identifier():
    assert model_from_app_args([{"arg": "--model-name Qwen/Qwen3-32B"}, {"arg": "--enable-https"}]) == "Qwen/Qwen3-32B"
    assert model_from_app_args(["--device auto", "--model-name=Qwen/Qwen3.5-0.8B"]) == "Qwen/Qwen3.5-0.8B"
    assert model_from_app_args([{"arg": "--model-name ../evil"}]) is None
    assert model_from_app_args([{"arg": "--model-name"}]) is None and model_from_app_args(None) is None


def test_port_is_taken_only_from_the_anchored_vista_line():
    assert port_from_log(LOG) == 60731
    assert port_from_log("listening on https://0.0.0.0:60731/v1\nhttps://evil.example.com:60731/v1") is None
    assert port_from_log("https://vista.tacc.utexas.edu:80/v1") is None  # below 1024
    assert port_from_log("x https://vista.tacc.utexas.edu:51000 y") == 51000


def test_tail_is_control_stripped_and_redacted():
    tail = redacted_tail(LOG + "Authorization: Bearer abc\n\x07bell", lines=3)
    assert len(tail) == 3 and all("\x1b" not in line and "\x07" not in line for line in tail)
    assert not any("flex-secret-123" in line or "abc" in line for line in tail) and any("[redacted]" in line for line in tail)


def test_discover_reads_a_running_job_through_the_files_api_with_the_token_header_only():
    r, calls = reader(FULL)
    found = r.discover(UUID)
    assert found["status"] == "RUNNING" and found["app"] == "FlexServ-1.4.0" and found["model"] == "Qwen/Qwen3-32B"
    assert found["port"] == 60731 and found["base_url"] == "https://vista.tacc.utexas.edu:60731/v1" and found["log_tail"] is None
    assert [c.method for c in calls] == ["GET"] * 3 and all(c.url.host == "public.tapis.io" for c in calls)
    assert calls[1].url.path.startswith("/v3/files/ops/vista-test-nairr/") and calls[2].url.path.startswith("/v3/files/content/vista-test-nairr/")
    assert all(c.headers["x-tapis-token"] == TOKEN and "authorization" not in c.headers for c in calls)
    assert r.output_names(UUID) == ["tapisjob.out", "tapisjob.err", "flexserv_access_info.txt"]  # the traversal name is dropped
    r.close()


def test_discover_reads_a_finished_job_through_the_jobs_output_routes():
    r, calls = reader({**FULL, f"/v3/jobs/{UUID}": (200, job_record("FINISHED"))})
    found = r.discover(UUID)
    assert found["status"] == "FINISHED" and found["port"] == 60731
    assert calls[1].url.path == f"/v3/jobs/{UUID}/output/list/" and calls[2].url.path.endswith("/output/download/tapisjob.out")


def test_unsafe_exec_system_or_output_dir_is_ignored():
    bad = job_record()
    bad["result"]["execSystemOutputDir"] = "/scratch/../etc"
    r, _ = reader({f"/v3/jobs/{UUID}": (200, bad)})
    found = r.discover(UUID)
    assert found["output_dir"] is None and found["port"] is None and "exec system" in found["log_tail"][0]


def test_discover_stops_early_when_the_job_is_not_running_and_reports_missing_endpoint_lines():
    r, calls = reader({f"/v3/jobs/{UUID}": (200, job_record("QUEUED"))})
    found = r.discover(UUID)
    assert found["status"] == "QUEUED" and found["port"] is None and len(calls) == 1
    r, _ = reader({**FULL, f"/v3/files/content/vista-test-nairr{OUT_DIR}/tapisjob.out": (200, "no endpoint here token=zzz\n" * 3)})
    found = r.discover(UUID)
    assert found["port"] is None and found["log_tail"] and all("zzz" not in line for line in found["log_tail"])
    r, _ = reader({**FULL, f"/v3/files/ops/vista-test-nairr{OUT_DIR}": (200, {"result": [{"name": "other.txt"}]})})
    found = r.discover(UUID)
    assert found["log"] is None and "other.txt" in found["log_tail"][0]


@pytest.mark.parametrize("status,code", [(401, "unauthorized"), (403, "unauthorized"), (404, "not_found"), (500, "http_error"), (302, "http_error")])
def test_errors_carry_a_code_and_never_the_body_or_token(status, code):
    r, calls = reader({f"/v3/jobs/{UUID}": (status, {"message": "body " + TOKEN, "location": "https://evil.example.com"})})
    with pytest.raises(TapisError) as caught:
        r.job(UUID)
    assert caught.value.code == code and TOKEN not in str(caught.value) and "body" not in str(caught.value)
    assert len(calls) == 1  # a redirect is not followed


def test_bad_identifiers_and_oversized_output_are_refused():
    r, _ = reader(FULL)
    for bad in ("not-a-uuid", UUID + "/../x", "", None):
        with pytest.raises(ValueError):
            r.job(bad)
    with pytest.raises(ValueError):
        r.output_text(UUID, "../etc/passwd")
    big, _ = reader({**FULL, f"/v3/jobs/{UUID}/output/download/tapisjob.out": (200, "x" * (1024 * 1024 + 1))})
    with pytest.raises(TapisError, match="size"):
        big.output_text(UUID)


def test_module_is_get_only_and_audited():
    source = (ROOT / "src/scientific_dss_kag/tapis_jobs.py").read_text()
    assert not re.search(r'\.(post|put|delete|patch)\(|"(POST|PUT|DELETE|PATCH)"', source)
    assert check_policy(ROOT)["ok"]


def test_policy_rules_for_tapis(tmp_path):
    def tree(name, files):
        base = tmp_path / name
        for rel, text in files.items():
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_text(text)
        return base
    good = tree("good", {".env.example": "DSS_TAPIS_BASE_URL=https://public.tapis.io\nDSS_TAPIS_TOKEN=\n", ".env": "DSS_TAPIS_TOKEN=real-local-secret\n",
                         "src/pkg/tapis_jobs.py": "import httpx\nc = httpx.Client()\n"})
    result = check_policy(good)
    assert result["ok"] and "real-local-secret" not in str(result)
    bad = tree("bad", {".env.example": "DSS_TAPIS_BASE_URL=https://public.tapis.io.evil.com\nDSS_TAPIS_TOKEN=literal-token\nFLEX_SERVE_TOKEN=abc\n"})
    violations = check_policy(bad)["violations"]
    assert any("Tapis tenant host" in v for v in violations)
    assert any("DSS_TAPIS_TOKEN has a literal value" in v for v in violations) and any("FLEX_SERVE_TOKEN" in v for v in violations)
    assert "literal-token" not in json.dumps(violations)


def test_vista_discover_cli_prints_env_lines_and_never_the_token(monkeypatch, capsys, tmp_path):
    import sys
    from scientific_dss_kag import cli, tapis_jobs
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DSS_TAPIS_BASE_URL", raising=False)
    monkeypatch.delenv("DSS_TAPIS_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "vista-discover", "--job", UUID])
    with pytest.raises(SystemExit) as unconfigured:
        cli.main()
    assert unconfigured.value.code == 1 and "DSS_TAPIS_BASE_URL" in capsys.readouterr().err
    monkeypatch.setenv("DSS_TAPIS_BASE_URL", "https://public.tapis.io")
    monkeypatch.setenv("DSS_TAPIS_TOKEN", TOKEN)
    state = {"responses": FULL}

    class Fake(tapis_jobs.TapisJobs):
        def __init__(self, settings):
            def handler(request):
                status, body = state["responses"].get(request.url.path, (404, {}))
                return httpx.Response(status, json=body) if isinstance(body, dict) else httpx.Response(status, content=body.encode())
            super().__init__(settings, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(tapis_jobs, "TapisJobs", Fake)
    cli.main()
    out = capsys.readouterr().out
    assert "DSS_INFER_BASE_URL=https://vista.tacc.utexas.edu:60731/v1" in out and "DSS_INFER_MODEL=Qwen/Qwen3-32B" in out
    assert TOKEN not in out and "flex-secret-123" not in out
    assert not any(line.startswith("DSS_INFER_API_KEY=") for line in out.splitlines())  # the key is never printed as a value line
    state["responses"] = {**FULL, f"/v3/jobs/{UUID}": (200, job_record("QUEUED"))}
    with pytest.raises(SystemExit) as queued:
        cli.main()
    assert queued.value.code == 2
    state["responses"] = {**FULL, f"/v3/files/content/vista-test-nairr{OUT_DIR}/tapisjob.out": (200, "nothing useful token=zzsecretzz\n")}
    with pytest.raises(SystemExit) as no_port:
        cli.main()
    text = capsys.readouterr()
    assert no_port.value.code == 2 and "[redacted]" in text.out and "zzsecretzz" not in text.out
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "vista-discover", "--job", "nope"])
    with pytest.raises(SystemExit) as bad:
        cli.main()
    assert bad.value.code == 1


def test_access_token_is_read_only_on_request_and_write_env_is_careful(tmp_path, monkeypatch):
    from scientific_dss_kag.tapis_jobs import write_env
    r, calls = reader(FULL)
    assert r.access_token(UUID) == FLEX_TOKEN and calls[-1].url.path.endswith("/flexserv_access_info.txt")
    missing, _ = reader({**FULL, f"/v3/files/ops/vista-test-nairr{OUT_DIR}": (200, {"result": [{"name": "tapisjob.out"}]})})
    assert missing.access_token(UUID) is None
    env = tmp_path / "work" / "vista.env"
    env.parent.mkdir()
    env.write_text("OTHER=keep\nDSS_INFER_MODEL=old\n")
    written = write_env(env, {"DSS_INFER_BASE_URL": "https://vista.tacc.utexas.edu:60731/v1", "DSS_INFER_MODEL": "Qwen/Qwen3-32B", "DSS_INFER_API_KEY": FLEX_TOKEN})
    text = env.read_text()
    assert written == ["DSS_INFER_API_KEY", "DSS_INFER_BASE_URL", "DSS_INFER_MODEL"]
    assert "OTHER=keep" in text and "DSS_INFER_MODEL=old" not in text and text.count("DSS_INFER_MODEL=") == 1 and oct(env.stat().st_mode & 0o777) == "0o600"
    for bad in ({"DSS_TAPIS_TOKEN": "x" * 40}, {"DSS_INFER_MODEL": "has space"}, {"DSS_INFER_API_KEY": "quote'"}, {"DSS_INFER_API_KEY": "new\nline"}):
        with pytest.raises(ValueError):
            write_env(env, bad)
    link = tmp_path / "link.env"
    link.symlink_to(env)
    with pytest.raises(ValueError, match="symlink"):
        write_env(link, {"DSS_INFER_MODEL": "m"})


def test_vista_discover_write_env_stores_the_token_without_printing_it(monkeypatch, capsys, tmp_path):
    import sys
    from scientific_dss_kag import cli, tapis_jobs
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DSS_TAPIS_BASE_URL", "https://public.tapis.io")
    monkeypatch.setenv("DSS_TAPIS_TOKEN", TOKEN)

    class Fake(tapis_jobs.TapisJobs):
        def __init__(self, settings):
            def handler(request):
                status, body = FULL.get(request.url.path, (404, {}))
                return httpx.Response(status, json=body) if isinstance(body, dict) else httpx.Response(status, content=body.encode())
            super().__init__(settings, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(tapis_jobs, "TapisJobs", Fake)
    target = tmp_path / "work" / "vista.env"
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "vista-discover", "--job", UUID, "--write-env", str(target)])
    cli.main()
    out = capsys.readouterr().out
    assert FLEX_TOKEN not in out and TOKEN not in out and "wrote DSS_INFER_API_KEY, DSS_INFER_BASE_URL, DSS_INFER_MODEL" in out
    assert f"DSS_INFER_API_KEY={FLEX_TOKEN}" in target.read_text() and oct(target.stat().st_mode & 0o777) == "0o600"
