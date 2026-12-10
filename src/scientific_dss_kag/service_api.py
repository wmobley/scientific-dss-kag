"""The deployed query service (docs/design/2026-11-22-domain-evidence-service.md). Runs when DSS_SERVICE_MODE=1; the local
single-domain testbed in api.py is unchanged.

Every route except /health and the static interface requires sign-in (auth.py); every domain-scoped route resolves the
domain's project server-side and checks membership (404 for non-members). Model calls go through `ServiceModels` so the
search models (Vista job, search-models pod or in-process) and the answer model (Tejas) are injected. Usage caps are checked
before any model call and fail closed. Logs never contain question, passage, answer or token text.
"""
import contextlib
import dataclasses
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from importlib.resources import files
from urllib.parse import urlsplit
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import __version__
from . import gate
from .auth import authenticator_from_env, make_dependencies
from .domain import use_repository
from .repository import DomainCache, StoreRepository
from .store import ID_PATTERN, NotFound, StoreError, new_id, store_from_env

log = logging.getLogger("scientific_dss_kag.service")

PLAIN_CONFIG = "vector-vista-xrerank64-cap1"
IN_DEPTH_CONFIG = "extended-vista-xrerank64-cap1"
MAX_JSON_BYTES = 64 * 1024
PDF_MAGIC = b"%PDF-"

# The interface (ui/, built into static/app) is served under this prefix, which no API route may start with
# (tests/test_service_api.py checks). Bundles are fingerprinted, so they may be cached for a year; pages never are.
PAGE_PREFIX = "/app"
ASSET_NAME = re.compile(r"[A-Za-z0-9._-]{1,200}")
ASSET_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
               ".otf": "font/otf", ".ttf": "font/ttf", ".woff": "font/woff", ".woff2": "font/woff2", ".map": "application/json", ".txt": "text/plain"}
