"""Deployment files: compose layout, image pinning, and the Tapis registration script (no network, no docker)."""
import importlib.util
import json
import re
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
SECRETS = {
    "DSS_DB_OWNER_PASSWORD": "owner-secret-xyz", "DSS_DB_API_PASSWORD": "api-secret-xyz", "DSS_DB_WORKER_PASSWORD": "worker-secret-xyz",
    "DSS_SEARCH_MODELS_SECRET": "search-secret-xyz", "DSS_TOKEN_KEY": "token-key-xyz", "OPENAI_API_KEY": "tejas-key-xyz",
}


def load_script():
    spec = importlib.util.spec_from_file_location("register_pods", ROOT / "deploy" / "tapis" / "register_pods.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compose():
    return yaml.safe_load((ROOT / "compose.service.yaml").read_text())


def test_compose_files_parse():
    for name in ("compose.service.yaml", "compose.yaml", "compose.vector.yaml"):
        assert yaml.safe_load((ROOT / name).read_text())["services"]


def test_database_and_search_models_have_no_host_port_and_stay_internal():
    services = compose()["services"]
    for name in ("db", "search-models", "migrate", "worker"):
        assert "ports" not in services[name], name
    assert services["db"]["networks"] == ["backend"] and services["search-models"]["networks"] == ["backend"]
    assert compose()["networks"]["backend"]["internal"] is True
    assert services["api"]["ports"] == ["127.0.0.1:${DSS_PORT:-8091}:8000"]
    assert services["search-models"]["mem_limit"] == "6g"
    for name, svc in services.items():
        assert "no-new-privileges:true" in svc["security_opt"], name


def test_images_are_pinned_by_digest():
    assert DIGEST.search(compose()["services"]["db"]["image"])
    assert DIGEST.search(load_script().PGVECTOR_IMAGE)
    assert compose()["services"]["db"]["image"] == load_script().PGVECTOR_IMAGE
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64}$", (ROOT / "Dockerfile.service").read_text(), re.M)


def test_services_use_separate_database_roles():
    services = compose()["services"]
    assert services["api"]["environment"]["DSS_DB_USER"] == "dss_api"
    assert services["worker"]["environment"]["DSS_DB_USER"] == "dss_worker"
    assert "dss_owner" in services["migrate"]["environment"]["DSS_DB_USER"]
    assert "CREATE ROLE dss_api" in (ROOT / "deploy" / "db-init" / "001_roles.sql").read_text()


def test_register_script_defaults_to_dry_run_and_redacts_secrets():
    script = load_script()
    calls = []
    transport = httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json={"result": []}))
    lines = []
    env = {**SECRETS, "TAPIS_TOKEN": "tapis-jwt-xyz"}
    assert script.main(["--owner", "someone"], env=env, transport=transport, out=lines.append) == 0
    text = "\n".join(lines)
    assert calls == []
    for pod_id in ("dsskagdb", "dsskagsearch", "dsskagapi", "dsskagworker"):
        assert pod_id in text
    assert "***" in text
    for secret in [*SECRETS.values(), "tapis-jwt-xyz"]:
        assert secret not in text


def test_register_script_stops_when_an_image_is_not_allowlisted():
    script = load_script()
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"result": ["pgvector/pgvector"]})

    lines = []
    code = script.main(["--owner", "someone", "--apply"], env={**SECRETS, "TAPIS_TOKEN": "tapis-jwt-xyz"},
                       transport=httpx.MockTransport(handler), out=lines.append)
    assert code == 3
    assert seen == [("GET", "/v3/pods/images")]
    text = "\n".join(lines)
    assert "ghcr.io/someone/scientific-dss-kag-service" in text and "tapis-jwt-xyz" not in text


def test_register_script_apply_creates_pods_when_allowlisted():
    script = load_script()
    allowed = ["pgvector/pgvector", "ghcr.io/someone/scientific-dss-kag-service", "ghcr.io/someone/scientific-dss-kag-search-models"]
    created = []

    def handler(request):
        if request.url.path == "/v3/pods/images":
            return httpx.Response(200, json={"result": allowed})
        if request.method == "GET":
            return httpx.Response(404, json={})
        created.append((request.method, request.url.path, json.loads(request.content or b"{}")))
        return httpx.Response(200, json={"result": {}})

    assert script.main(["--owner", "someone", "--apply"], env={**SECRETS, "TAPIS_TOKEN": "t"},
                       transport=httpx.MockTransport(handler), out=lambda _: None) == 0
    pods = [body["pod_id"] for method, path, body in created if path == "/v3/pods"]
    assert pods == ["dsskagdb", "dsskagsearch", "dsskagapi", "dsskagworker"]
    worker = next(body for _, path, body in created if body.get("pod_id") == "dsskagworker")
    assert worker["networking"] == {} and worker["command"] == ["python", "-m", "scientific_dss_kag.worker"]


def test_register_script_apply_requires_token_and_secrets():
    script = load_script()
    transport = httpx.MockTransport(lambda request: (_ for _ in ()).throw(AssertionError("no call expected")))
    assert script.main(["--apply"], env=dict(SECRETS), transport=transport, out=lambda _: None) == 2
    assert script.main(["--apply"], env={"TAPIS_TOKEN": "t"}, transport=transport, out=lambda _: None) == 2


def test_env_example_has_only_placeholders():
    for line in (ROOT / ".env.service.example").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if re.search(r"(PASSWORD|SECRET|TOKEN|KEY)", key) and value:
            assert value.startswith("replace-with-"), key
        assert not re.search(r"eyJ[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}", value), key
