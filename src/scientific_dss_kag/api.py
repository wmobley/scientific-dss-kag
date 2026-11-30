import os
import secrets
import psycopg
from contextlib import asynccontextmanager
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from importlib.resources import files
from . import __version__
from . import admin as admin_ops
from . import review as review_ops
from .browse import corpus_listing, ontology, source_detail
from .connectors import fixture_catalog, integration_status
from .domain import available_domains, domain_name, load
from .evaluation import evaluate
from .guidance import guidance as guidance_query
from .models import Backend, EvaluationRequest, Pathway, RetrievalRequest
from .kag_adapter import KagAdapter
from .vector_store import PersistentEmbeddings, StaleIndex, VectorSettings, VectorStore, build_index
from .models import Mode
from .openai_provider import OpenAIProvider, ProviderError
from .settings import InferenceSettings, OpenAISettings
from .context_inference import ClassifierError, ModelClassifier
from .inference import InferenceClient, VistaEmbeddings
from .models import InferBackend
from .retrieval import IntegrationUnavailable, Retriever
from .validation import validate_pathway


def require_local_origin(request: Request, what="Paid model operations"):
    host = request.url.hostname
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise HTTPException(403, f"{what} require a trusted localhost Host.")
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, f"{what} require the same origin.")
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        raise HTTPException(403, f"Cross-origin {what.lower()} are forbidden.")
    # CLI requests may omit Origin, but must still use localhost and typed JSON.


def default_store():
    try:
        return VectorStore(VectorSettings.from_env())
    except ValueError:
        return None  # no POSTGRES_PASSWORD or not loopback: the pgvector backend stays unavailable


def bearer_matches(request, token):
    header = request.headers.get("authorization", "")
    supplied = header[7:] if header.lower().startswith("bearer ") else ""
    return bool(token) and secrets.compare_digest(supplied.encode(), token.encode())


def default_inference():
    try:
        settings = InferenceSettings.from_env()
        return InferenceClient(settings) if settings.configured else None
    except ValueError:
        return None  # a bad DSS_INFER_* configuration leaves the vista backend unavailable instead of stopping the server