CONTENT_SECURITY_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                           "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
MISSING_INTERFACE_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Domain Evidence</title></head>
<body style="font-family: system-ui, sans-serif; max-width: 40em; margin: 4em auto; line-height: 1.5">
<h1>Interface not built</h1>
<p>The API is running, but the interface has not been built in this checkout. Run <code>npm ci &amp;&amp; npm run build</code>
in <code>ui/</code>, then reload. The container image always ships the built interface.</p></body></html>"""


def _int_env(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Limits:
    """Daily model-call caps (Tejas calls; an in-depth question counts as 2). Checked before the call, fail closed."""
    user_daily: int = field(default_factory=lambda: _int_env("DSS_CAP_USER_DAILY", 200))
    project_daily: int = field(default_factory=lambda: _int_env("DSS_CAP_PROJECT_DAILY", 2000))
    in_depth_user_daily: int = field(default_factory=lambda: _int_env("DSS_CAP_IN_DEPTH_USER_DAILY", 40))
    explore_user_daily: int = field(default_factory=lambda: _int_env("DSS_CAP_EXPLORE_USER_DAILY", 140))  # explorer calls; set before production
    search_user_daily: int = field(default_factory=lambda: _int_env("DSS_CAP_SEARCH_USER_DAILY", 500))  # /search; no chat call
    upload_bytes: int = field(default_factory=lambda: _int_env("DSS_UPLOAD_MAX_BYTES", 50 * 1024 * 1024))
    uploads_per_domain: int = field(default_factory=lambda: _int_env("DSS_UPLOADS_PER_DOMAIN", 400))


@dataclass
class ServiceModels:
    """The model calls a question needs. answer_chat(messages, max_tokens, timeout) -> reply with content/finish_reason/
    model/usage (answers, and the extended search's paper judging and follow-ups); embedder: an object with
    embedding_scores(query, evidence, corpus_hash) (the `vista` backend interface); rerank(query, documents, top_n) ->
    [(index, score)]; answer_model: a label for results; transport_error: the exception class a failed call raises."""
    answer_chat: object
    embedder: object
    rerank: object
    answer_model: str
    transport_error: type = Exception
    embedder_for: object = None  # callable(domain_id) -> embedder with a vector cache of that domain only

    def embedder_of(self, domain_id):
        return self.embedder_for(domain_id) if self.embedder_for else self.embedder


def models_from_env():
    """Search models from search_models.py (DSS_SEARCH_MODELS=vista|remote|local); answers from Tejas through the gateway."""
    from .inference import VistaEmbeddings
    from .search_models import search_models_from_env  # imported lazily: the testbed never needs it
    from .tejas_chat import tejas_chat_from_env
    vista_client = None
    if (os.environ.get("DSS_SEARCH_MODELS") or "").strip().lower() == "vista":
        from .inference import InferenceClient
        from .settings import InferenceSettings
        vista_client = InferenceClient(InferenceSettings.from_env(), attempt_budget=600)
    search = search_models_from_env(vista_client=vista_client)
    chat, model, error = tejas_chat_from_env()
    return ServiceModels(answer_chat=chat, embedder=None, rerank=search.rerank, answer_model=model, transport_error=error,
                         embedder_for=domain_embedder_factory(search))


def vector_cache_root():
    """DSS_DATA_DIR/vectors/domains: one folder per domain holds its passage and query vectors (ids, hashes, numbers)."""
    return Path(os.environ.get("DSS_DATA_DIR", "") or "data") / "vectors" / "domains"


def ensure_vector_dir(domain_id):
    """Create a domain's vector-cache folder as the service's own user, so seeded vectors can be uploaded into it (the
    Tapis volume upload cannot create folders) and the service can still write its query vectors there."""
    if not ID_PATTERN.fullmatch(domain_id or ""):
        raise ValueError("invalid domain id")
    try:
        (vector_cache_root() / domain_id).mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # a read-only or missing data volume must not stop the service
        log.warning("vector folder for a domain not created: %s", type(exc).__name__)


def domain_embedder_factory(search):
    """VistaEmbeddings over any client with embed() and settings.embedding_model, with one vector cache per domain (ids, hashes
    and numbers only) under DSS_DATA_DIR/vectors/domains/<domain id>, so no project's vectors are read for another's search."""
    from .inference import VistaEmbeddings
    base = vector_cache_root()
    cache, lock = {}, threading.Lock()

    def embedder_for(domain_id):
        if not ID_PATTERN.fullmatch(domain_id or ""):
            raise ValueError("invalid domain id")
        with lock:  # one instance per domain, even when two requests ask for a new domain at once
            if domain_id not in cache:
                cache[domain_id] = VistaEmbeddings(search, cache_dir=base / domain_id)
            return cache[domain_id]
    return embedder_for


class AskRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    mode: Literal["plain", "in_depth"] = "plain"
    k: int = Field(default=8, ge=1, le=12)


class SearchRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    k: int = Field(default=10, ge=1, le=20)


class ProjectRequest(BaseModel):
    id: str = Field(pattern=ID_PATTERN.pattern, max_length=60)
    title: str = Field(min_length=1, max_length=200)


class MemberRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    role: Literal["admin", "reviewer", "member"] = "member"


class DomainRequest(BaseModel):
    project_id: str = Field(pattern=ID_PATTERN.pattern, max_length=60)
    id: str = Field(pattern=ID_PATTERN.pattern, max_length=60)
    title: str = Field(min_length=1, max_length=200)
    layers: list[str] = Field(default_factory=list, max_length=5)


class JobRequest(BaseModel):
    kind: Literal["process", "check", "benchmark"]


class Reference(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=500)
    doi: str | None = Field(default=None, max_length=200)
    year: int | None = Field(default=None, ge=1800, le=2100)


class ReferencesRequest(BaseModel):
    review_upload: str | None = Field(default=None, pattern=r"up-[0-9a-f]{12}")
    references: list[Reference] = Field(default_factory=list, max_length=1000)


class ReviewRequest(BaseModel):
    decision: Literal["accept", "edit", "reject"]
    edited_case: dict | None = None
    note: str | None = Field(default=None, max_length=1000)


class HumanQuestionRequest(BaseModel):
    id: str = Field(pattern=r"[A-Za-z0-9_.-]{1,80}")
    query: str = Field(min_length=3, max_length=2000)
    rubric: str = Field(min_length=3, max_length=4000)
    expected_sources: list[str] = Field(default_factory=list, max_length=20)


def create_service_app(store=None, authenticator=None, models=None, upload_dir=None, limits=None, cache=None, project_creators=None, app_dir=None):
    store = store if store is not None else store_from_env()
    authenticator = authenticator or authenticator_from_env()
    limits = limits or Limits()
    cache = cache or DomainCache(store, size=_int_env("DSS_DOMAIN_CACHE", 4))
    upload_dir = Path(upload_dir or os.environ.get("DSS_UPLOAD_DIR", "") or "data/uploads")
    creators = set(project_creators if project_creators is not None else filter(None, os.environ.get("DSS_PROJECT_CREATORS", "").split(",")))
    holder = {"models": models}
    current_user, member_of, project_role = make_dependencies(authenticator, store)

    def get_models():
        if holder["models"] is None:
            try:
                holder["models"] = models_from_env()
            except (ImportError, ValueError, RuntimeError):
                raise HTTPException(503, {"code": "models_unavailable", "message": "The search and answer models are not configured."}) from None
        return holder["models"]

    @contextlib.asynccontextmanager
    async def lifespan(app):
        try:
            domain_ids = store.domain_ids()
        except Exception as exc:  # the database may still be starting; folders are also made when a domain is created
            log.warning("vector folders not prepared: %s", type(exc).__name__)
            domain_ids = []
        for domain_id in domain_ids:
            ensure_vector_dir(domain_id)
        yield

    app = FastAPI(title="Scientific DSS domain evidence service", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def guard(request, call_next):
        if _cross_site_write(request):
            # Behind Tapis's pod login the browser carries a session cookie, so a page on another site could make it send
            # a write. Browsers mark such requests (Origin, Sec-Fetch-Site); scripts that send neither are unaffected.
            return JSONResponse({"detail": {"code": "cross_site", "message": "Cross-site requests are not accepted."}}, status_code=403)
        is_upload = request.method == "POST" and request.url.path.endswith("/uploads")
        limit = limits.upload_bytes if is_upload else MAX_JSON_BYTES
        length = request.headers.get("content-length")
        if length and (not length.isdigit() or int(length) > limit):
            return JSONResponse({"detail": {"code": "too_large", "message": "Request too large."}}, status_code=413)
        chunks, total = [], 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                return JSONResponse({"detail": {"code": "too_large", "message": "Request too large."}}, status_code=413)
            chunks.append(chunk)
        request._body = b"".join(chunks)
        started = time.monotonic()
        response = await call_next(request)
        principal = getattr(request.state, "principal", None)
        log.info("request path=%s status=%s user=%s ms=%d", request.scope.get("route").path if request.scope.get("route") else "-",
                 response.status_code, principal.username if principal else "-", int((time.monotonic() - started) * 1000))
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Cache-Control", "no-store")  # the fingerprinted interface bundles set their own
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        return response

    @app.exception_handler(NotFound)
    async def not_found(request, exc):
        return JSONResponse({"detail": {"code": "not_found", "message": "Not found."}}, status_code=404)

    @app.exception_handler(StoreError)
    async def store_error(request, exc):
        return JSONResponse({"detail": {"code": "invalid", "message": str(exc)}}, status_code=422)

    # ---- public ----
    @app.get("/health")
    def health():
        return {"status": "ok", "version": __version__, "service": True}

    # ---- the interface: a React application built into static/app, served under /app (docs/design/2026-12-01-react-interface.md) ----
    pages = Path(app_dir) if app_dir is not None else files("scientific_dss_kag").joinpath("static/app")

    def page():
        index = pages.joinpath("index.html")
        if not index.is_file():  # a source checkout without `npm run build`; the image build asserts the file exists
            return HTMLResponse(MISSING_INTERFACE_PAGE, headers={"Cache-Control": "no-store"})
        return HTMLResponse(index.read_text(), headers={"Cache-Control": "no-store"})

    @app.get("/", include_in_schema=False)
    def index():
        return RedirectResponse(url=PAGE_PREFIX + "/", status_code=307)

    @app.api_route(PAGE_PREFIX, methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route(PAGE_PREFIX + "/", methods=["GET", "HEAD"], include_in_schema=False)
    def app_index():
        return page()

    @app.api_route(PAGE_PREFIX + "/assets/{name}", methods=["GET", "HEAD"], include_in_schema=False)
    def app_asset(name: str):
        # Fingerprinted bundles: a name check instead of a filesystem join with user input, then a year-long cache.
        if not ASSET_NAME.fullmatch(name) or not pages.joinpath("assets", name).is_file():
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        return Response(pages.joinpath("assets", name).read_bytes(), media_type=ASSET_TYPES.get(Path(name).suffix, "application/octet-stream"),
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})

    @app.api_route(PAGE_PREFIX + "/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def app_page(path: str):
        # Every other address under /app is a page route of the interface (its router reads the address), except the icon.
        if path == "favicon.svg" and pages.joinpath(path).is_file():
            return Response(pages.joinpath(path).read_bytes(), media_type="image/svg+xml")
        return page()

    @app.api_route("/oauth2/callback", methods=["GET", "HEAD"], include_in_schema=False)
    def oauth2_callback():
        # Tapis returns here after sign-in with the token in the URL fragment; the interface reads it before it renders.
        return page()

    @app.get("/auth-config", include_in_schema=False)
    def auth_config():
        """What the page needs to send people to TACC sign-in. Public by design: a client id is not a secret."""
        base = "https://portals.tapis.io"  # the only sign-in tenant auth.TapisTokenVerifier accepts
        return {"client_id": os.environ.get("DSS_OAUTH_CLIENT_ID", "").strip() or DEFAULT_OAUTH_CLIENT_ID,
                "authorize_url": base + "/v3/oauth2/authorize", "logout_url": base + "/v3/oauth2/logout"}

    # ---- the signed-in user ----
    @app.get("/me")
    def me(user=Depends(current_user)):
        projects = store.memberships(user.username)
        can_create = user.username in creators
        # Anyone with a TACC account can sign in through Tapis; access to anything comes from project membership, which a
        # project admin grants by username. Without it the interface shows "no access yet" instead of the app.
        return {"username": user.username, "projects": projects, "can_create_projects": can_create, "has_access": bool(projects) or can_create}

    @app.get("/domains")
    def my_domains(user=Depends(current_user)):
        out = []
        for project_id, role in sorted(store.memberships(user.username).items()):
            for d in store.project_domains(project_id):
                if d["status"] != "published" and role == "member":
                    continue  # members see published domains; reviewers and admins also see work in progress
                runs = store.benchmark_runs(project_id, d["id"])
                card = gate.scorecard(runs[-1], store.domain_questions(project_id, d["id"]), _coverage(project_id, d["id"])) if runs else None
                out.append({"id": d["id"], "project_id": project_id, "title": d["title"], "status": d["status"], "role": role,
                            "published_at": d["published_at"], "scorecard": card})
        return {"domains": out}

    # ---- projects ----
    @app.post("/projects", status_code=201)
    def create_project(body: ProjectRequest, user=Depends(current_user)):
        if user.username not in creators:
            raise HTTPException(403, {"code": "not_allowed", "message": "Ask a service administrator to create projects."})
        return store.create_project(body.id, body.title, user.username)

    @app.get("/projects/{project_id}/members")
    def list_members(scope=Depends(project_role("member"))):
        return {"members": [{"username": m["username"], "role": m["role"]} for m in store.members(scope["project_id"])]}

    @app.post("/projects/{project_id}/members")
    def set_member(body: MemberRequest, scope=Depends(project_role("admin"))):
        store.set_member(scope["project_id"], body.username, body.role, scope["principal"].username)
        cache.drop_project(scope["project_id"])
        return {"username": body.username, "role": body.role}

    @app.delete("/projects/{project_id}/members/{username}")
    def remove_member(username: str, scope=Depends(project_role("admin"))):
        store.remove_member(scope["project_id"], username, scope["principal"].username)
        cache.drop_project(scope["project_id"])
        store.delete_user_token(username) if not store.memberships(username) else None  # no projects left: drop stored credentials
        return {"removed": username}

    # ---- domains ----
    @app.post("/domains", status_code=201)
    def create_domain(body: DomainRequest, user=Depends(current_user)):
        if store.role(body.project_id, user.username) != "admin":
            raise HTTPException(404, {"code": "not_found", "message": "No such project."})
        for layer in body.layers:
            if not store.layer_visible(layer, body.project_id):
                raise HTTPException(422, {"code": "invalid_layer", "message": "A layer is not available to this project."})
        record = store.create_domain(body.project_id, body.id, body.title, user.username)
        ensure_vector_dir(body.id)
        store.put_document(body.project_id, body.id, "domain.json", {"name": body.id, "title": body.title, "layers": body.layers})
        for filename, empty in (("corpus.json", {"synthetic": False, "sources": [], "evidence": []}), ("catalog.json", {"models": [], "variables": []}),
                                ("pathway.json", {}), ("crosswalk.json", {"entries": []})):
            store.put_document(body.project_id, body.id, filename, empty)
        return record

    @app.get("/domains/{domain_id}")
    def domain_detail(scope=Depends(member_of("member"))):
        project_id, domain_id = scope["project_id"], scope["domain_id"]
        record = store.domain(project_id, domain_id)
        runs = store.benchmark_runs(project_id, domain_id)
        questions = store.domain_questions(project_id, domain_id)
        return {**record, "role": scope["role"], "coverage": _coverage(project_id, domain_id),
                "scorecard": gate.scorecard(runs[-1], questions, _coverage(project_id, domain_id)) if runs else None}

    @app.get("/domains/{domain_id}/sources")
    def domain_sources(scope=Depends(member_of("member"))):
        corpus = store.document(scope["project_id"], scope["domain_id"], "corpus.json") or {}
        return {"sources": [{k: s.get(k) for k in ("id", "title", "authors", "year", "venue", "doi")} for s in corpus.get("sources", [])]}

    @app.get("/domains/{domain_id}/passages/{evidence_id}")
    def passage(evidence_id: str, scope=Depends(member_of("member"))):
        retriever = _retriever(scope)
        e = retriever._by_id.get(evidence_id)
        if e is None:
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        source = retriever._all_sources.get(e.source_id, {})
        return {"id": e.id, "source_id": e.source_id, "title": source.get("title"), "passage": e.passage}

    # ---- uploads ----
    @app.post("/domains/{domain_id}/uploads", status_code=201)
    async def upload(request: Request, filename: str = "paper.pdf", reference_key: str | None = None, scope=Depends(member_of("member", drafts=True))):
        body = await request.body()
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/pdf" or not body.startswith(PDF_MAGIC):
            raise HTTPException(415, {"code": "not_pdf", "message": "Upload a PDF file (Content-Type: application/pdf)."})
        project_id, domain_id = scope["project_id"], scope["domain_id"]
        if len(store.domain_uploads(project_id, domain_id)) >= limits.uploads_per_domain:
            raise HTTPException(429, {"code": "quota", "message": "This domain has reached its upload quota."})
        upload_id = new_id("up")
        target = upload_dir / project_id / domain_id
        target.mkdir(parents=True, exist_ok=True, mode=0o700)
        record = {"id": upload_id, "sha256": hashlib.sha256(body).hexdigest(), "filename": Path(filename).name[:200] or "paper.pdf",
                  "bytes": len(body), "reference_key": (reference_key or None) and reference_key[:200], "uploaded_by": scope["principal"].username}
        store.put_upload(project_id, domain_id, record)
        path = target / f"{upload_id}.pdf"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
        store.audit(project_id, scope["principal"].username, "upload", {"domain": domain_id, "upload": upload_id, "bytes": len(body)})
        return {"id": upload_id, "sha256": record["sha256"], "bytes": len(body)}

    @app.get("/domains/{domain_id}/uploads")
    def uploads(scope=Depends(member_of("member", drafts=True))):
        return {"uploads": store.domain_uploads(scope["project_id"], scope["domain_id"]), "coverage": _coverage(scope["project_id"], scope["domain_id"])}

    # ---- pipeline jobs ----
    @app.post("/domains/{domain_id}/jobs", status_code=202)
    def start_job(body: JobRequest, scope=Depends(member_of("admin"))):
        return store.create_job(scope["project_id"], scope["domain_id"], body.kind, {}, scope["principal"].username)

    @app.get("/domains/{domain_id}/jobs")
    def jobs(scope=Depends(member_of("reviewer"))):
        return {"jobs": store.domain_jobs(scope["project_id"], scope["domain_id"])}

    @app.post("/domains/{domain_id}/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, scope=Depends(member_of("admin"))):
        job = store.job(scope["project_id"], job_id)
        if job is None or job["domain_id"] != scope["domain_id"]:
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        if job["state"] in ("queued", "running", "waiting"):
            store.update_job(job_id, state="cancelled")
            store.audit(scope["project_id"], scope["principal"].username, "job.cancel", {"job": job_id})
        return store.job(scope["project_id"], job_id)

    @app.post("/domains/{domain_id}/jobs/{job_id}/retry", status_code=202)
    def retry_job(job_id: str, scope=Depends(member_of("admin"))):
        """Re-queue a failed or cancelled job; finished steps are skipped when it runs again."""
        job = store.job(scope["project_id"], job_id)
        if job is None or job["domain_id"] != scope["domain_id"]:
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        retryable = ["failed", "cancelled"] + (["running", "waiting"] if _stale(job) else [])  # a worker that died left it running
        if not any(store.update_job(job_id, state="queued", expected_state=s) for s in retryable):
            raise HTTPException(409, {"code": "not_retryable", "message": "Only a failed, cancelled or stalled job can be retried."})
        store.audit(scope["project_id"], scope["principal"].username, "job.retry", {"job": job_id})
        return store.job(scope["project_id"], job_id)

    @app.put("/domains/{domain_id}/references")
    def set_references(body: ReferencesRequest, scope=Depends(member_of("admin"))):
        """The base review (an upload id) and its reference list, which the match_references step checks uploads against."""
        project_id, domain_id = scope["project_id"], scope["domain_id"]
        if body.review_upload and body.review_upload not in {u["id"] for u in store.domain_uploads(project_id, domain_id)}:
            raise HTTPException(422, {"code": "unknown_upload", "message": "The review must be one of this domain's uploads."})
        document = store.document(project_id, domain_id, "domain.json") or {}
        document.update({"review_upload": body.review_upload, "references": [r.model_dump(exclude_none=True) for r in body.references]})
        store.put_document(project_id, domain_id, "domain.json", document)
        store.audit(project_id, scope["principal"].username, "domain.references", {"domain": domain_id, "references": len(body.references)})
        return {"review_upload": body.review_upload, "references": len(body.references)}

    # ---- question review ----
    @app.get("/domains/{domain_id}/questions")
    def questions(scope=Depends(member_of("reviewer"))):
        project_id, domain_id = scope["project_id"], scope["domain_id"]
        qs = store.domain_questions(project_id, domain_id)
        reviews = store.question_reviews(project_id, domain_id)
        merged = gate.merge_reviews(qs, reviews)
        mine = {r["question_id"]: r["decision"] for r in reviews if r["reviewer"] == scope["principal"].username}
        status = {c["id"]: "accepted" for c in merged["accepted"]}
        agreed = {c["id"]: {k: c.get(k) for k in gate.EDITABLE_FIELDS} for c in merged["accepted"]}  # the accepted wording, edits applied
        status.update({i: "pending" for i in merged["pending"]})
        status.update({i: "rejected" for i in merged["rejected"]})
        status.update({d["id"]: "disagreement" for d in merged["disagreements"]})
        counts = {}
        for r in reviews:
            if not r["reviewer"].startswith(gate.SETTLED_PREFIX):
                counts[r["question_id"]] = counts.get(r["question_id"], 0) + 1
        return {"questions": [{"id": q["id"], "question_set": q["question_set"], "origin": q["origin"], "case": q["case"], "check": q["check"],
                               "my_decision": mine.get(q["id"]), "status": status.get(q["id"], "pending"), "reviews": counts.get(q["id"], 0),
                               "agreed": agreed.get(q["id"])} for q in qs],
                "required_reviewers": gate.required_reviewers(),
                "accepted": len(merged["accepted"]), "pending": merged["pending"], "rejected": merged["rejected"], "disagreements": merged["disagreements"]}

    @app.post("/domains/{domain_id}/questions/{question_id}/review")
    def review(question_id: str, body: ReviewRequest, scope=Depends(member_of("reviewer"))):
        store.record_review(scope["project_id"], scope["domain_id"], question_id, scope["principal"].username, body.decision, body.edited_case, body.note)
        return {"question_id": question_id, "decision": body.decision}

    @app.post("/domains/{domain_id}/questions/{question_id}/settle")
    def settle(question_id: str, body: ReviewRequest, scope=Depends(member_of("admin"))):
        """The project admin's tie-break on a reviewer disagreement; it decides the question regardless of the two reviews."""
        store.record_review(scope["project_id"], scope["domain_id"], question_id, gate.SETTLED_PREFIX + scope["principal"].username,
                            body.decision, body.edited_case, body.note)
        return {"question_id": question_id, "settled": body.decision}

    @app.post("/domains/{domain_id}/questions", status_code=201)
    def add_human_question(body: HumanQuestionRequest, scope=Depends(member_of("reviewer"))):
        case = {"id": body.id, "query": body.query, "rubric": body.rubric, "expected_sources": body.expected_sources, "context": ["Evidence"],
                "capability": "factual", "layers": ["domain"], "exclude_sources": [], "written_by": scope["principal"].username}
        if store.question(scope["project_id"], scope["domain_id"], body.id) is not None:
            raise HTTPException(409, {"code": "exists", "message": "A question with this id exists; choose another id."})
        store.put_question(scope["project_id"], scope["domain_id"], body.id, "human", "human", case)
        return {"id": body.id}

    # ---- benchmark and publishing ----
    @app.get("/domains/{domain_id}/benchmark")
    def benchmark(scope=Depends(member_of("member"))):
        project_id, domain_id = scope["project_id"], scope["domain_id"]
        runs = store.benchmark_runs(project_id, domain_id)
        questions = store.domain_questions(project_id, domain_id)
        return {"runs": [{"id": r["id"], "corpus_version": r["corpus_version"], "created_at": r["created_at"], "header": r["header"]} for r in runs],
                "scorecard": gate.scorecard(runs[-1], questions, _coverage(project_id, domain_id)) if runs else None}

    @app.post("/domains/{domain_id}/publish")
    def publish(scope=Depends(member_of("admin"))):
        project_id, domain_id = scope["project_id"], scope["domain_id"]
        merged = gate.merge_reviews(store.domain_questions(project_id, domain_id), store.question_reviews(project_id, domain_id))
        ok, reasons = gate.publish_check(store.domain(project_id, domain_id), store.benchmark_runs(project_id, domain_id), merged, _coverage(project_id, domain_id))
        if not ok:
            raise HTTPException(409, {"code": "not_ready", "message": "This domain cannot be published yet.", "reasons": reasons})
        store.set_domain_status(project_id, domain_id, "published", scope["principal"].username)
        return store.domain(project_id, domain_id)

    # ---- asking ----
    @app.post("/domains/{domain_id}/ask")
    def ask(body: AskRequest, scope=Depends(member_of("member"))):
        project_id, domain_id, user = scope["project_id"], scope["domain_id"], scope["principal"].username
        record = store.domain(project_id, domain_id)
        if record["status"] != "published" and scope["role"] == "member":
            raise HTTPException(404, {"code": "not_found", "message": "No such domain."})
        calls = 2 if body.mode == "in_depth" else 1
        # Reserve before calling any model: the check and the record are one step, so simultaneous requests cannot
        # all pass the same remaining allowance. Unspent calls are given back below if the search fails.
        hit = store.reserve_usage(user, project_id, body.mode, calls, user_daily=limits.user_daily, project_daily=limits.project_daily,
                                  kind_daily=limits.in_depth_user_daily if body.mode == "in_depth" else None)
        if hit == "kind":
            raise HTTPException(429, {"code": "daily_limit", "message": "The daily in-depth limit is reached; use plain mode."})
        if hit is not None:
            raise HTTPException(429, {"code": "daily_limit", "message": "The daily question limit is reached; try again tomorrow."})
        models = get_models()
        with use_repository(StoreRepository(store, project_id)):
            retriever = cache.get(project_id, domain_id)
            try:
                retrieval = _search(retriever, models, body)
            except VectorsNotReady as exc:  # refused before any model call: give the whole reservation back
                store.add_usage(user, project_id, body.mode, -calls)
                log.warning("search refused: %d passages of the domain have no vectors", exc.missing)
                raise HTTPException(503, {"code": "index_not_ready", "message": "This domain's search index is not ready yet. "
                                          "A project admin needs to prepare its passage vectors before it can answer questions."}) from None
            except Exception as exc:  # the search models or the in-depth judging call failed: nothing to charge for the answer
                spent = 1 if body.mode == "in_depth" else 0  # the in-depth judging call may have been spent
                store.add_usage(user, project_id, body.mode, spent - calls)  # give back the rest of the reservation
                log.warning("search failed: %s", type(exc).__name__)
                raise HTTPException(503, {"code": "search_unavailable", "message": "The search models are not reachable; try again shortly."}) from None
            answer = _answer(models, body.query, retrieval)  # never raises: failures come back as status "failed"
        store.audit(project_id, user, "ask", {"domain": domain_id, "mode": body.mode, "status": answer.get("status"), "passages": len(retrieval.get("results", []))})
        card = None
        runs = store.benchmark_runs(project_id, domain_id)
        if runs:
            card = gate.scorecard(runs[-1], store.domain_questions(project_id, domain_id), _coverage(project_id, domain_id))
        return {"mode": body.mode, "experimental": body.mode == "in_depth", "answer": answer,
                "citations": [_citation(r) for r in retrieval.get("results", [])], "scorecard": card}

    @app.post("/domains/{domain_id}/search")
    def search(body: SearchRequest, scope=Depends(member_of("member"))):
        """Passages for a query, with no chat call and no answer: for agents that cite what they find. Same retrieval as a
        plain question (embedding and the cross-encoder), its own daily count, and the audit holds no query text."""
        project_id, domain_id, user = scope["project_id"], scope["domain_id"], scope["principal"].username
        record = store.domain(project_id, domain_id)
        if record["status"] != "published" and scope["role"] == "member":
            raise HTTPException(404, {"code": "not_found", "message": "No such domain."})
        hit = store.reserve_usage(user, project_id, "search", 1, user_daily=limits.user_daily, project_daily=limits.project_daily,
                                  kind_daily=limits.search_user_daily)
        if hit is not None:
            raise HTTPException(429, {"code": "daily_limit", "message": "The daily search limit is reached; try again tomorrow."})
        models = dataclasses.replace(get_models(), answer_chat=_refuse_chat)
        with use_repository(StoreRepository(store, project_id)):
            retriever = cache.get(project_id, domain_id)
            try:
                retrieval = _search(retriever, models, SimpleNamespace(query=body.query, k=body.k, mode="plain"))
            except VectorsNotReady:
                store.add_usage(user, project_id, "search", -1)
                raise HTTPException(503, {"code": "index_not_ready", "message": "This domain's search index is not ready yet."}) from None
            except SearchNeedsChat:
                store.add_usage(user, project_id, "search", -1)
                raise HTTPException(409, {"code": "search_needs_chat",
                                          "message": "This domain's search would need a chat model call; use /ask."}) from None
            except Exception as exc:
                store.add_usage(user, project_id, "search", -1)
                log.warning("search failed: %s", type(exc).__name__)
                raise HTTPException(503, {"code": "search_unavailable", "message": "The search models are not reachable; try again shortly."}) from None
        results = retrieval.get("results", [])
        store.audit(project_id, user, "search", {"domain": domain_id, "results": len(results)})
        return {"corpus_version": _corpus_version(retrieval), "mode": PLAIN_CONFIG,
                "results": [_search_result(r) for r in results]}

    # ---- research-question explorer (explorer.py) ----
    from .explorer import register_explorer_routes
    register_explorer_routes(app, store=store, member_of=member_of, get_models=get_models, cache=cache, limits=limits, search=_search)
    # ---- label spot-checks in the Review tab (label_check.py) ----
    from .label_check import register_label_routes
    register_label_routes(app, store=store, member_of=member_of, cache=cache)

    # ---- helpers ----
    def _retriever(scope):
        with use_repository(StoreRepository(store, scope["project_id"])):
            return cache.get(scope["project_id"], scope["domain_id"])

    def _coverage(project_id, domain_id):
        document = store.document(project_id, domain_id, "domain.json") or {}
        return document.get("coverage")  # written by the match_references step: {"ingested", "cited", "missing"}

    return app


def _stale(job):
    """A running or waiting job whose worker has not reported for DSS_JOB_STALE_MINUTES (default 180: a Vista wait is long)."""
    import datetime
    try:
        updated = datetime.datetime.fromisoformat(str(job["updated_at"]).replace(" ", "T"))
    except ValueError:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=datetime.timezone.utc)
    age = datetime.datetime.now(datetime.timezone.utc) - updated
    return age.total_seconds() > 60 * _int_env("DSS_JOB_STALE_MINUTES", 180)


