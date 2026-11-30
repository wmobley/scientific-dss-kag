#!/usr/bin/env python3
"""Register the domain evidence service as Tapis Pods (modeled on Subside's tapis/register_pods.py).

Pods (pod ids are lowercase alphanumeric; the URL is https://<pod_id>.pods.<domain>):

    dsskagdb      pgvector PostgreSQL 16 on a Tapis volume
    dsskagsearch  search-models service (embedder + re-scorer), image ghcr.io/<owner>/scientific-dss-kag-search-models
    dsskagapi     query service, public HTTPS, image ghcr.io/<owner>/scientific-dss-kag-service
    dsskagworker  ingestion worker, same image as the query service, no networking

Registration is an external write. THIS SCRIPT DEFAULTS TO A DRY RUN: it prints the request bodies with secrets redacted
and calls nothing. Pass --apply to call Tapis. Before creating anything, --apply checks every image against
GET /v3/pods/images and stops if one is not allowlisted.

The Tapis token comes from the environment (TAPIS_TOKEN) and is never printed. Secrets for the pods come from the
environment too (same names as .env.service.example). They are stored in the pod specs in plain text, visible to the pod
owner; prefer Tapis pod secrets where available.

Usage:
    python deploy/tapis/register_pods.py --owner wmobley                  # dry run (default)
    TAPIS_TOKEN=... python deploy/tapis/register_pods.py --owner wmobley --apply
    python deploy/tapis/register_pods.py --apply --pods db search         # order matters: db, search, api, worker
    python deploy/tapis/register_pods.py --delete --apply --pods worker api   # roll back (volume is kept)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Callable

import httpx

POD_IDS = {"db": "dsskagdb", "search": "dsskagsearch", "api": "dsskagapi", "worker": "dsskagworker"}
ORDER = ["db", "search", "api", "worker"]   # dependencies first; rollback runs the reverse order
VOLUME_ID = "dsskagdbdata"
UPLOAD_VOLUME_ID = "dsskaguploads"
VECTOR_VOLUME_ID = "dsskagvectors"   # per-domain passage-vector caches (DSS_DATA_DIR/vectors); seeded, see deploy/README.md
# MINT's PostgreSQL 16 + PostGIS 3.5 + pgvector image, already on the portals Tapis Pods allowlist (MINT dev pod
# mintdevpostgres). Pinned to MINT's fixed build tag, not `develop`. Not by digest: Tapis matches the allowlist on the
# text before the first ":" and refuses "repo@sha256:..." (2026-11-30). sha-1d23b2c is
# sha256:a6a5582eed4f598eafadfc063e4b3ca2c1eb5a9d33beaaeaea13e334cb90c3e1 (linux/amd64 only). Keep in step with
# compose.service.yaml. Source: modflow-suite/monorepo docker/postgres-pgvector/Dockerfile.
PGVECTOR_IMAGE = "ghcr.io/mintproject/postgres-pgvector:sha-1d23b2c"
# The Tapis Pods template MINT registers this image with.
PGVECTOR_TEMPLATE = "postgres:16postgis3.5"
SECRET_NAME = re.compile(r"(PASSWORD|SECRET|TOKEN|KEY)", re.IGNORECASE)
SERVICE_ENV_KEYS = [
    "DSS_DB_NAME", "DSS_SEARCH_MODELS", "DSS_TOKEN_KEY", "DSS_ALLOW_JOB_SUBMISSION", "OPENAI_BASE_URL", "OPENAI_API_KEY",
    "DSS_GATEWAY_URL", "DSS_GATEWAY_TOKEN", "DSS_LLM_RATE_PER_MINUTE", "DSS_LLM_MAX_CALLS", "DSS_PROJECT_CREATORS",
]
REQUIRED_SECRETS = {
    "db": ["DSS_DB_OWNER_PASSWORD", "DSS_DB_API_PASSWORD", "DSS_DB_WORKER_PASSWORD"],
    "search": ["DSS_SEARCH_MODELS_SECRET"],
    "api": ["DSS_DB_API_PASSWORD", "DSS_SEARCH_MODELS_SECRET", "DSS_TOKEN_KEY"],
    "worker": ["DSS_DB_WORKER_PASSWORD", "DSS_SEARCH_MODELS_SECRET", "DSS_TOKEN_KEY"],
}


def is_secret(name: str) -> bool:
    return bool(SECRET_NAME.search(name))


def redact(spec: dict) -> dict:
    """A copy of a pod body safe to print: every secret-looking environment value replaced."""
    out = json.loads(json.dumps(spec))
    env = out.get("environment_variables") or {}
    for k in env:
        if is_secret(k):
            env[k] = "***"
    return out


def pod_url(pod: str, base_url: str) -> str:
    return f"https://{POD_IDS[pod]}.pods.{base_url.rstrip('/').split('://', 1)[-1]}"


def build_specs(owner: str, tag: str, base_url: str, env: dict[str, str]) -> dict[str, dict]:
    domain = base_url.rstrip("/").split("://", 1)[-1]
    service_image = f"ghcr.io/{owner}/scientific-dss-kag-service:{tag}"
    search_image = f"ghcr.io/{owner}/scientific-dss-kag-search-models:{tag}"
    db_name = env.get("DSS_DB_NAME", "dss_service")
    shared = {k: env[k] for k in SERVICE_ENV_KEYS if env.get(k)}
    shared.update({
        "DSS_SERVICE_MODE": "1",
        "DSS_DB_HOST": f"{POD_IDS['db']}.pods.{domain}",
        # Pods reach a PostgreSQL pod through the Tapis TLS/SNI tunnel on 443 (as MINT's Hasura does), not 5432.
        "DSS_DB_PORT": "443",
        "DSS_DB_NAME": db_name,
        "DSS_DB_SSLMODE": "require",
        "DSS_SEARCH_MODELS": env.get("DSS_SEARCH_MODELS", "remote"),
        "DSS_SEARCH_MODELS_URL": pod_url("search", base_url),
        "DSS_SEARCH_MODELS_SECRET": env.get("DSS_SEARCH_MODELS_SECRET", ""),
        "DSS_TAPIS_BASE_URL": base_url.rstrip("/"),
        "DSS_UPLOAD_DIR": "/data/uploads",
        "DSS_DATA_DIR": "/data",
    })
    shared.setdefault("DSS_ALLOW_JOB_SUBMISSION", "0")
    uploads = {"/data/uploads": {"type": "tapisvolume", "source_id": UPLOAD_VOLUME_ID, "sub_path": ""},
               "/data/vectors": {"type": "tapisvolume", "source_id": VECTOR_VOLUME_ID, "sub_path": ""}}
    return {
        "db": {
            "pod_id": POD_IDS["db"],
            "image": PGVECTOR_IMAGE,
            "template": PGVECTOR_TEMPLATE,
            "description": "Domain evidence service database (PostgreSQL 16 + pgvector)",
            # Tapis exposes a pod's port only through a networking entry; the postgres protocol is reached over TLS at
            # <pod_id>.pods.<domain>. Whether a pod can be made unreachable from outside is NOT confirmed (see README).
            "networking": {"default": {"protocol": "postgres", "port": 5432}},
            "environment_variables": {
                "POSTGRES_USER": env.get("DSS_DB_OWNER", "dss_owner"),
                "POSTGRES_DB": db_name,
                "POSTGRES_PASSWORD": env.get("DSS_DB_OWNER_PASSWORD", ""),
                "DSS_DB_API_PASSWORD": env.get("DSS_DB_API_PASSWORD", ""),
                "DSS_DB_WORKER_PASSWORD": env.get("DSS_DB_WORKER_PASSWORD", ""),
                "PGDATA": "/var/lib/postgresql/data/pgdata",
            },
            "volume_mounts": {"/var/lib/postgresql/data": {"type": "tapisvolume", "source_id": VOLUME_ID, "sub_path": ""}},
            "resources": {"cpu_request": 250, "cpu_limit": 1000, "mem_request": 512, "mem_limit": 1024},
            "time_to_stop_default": -1,
        },
        "search": {
            "pod_id": POD_IDS["search"],
            "image": search_image,
            "description": "Domain evidence service search models (small embedder, re-scorer); internal use only",
            "networking": {"default": {"protocol": "http", "port": 8000}},
            "environment_variables": {"DSS_SEARCH_MODELS_SECRET": env.get("DSS_SEARCH_MODELS_SECRET", "")},
            "resources": {"cpu_request": 1000, "cpu_limit": 4000, "mem_request": 4096, "mem_limit": 6144},
            "time_to_stop_default": -1,
        },
        "api": {
            "pod_id": POD_IDS["api"],
            "image": service_image,
            "description": "Domain evidence service query API (FastAPI)",
            # Tapis's pod login: any portals user signs in through TACC; Tapis forwards the user's token to the service, which
            # verifies it and grants access from project membership. /health stays open for checks.
            "networking": {"default": {"protocol": "http", "port": 8000, "tapis_auth": True, "tapis_auth_allowed_users": ["*"],
                                       "tapis_auth_response_headers": {"X-Tapis-Token": "<<token>>"},
                                       "tapis_auth_return_path": "/", "tapis_auth_excluded_paths": ["/health"]}},
            "environment_variables": {**shared, "DSS_DB_USER": "dss_api", "DSS_DB_PASSWORD": env.get("DSS_DB_API_PASSWORD", "")},
            "volume_mounts": uploads,
            # Each domain's vector cache is held in memory: a ~15,500-passage domain loads above 1 GB and settles near
            # 800 MB (measured locally 2026-11-30), so 1 GB was killed for running out of memory.
            "resources": {"cpu_request": 500, "cpu_limit": 2000, "mem_request": 1024, "mem_limit": 3072},
            "time_to_stop_default": -1,
        },
        "worker": {
            "pod_id": POD_IDS["worker"],
            "image": service_image,
            "description": "Domain evidence service ingestion worker",
            "command": ["python", "-m", "scientific_dss_kag.worker"],
            "networking": {},
            "environment_variables": {**shared, "DSS_DB_USER": "dss_worker", "DSS_DB_PASSWORD": env.get("DSS_DB_WORKER_PASSWORD", "")},
            "volume_mounts": uploads,
            "resources": {"cpu_request": 500, "cpu_limit": 2000, "mem_request": 1024, "mem_limit": 2048},
            "time_to_stop_default": -1,
        },
    }


class TapisClient:
    """The few Tapis Pods REST calls used here. The transport is injectable so tests never touch the network."""

    def __init__(self, base_url: str, token: str, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(base_url=base_url.rstrip("/"), headers={"X-Tapis-Token": token}, transport=transport, timeout=30)

    def request(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        return self._http.request(method, path, json=body)

    def allowed_images(self) -> list[str]:
        resp = self.request("GET", "/v3/pods/images")
        resp.raise_for_status()
        result = resp.json().get("result", [])
        return [i if isinstance(i, str) else str(i.get("image") or i.get("name") or "") for i in result]


def image_repository(image: str) -> str:
    """ghcr.io/owner/name:tag or repo@sha256:... -> ghcr.io/owner/name (what an allowlist entry names)."""
    return re.split(r"[@:](?=[^/]*$)", image, maxsplit=1)[0]


def check_allowlist(client: TapisClient, specs: dict[str, dict], selected: list[str]) -> list[str]:
    allowed = client.allowed_images()
    missing = []
    for pod in selected:
        repo = image_repository(specs[pod]["image"])
        if not any(a == repo or a == specs[pod]["image"] or a.rstrip("*") and repo.startswith(a.rstrip("*")) and a.endswith("*") for a in allowed):
            missing.append(repo)
    return sorted(set(missing))


def ensure_volume(client: TapisClient, volume_id: str, description: str, size_limit_mb: int, out: Callable[[str], None]) -> None:
    if client.request("GET", f"/v3/pods/volumes/{volume_id}").status_code == 200:
        out(f"  [volume] {volume_id} already exists")
        return
    resp = client.request("POST", "/v3/pods/volumes", {"volume_id": volume_id, "description": description, "size_limit": size_limit_mb})
    resp.raise_for_status()
    out(f"  [volume] {volume_id} creation requested")


class TapisRequestError(RuntimeError):
    """A Tapis call failed; the message is Tapis's own, with every secret value from the spec replaced by ***."""