def create_app(settings=None, provider=None, domain=None, kag=None, store=None, admin_token=None, previews=None, infer=None):
    domain = domain_name(domain)
    admin_token = os.environ.get("DSS_ADMIN_TOKEN", "") if admin_token is None else admin_token
    previews = previews or admin_ops.PreviewStore()
    provider = provider or OpenAIProvider(settings or OpenAISettings.from_env())

    holder = {}

    @asynccontextmanager
    async def lifespan(app):
        yield
        provider.close()
        if holder.get("infer") is not None:
            holder["infer"].close()

    app = FastAPI(title="Scientific DSS KAG research testbed", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    retriever = Retriever(domain=domain)
    kag = kag or KagAdapter()
    store = store or default_store()
    infer = infer or default_inference()
    vista_embeddings = VistaEmbeddings(infer) if infer is not None and infer.settings.embedding_model else None
    holder["infer"] = infer
    from .retrieval import CONCEPTS

    def classifier_for(request):
        """The model classifier a request asks for, or None for the offline one. An unconfigured backend is an explicit error;
        a backend that fails while classifying is not (the retriever falls back and says so)."""
        if not request.infer_context or request.context or request.infer_backend == InferBackend.offline:
            return None
        if request.infer_backend == InferBackend.vista:
            if infer is None:
                raise HTTPException(503, {"code": "vista_unavailable", "message": "Set DSS_INFER_BASE_URL, DSS_INFER_MODEL and DSS_INFER_API_KEY for the Vista endpoint (docs/setup.md)."})
            return ModelClassifier("llm:vista:" + infer.settings.model, infer.complete, CONCEPTS)

        def complete(messages):
            try:
                return provider.chat_text(messages)
            except ProviderError:
                raise ClassifierError("The Tejas classification call failed.") from None
        return ModelClassifier("llm:tejas:" + provider.settings.response_model, complete, CONCEPTS)

    def embedder_for(request):
        if request.backend == Backend.pgvector:
            if store is None:
                raise HTTPException(503, {"code": "pgvector_unavailable", "message": "Configure POSTGRES_PASSWORD and start the vector store (docs/setup.md)."})
            return PersistentEmbeddings(provider, store, domain)
        if request.backend == Backend.vista:
            if infer is None or not infer.settings.embedding_model:
                raise HTTPException(503, {"code": "vista_unavailable", "message": "Set DSS_INFER_BASE_URL, DSS_INFER_MODEL, DSS_INFER_API_KEY and DSS_INFER_EMBEDDING_MODEL for the Vista embeddings backend (docs/setup.md)."})
            return vista_embeddings
        return provider

    @app.middleware("http")
    async def secure_headers(request, call_next):
        # No arbitrary URL fetching, RDF imports, credential-entry or execution APIs.
        limit = 65536
        if request.method == "POST" and request.url.path.startswith("/admin/") and request.url.path.endswith("/preview") \
                and bearer_matches(request, admin_token) and request.url.hostname in {"127.0.0.1", "localhost", "::1"}:
            limit = admin_ops.MAX_PDF_BYTES  # a PDF upload; only for an authenticated localhost admin
        length = request.headers.get("content-length")
        if length and (not length.isdigit() or int(length) > limit):
            return HTMLResponse("Request too large", status_code=413)
        chunks = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                return HTMLResponse("Request too large", status_code=413)
            chunks.append(chunk)
        request._body = b"".join(chunks)
        request.state.docs_nonce = secrets.token_urlsafe(24)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        if request.url.path == "/docs":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net 'nonce-"
                + request.state.docs_nonce + "'; style-src 'self' https://cdn.jsdelivr.net; "
                "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
            )
        return response

    @app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
    def docs(request: Request):
        html = get_swagger_ui_html(openapi_url="/openapi.json", title="Scientific DSS API",
                                  swagger_favicon_url="/favicon.ico")
        return HTMLResponse(html.body.decode().replace("<script>", '<script nonce="' + request.state.docs_nonce + '">'))

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def workbench():
        return files("scientific_dss_kag").joinpath("static/index.html").read_text()

    @app.get("/workbench.js", include_in_schema=False)
    def javascript():
        from fastapi.responses import Response
        return Response(files("scientific_dss_kag").joinpath("static/workbench.js").read_text(), media_type="application/javascript")

    @app.get("/workbench.css", include_in_schema=False)
    def stylesheet():
        from fastapi.responses import Response
        return Response(files("scientific_dss_kag").joinpath("static/workbench.css").read_text(), media_type="text/css")

    @app.get("/health")
    def health():
        return {"status": "ok", "version": __version__, "mode": "offline_synthetic", "domain": domain, "corpus_hash": retriever.corpus_hash,
                "layers": sorted(retriever.layers), "layer_hashes": retriever.layer_hashes,
                "synthetic": bool(retriever.corpus.get("synthetic", True)), "admin_enabled": bool(admin_token)}

    @app.get("/integrations")
    def integrations():
        return {**integration_status(), "openai": provider.status(),
                "inference": infer.status() if infer is not None else {"configured": False}}

    @app.get("/corpus")
    def corpus_view():
        layers = [{"name": name, "layer_hash": unit.hash, "parts": unit.parts, **corpus_listing(unit.corpus, domain, unit.hash, layer=name)}
                  for name, unit in retriever.layers.items()]
        return {**corpus_listing(retriever.corpus, domain, retriever.corpus_hash), "layers": layers}

    def parse_layers(value):
        names = [v.strip() for v in value.split(",")] if value else None
        try:
            return retriever.resolve_layers(names) if names else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/corpus/{source_id}")
    def corpus_source(source_id: str):
        detail = source_detail(retriever.corpus, source_id)
        if detail is None:
            raise HTTPException(404, {"code": "source_not_found", "message": "No such source in the active corpus."})
        return detail

    @app.get("/ontology")
    def ontology_view():
        return ontology()

    @app.get("/entities")
    def entities_view(layers: str | None = Query(None, description="comma-separated knowledge layers, e.g. domain,dss (default: domain)")):
        names = parse_layers(layers) or ["domain"]
        return {"domain": domain, "layers": names, **retriever.graph_for(names).listing()}

    @app.get("/guidance")
    def guidance_view(phase: str | None = None, klass: str | None = Query(None, alias="class"), component: str | None = None,
                      k: int = Query(10, ge=1, le=50), layers: str | None = Query(None, description="default: every loaded layer plus the domain")):
        try:
            return guidance_query(retriever, phase, klass, component, k, parse_layers(layers))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/catalog/models")
    def models():
        return {"origin": "synthetic_fixture", "live_verified": False, "records": fixture_catalog(domain)["models"]}

    @app.get("/catalog/variables")
    def variables():
        return {"origin": "synthetic_alignment_fixture", "live_verified": False, "records": fixture_catalog(domain)["variables"]}

    @app.get("/catalog/crosswalk")
    def crosswalk():
        return {"domain": domain, "review_required": True, **load(domain, "crosswalk.json")}

    @app.post("/retrieve")
    def retrieve(request: RetrievalRequest, http_request: Request):
        try:
            if request.mode == Mode.kag:
                require_local_origin(http_request)  # a KAG question spends many paid model calls
                return kag.retrieve(request, retriever)
            classifier = classifier_for(request)
            tejas = classifier is not None and request.infer_backend == InferBackend.tejas
            remote = request.backend in (Backend.openai, Backend.pgvector)
            if remote or classifier is not None or request.backend == Backend.vista:
                require_local_origin(http_request)  # model calls are paid or rate limited
            if remote or tejas:
                embedder = embedder_for(request) if remote else None
                with provider.operation():  # one lock for the whole logical operation, classification included
                    return retriever.retrieve(request, embedder, classifier=classifier)
            if request.backend == Backend.vista:
                return retriever.retrieve(request, embedder_for(request), classifier=classifier)  # the user's own endpoint: no gateway lock
            return retriever.retrieve(request, classifier=classifier)
        except StaleIndex as exc:
            raise HTTPException(409, {"code": "vector_index_stale", "message": str(exc)}) from None
        except ProviderError as exc:
            raise HTTPException(exc.status, {"code": exc.code, "message": str(exc)}) from None
        except IntegrationUnavailable as exc:
            raise HTTPException(getattr(exc, "status", 503), {"code": getattr(exc, "code", "integration_unavailable"), "message": str(exc)}) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/answer")
    def answer(request: RetrievalRequest, http_request: Request):
        require_local_origin(http_request)
        try:
            embedder = embedder_for(request) if request.backend == Backend.pgvector else provider
            with provider.operation():
                retrieval = retriever.retrieve(request, embedder)
                result = provider.answer(request.query, retrieval)
                return {**result, "retrieval": retrieval}
        except StaleIndex as exc:
            raise HTTPException(409, {"code": "vector_index_stale", "message": str(exc)}) from None
        except ProviderError as exc:
            raise HTTPException(exc.status, {"code": exc.code, "message": str(exc)}) from None
        except IntegrationUnavailable as exc:
            raise HTTPException(503, {"code": "integration_unavailable", "message": str(exc)}) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/validate/pathway")
    def validate(pathway: Pathway):
        return validate_pathway(pathway, retriever)

    @app.post("/evaluate")
    def benchmark(request: EvaluationRequest):
        try:
            return evaluate(retriever, request.k)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    # ---------- admin: create and maintain user corpora (off unless DSS_ADMIN_TOKEN is set) ----------

    @app.exception_handler(admin_ops.AdminError)
    async def admin_error(request, exc):
        return JSONResponse({"detail": {"code": exc.code, "message": str(exc)}}, status_code=exc.status)

    @app.exception_handler(review_ops.ReviewError)
    async def review_error(request, exc):
        return JSONResponse({"detail": {"code": exc.code, "message": str(exc)}}, status_code=exc.status)

    def guard(request: Request):
        if not admin_token:
            raise HTTPException(404, "Not Found")  # the admin surface does not exist without a token
        require_local_origin(request, "Admin operations")
        if not bearer_matches(request, admin_token):
            raise HTTPException(401, {"code": "admin_token_required", "message": "Send the admin token as a Bearer token."})

    admin_router = APIRouter(dependencies=[Depends(guard)])  # runs before body validation, so an unauthorised request learns nothing

    def set_active(name):
        nonlocal domain, retriever
        retriever = Retriever(domain=name)
        domain = name

    def reload_if_active(name):
        if name == domain:
            set_active(name)

    def page(name, media_type):
        from fastapi.responses import Response
        return Response(files("scientific_dss_kag").joinpath(f"static/{name}").read_text(), media_type=media_type)

    @app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
    def admin_page():
        if not admin_token:
            raise HTTPException(404, "Not Found")
        return files("scientific_dss_kag").joinpath("static/admin.html").read_text()  # the page holds no data; every API call needs the token

    @app.get("/admin.js", include_in_schema=False)
    def admin_script():
        if not admin_token:
            raise HTTPException(404, "Not Found")
        return page("admin.js", "application/javascript")

    # ---------- review: per-item human review of links and drafted questions (local file work; loopback only, no token) ----------
    # 2026-11-18 (user decision): the review surface edits local files only and the server binds loopback, so it needs the
    # trusted-localhost checks but not the admin token. Paid and corpus-changing admin operations keep the token.

    def local_guard(request: Request):
        require_local_origin(request, "Review operations")

    review_router = APIRouter(dependencies=[Depends(local_guard)])

    @app.get("/review", response_class=HTMLResponse, include_in_schema=False)
    def review_page(request: Request):
        require_local_origin(request, "Review pages")
        return files("scientific_dss_kag").joinpath("static/review.html").read_text()

    @app.get("/review.js", include_in_schema=False)
    def review_script(request: Request):
        require_local_origin(request, "Review pages")
        return page("review.js", "application/javascript")

    @review_router.get("/review/links")
    def review_links(request: Request, layer: str = "dss"):
        return review_ops.link_items(layer)

    @review_router.post("/review/links")
    def review_link_decision(body: dict, request: Request):
        return review_ops.decide_link(body.get("layer", "dss"), body.get("evidence_id"), body.get("entity"), body.get("decision"), body.get("reviewer"))

    @review_router.get("/review/questions")
    def review_question_files(request: Request):
        return {"files": review_ops.question_files()}

    @review_router.get("/review/questions/{file}")
    def review_questions(file: str, request: Request, layer: str | None = None):
        return review_ops.question_items(file, layer)  # layer defaults to the one the draft's cases search

    @review_router.post("/review/questions/{file}")
    def review_question_decision(file: str, body: dict, request: Request):
        return review_ops.decide_question(file, body.get("id"), body.get("decision"), body.get("reviewer"), body.get("query"), body.get("rubric"), body.get("reason"))

    @review_router.post("/review/questions/{file}/export")
    def review_question_export(file: str, request: Request):
        return review_ops.export_questions(file)

    @admin_router.get("/admin/domains")
    def admin_domains(request: Request):
        return {"active": domain, "domains": [admin_ops.domain_summary(name, domain) for name in available_domains()]}

    @admin_router.get("/admin/domains/{name}/sources")
    def admin_sources(name: str, request: Request):
        if name not in available_domains():
            raise admin_ops.AdminError("domain_not_found", "No such corpus.", 404)
        target = Retriever(domain=name)
        return corpus_listing(target.corpus, name, target.corpus_hash)

    @admin_router.post("/admin/domains")
    def admin_create_domain(body: dict, request: Request):
        return admin_ops.create_domain(body.get("name"), body.get("title"))

    @admin_router.post("/admin/domains/{name}/preview")
    async def admin_preview(name: str, request: Request):
        data = await request.body()  # already capped by the middleware
        return admin_ops.preview_pdf(previews, name, data, request.headers.get("x-filename"))

    @admin_router.post("/admin/domains/{name}/confirm")
    def admin_confirm(name: str, body: dict, request: Request):
        result = admin_ops.confirm_preview(previews, name, body.get("preview_id"), body.get("title"), body.get("license"), body.get("origin"),
                                           body.get("drop") or [])
        reload_if_active(name)
        return result

    @admin_router.delete("/admin/domains/{name}/sources/{source_id}")
    def admin_delete_source(name: str, source_id: str, request: Request):
        result = admin_ops.delete_source(name, source_id)
        reload_if_active(name)
        return result

    def pgvector_state(name, target):
        if store is None:
            return {"state": "unavailable", "detail": "Configure POSTGRES_PASSWORD and start the vector store (docs/setup.md)."}
        try:
            rows = store.status(name)
        except psycopg.Error:
            return {"state": "unavailable", "detail": "The vector store is unreachable or not migrated."}
        reviewed = sum(e.review_status == "reviewed" for e in target.evidence)
        row = next((r for r in rows if r["embedding_model"] == provider.settings.embedding_model), None)
        if row is None:
            return {"state": "missing", "reviewed_passages": reviewed}
        current = row["rows"] == reviewed and row["corpus_hash"] == target.corpus_hash
        return {"state": "current" if current else "stale", "reviewed_passages": reviewed, "stored_rows": row["rows"], "built_at": row["built_at"]}

    @admin_router.get("/admin/domains/{name}/index")
    def admin_index(name: str, request: Request):
        target = Retriever(domain=name)
        return {"domain": name, "reviewed_passages": sum(e.review_status == "reviewed" for e in target.evidence),
                "pgvector": {**pgvector_state(name, target), "expected_model_calls": "1 batched embedding call, counted against the gateway cap"},
                "kag": {"state": "manual", "expected_model_calls": "several per passage (the first 4-passage ingest used roughly 57 calls including project setup); "
                        "the button exports the evidence CSV and the commands, and does not run KAG"}}

    @admin_router.post("/admin/domains/{name}/reindex/pgvector")
    def admin_reindex_pgvector(name: str, request: Request):
        if store is None:
            raise HTTPException(503, {"code": "pgvector_unavailable", "message": "Configure POSTGRES_PASSWORD and start the vector store (docs/setup.md)."})
        target = Retriever(domain=name)
        if not any(e.review_status == "reviewed" for e in target.evidence):
            raise admin_ops.AdminError("nothing_to_index", "This corpus has no reviewed passages to index.")
        try:
            return build_index(provider, store, target)
        except ProviderError as exc:
            raise HTTPException(exc.status, {"code": exc.code, "message": str(exc)}) from None
        except psycopg.Error:
            raise HTTPException(503, {"code": "pgvector_unavailable", "message": "The vector store is unreachable or not migrated."}) from None

    @admin_router.post("/admin/domains/{name}/reindex/kag")
    def admin_reindex_kag(name: str, request: Request):
        exported = admin_ops.export_kag_csv(name)
        return {**exported, "state": "manual", "steps": [
            "Start the OpenSPG stack and the gateway (docs/setup.md, steps 4-5).",
            f"Render the config for this corpus and create its KAG project (steps 6-7); set DSS_KAG_DOMAIN={name} and DSS_DOMAIN={name}.",
            f"From the project directory run scripts/kag_ingest.py with {exported['csv_path']} (step 8). This spends paid model calls through the gateway."]}

    @admin_router.post("/admin/active-domain")
    def admin_active_domain(body: dict, request: Request):
        name = body.get("name")
        if not isinstance(name, str) or name not in available_domains():
            raise admin_ops.AdminError("domain_not_found", "No such corpus.", 404)
        set_active(name)
        return {"active": domain, "corpus_hash": retriever.corpus_hash}

    app.include_router(admin_router)

    app.include_router(review_router)
    return app


def _module_app():
    """DSS_SERVICE_MODE=1 serves the multi-project domain service (service_api.py); otherwise the local testbed."""
    if os.environ.get("DSS_SERVICE_MODE", "").strip() == "1":
        from .service_api import create_service_app
        return create_service_app()
    return create_app()


app = _module_app()