DEFAULT_OAUTH_CLIENT_ID = "dsskag-prod"  # Tapis OAuth client on portals, callback https://dsskagapi.pods.portals.tapis.io/oauth2/callback
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _cross_site_write(request):
    """True for a state-changing request a browser made from another site: Sec-Fetch-Site says cross-site, or the Origin
    host differs from the Host the request was sent to."""
    if request.method in SAFE_METHODS:
        return False
    if request.headers.get("sec-fetch-site", "") == "cross-site":
        return True
    origin = request.headers.get("origin")
    if not origin:
        return False
    if origin == "null":
        return True
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return urlsplit(origin).netloc.lower() != host.split(",")[0].strip().lower()


class VectorsNotReady(Exception):
    """Too many of a domain's passages lack vectors to embed them during a question (seed them first)."""

    def __init__(self, missing):
        super().__init__(f"{missing} passages have no vectors")
        self.missing = missing


def _search(retriever, models, body):
    from .evaluation import retrieve_for
    from .strategies import RetrievalStrategies
    case = SimpleNamespace(query=body.query, layers=sorted(retriever.layers) + ["domain"], exclude_sources=[], entities=[])
    summaries = {}
    for doc in _documents(retriever, "cards.json"):
        for card in doc.get("cards", []):
            if card.get("source_id") and card.get("summary"):
                summaries[card["source_id"]] = card["summary"]
    embedder = models.embedder_of(retriever.domain)
    if hasattr(embedder, "missing_count"):
        # A domain whose passages have no vectors yet would be embedded inside this request: thousands of passages, far past
        # any timeout, and it would hold the search-models pod (one request at a time) for every other domain meanwhile.
        missing = embedder.missing_count(retriever.evidence_for(case.layers))
        if missing > _int_env("DSS_MAX_INLINE_EMBED", 256):
            raise VectorsNotReady(missing)
    strategies = RetrievalStrategies(retriever, models.answer_chat, embedder, rerank=models.rerank, candidates=64, per_source_cap=1,
                                     summaries=summaries)
    config = IN_DEPTH_CONFIG if body.mode == "in_depth" else PLAIN_CONFIG
    return retrieve_for(retriever, case, config, body.k, embedder=embedder, strategies=strategies)