def _checked(resp: httpx.Response, spec: dict) -> httpx.Response:
    if resp.status_code < 400:
        return resp
    try:
        message = resp.json().get("message", "")
    except ValueError:
        message = resp.text[:300]
    message = str(message)
    for key, value in (spec.get("environment_variables") or {}).items():
        if value and is_secret(key):
            message = message.replace(value, "***")
    raise TapisRequestError(f"{resp.request.method} {resp.request.url.path} -> {resp.status_code}: {message[:500]}")


def upsert_pod(client: TapisClient, spec: dict, out: Callable[[str], None]) -> None:
    pid = spec["pod_id"]
    if client.request("GET", f"/v3/pods/{pid}").status_code == 200:
        out(f"  [{pid}] updating")
        _checked(client.request("PUT", f"/v3/pods/{pid}", {k: v for k, v in spec.items() if k != "pod_id"}), spec)
    else:
        out(f"  [{pid}] creating")
        _checked(client.request("POST", "/v3/pods", spec), spec)


def main(argv=None, env: dict[str, str] | None = None, transport: httpx.BaseTransport | None = None, out: Callable[[str], None] = print) -> int:
    env = dict(os.environ if env is None else env)
    p = argparse.ArgumentParser(description="Register the domain evidence service as Tapis Pods (dry run unless --apply).")
    p.add_argument("--base-url", default=env.get("TAPIS_BASE_URL", "https://portals.tapis.io"))
    p.add_argument("--owner", default=env.get("GHCR_OWNER", "wmobley"), help="GHCR owner for ghcr.io/<owner>/scientific-dss-kag-*")
    p.add_argument("--image-tag", default="latest")
    p.add_argument("--pods", nargs="+", choices=ORDER, default=ORDER)
    p.add_argument("--apply", action="store_true", help="Call Tapis. Without it nothing is sent (dry run).")
    p.add_argument("--dry-run", action="store_true", help="The default; accepted for clarity.")
    p.add_argument("--delete", action="store_true", help="With --apply: delete the selected pods, reverse order. Volumes are kept.")
    args = p.parse_args(argv)

    selected = [pod for pod in ORDER if pod in args.pods]
    specs = build_specs(args.owner, args.image_tag, args.base_url, env)
    apply = args.apply and not args.dry_run

    if not apply:
        out("DRY RUN: nothing is sent to Tapis. Secrets are redacted.")
        for pod in (reversed(selected) if args.delete else selected):
            if args.delete:
                out(f"DELETE /v3/pods/{POD_IDS[pod]}   (volumes {VOLUME_ID}, {UPLOAD_VOLUME_ID}, {VECTOR_VOLUME_ID} are kept)")
            else:
                out(f"--- {POD_IDS[pod]} ---\n" + json.dumps(redact(specs[pod]), indent=2))
        if not args.delete:
            out(f"Volumes that --apply would ensure: {VOLUME_ID} (database), {UPLOAD_VOLUME_ID} (uploads), {VECTOR_VOLUME_ID} (vector caches)")
            out("Would first check these images against GET /v3/pods/images: " + ", ".join(sorted({image_repository(specs[s]['image']) for s in selected})))
        return 0

    token = env.get("TAPIS_TOKEN", "")
    if not token:
        out("TAPIS_TOKEN is not set; export a Tapis token for the portals tenant. Nothing was sent.")
        return 2
    if not args.delete:
        missing_secrets = sorted({n for pod in selected for n in REQUIRED_SECRETS[pod] if not env.get(n)})
        if missing_secrets:
            out("Missing required secrets in the environment: " + ", ".join(missing_secrets) + ". Nothing was sent.")
            return 2
    client = TapisClient(args.base_url, token, transport)
    if args.delete:
        for pod in reversed(selected):
            resp = client.request("DELETE", f"/v3/pods/{POD_IDS[pod]}")
            out(f"  [{POD_IDS[pod]}] delete requested (HTTP {resp.status_code}); volumes kept")
        return 0

    missing = check_allowlist(client, specs, selected)
    if missing:
        out("These images are not on the Tapis Pods image allowlist (GET /v3/pods/images). Ask a TACC administrator to approve them, "
            "see deploy/README.md. Nothing was created:\n  " + "\n  ".join(missing))
        return 3
    if "db" in selected:
        ensure_volume(client, VOLUME_ID, "Domain evidence service database", 20480, out)
    if "api" in selected or "worker" in selected:
        ensure_volume(client, UPLOAD_VOLUME_ID, "Domain evidence service uploaded papers", 10240, out)
        ensure_volume(client, VECTOR_VOLUME_ID, "Domain evidence service passage-vector caches (ids, hashes, numbers)", 10240, out)
    for pod in selected:
        try:
            upsert_pod(client, specs[pod], out)
        except TapisRequestError as exc:
            out(f"  [{specs[pod]['pod_id']}] FAILED: {exc}")
            out("  A 502 can mean the pod was still created; check GET /v3/pods/<pod_id> before retrying.")
            return 4
    out("Done. Run the migration next (see deploy/README.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