def _documents(retriever, filename):
    """The domain's optional document (e.g. cards.json written by the cards step), read through the active repository."""
    from .domain import load_optional
    document = load_optional(retriever.domain, filename)
    return [document] if isinstance(document, dict) else []


def _answer(models, query, retrieval):
    from .answers import VistaAnswerer
    # "synthesis": one written answer to the question with in-text citations (the research benchmarks keep the claim list)
    return VistaAnswerer(models.answer_chat, models.answer_model, models.transport_error, label="tejas", variant="synthesis").answer(query, retrieval)


class SearchNeedsChat(Exception):
    """The retrieval tried to call the chat model, which the search route never does."""


def _refuse_chat(*_args, **_kwargs):
    raise SearchNeedsChat()


def _corpus_version(retrieval):
    """A short, stable label of exactly what was searched: the domain corpus hash and its layers' hashes."""
    parts = {"domain": retrieval.get("corpus_hash"), **(retrieval.get("layer_hashes") or {})}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def _search_result(result):
    e, source = result.get("evidence", {}), result.get("source") or {}
    return {"passage_id": e.get("id"), "source_id": e.get("source_id"), "title": source.get("title"), "year": source.get("year"),
            "doi": source.get("doi"), "score": result.get("score"), "layer": result.get("layer"), "support": "full_text"}


def _citation(result):
    e, source = result.get("evidence", {}), result.get("source") or {}
    # Paper metadata only (title, year), for the References list; passage text is fetched separately by members.
    return {"id": e.get("id"), "source_id": e.get("source_id"), "title": source.get("title"), "year": source.get("year"),
            "layer": result.get("layer"), "score": result.get("score")}
