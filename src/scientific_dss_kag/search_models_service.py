"""Search-models pod: a small authenticated HTTP service around the embedding model and the re-scorer, for a
processor-only pod that the query service reaches over the network (RemoteSearchModels).

Every route except /health needs the shared secret in `X-DSS-Service-Secret` (constant-time compare; a bare 401 with no
detail). The service refuses to start without a secret of at least 32 characters (a test may opt out when bound to
loopback). One worker runs the models at a time; up to MAX_QUEUE more requests wait, then 503. Request text is never
logged and never echoed, including in validation errors; replies hold numbers only.
"""
import asyncio
import os
import secrets
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from .search_models import (EMBEDDING_DIMENSION, MAX_EMBED_CHARS, MAX_EMBED_TEXTS, MAX_RERANK_CHARS, MAX_RERANK_DOCUMENTS,
                            SECRET_ENV, SECRET_HEADER, search_models_from_env)

MIN_SECRET_CHARS = 32
MAX_QUEUE = 8   # requests allowed to wait behind the one running


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_EMBED_TEXTS)


class RerankRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_RERANK_CHARS)
    documents: list[str] = Field(min_length=1, max_length=MAX_RERANK_DOCUMENTS)
    top_n: int | None = Field(default=None, ge=1, le=MAX_RERANK_DOCUMENTS)


class _Unauthorized(Exception):
    pass


def create_app(models=None, secret=None, max_queue=MAX_QUEUE, insecure_loopback_test=False):
    """`models`: an object with embed_texts(list) and rerank(query, docs, top_n); default search_models_from_env().
    `insecure_loopback_test` lets a test run with a short secret; never set it in a deployment."""
    secret = os.environ.get(SECRET_ENV, "") if secret is None else secret
    if len(secret) < MIN_SECRET_CHARS and not insecure_loopback_test:
        raise RuntimeError(f"{SECRET_ENV} must be set to at least {MIN_SECRET_CHARS} characters")
    if not secret:
        raise RuntimeError(f"{SECRET_ENV} must not be empty")
    secret_bytes = secret.encode("utf-8")
    state = {"models": models, "pending": 0}
    semaphore = asyncio.Semaphore(1)
    app = FastAPI(title="DSS search models", docs_url=None, redoc_url=None, openapi_url=None)

    def get_models():
        if state["models"] is None:
            state["models"] = search_models_from_env()
        return state["models"]

    def require_secret(request: Request):
        given = request.headers.get(SECRET_HEADER, "").encode("utf-8")
        if not secrets.compare_digest(given, secret_bytes):
            raise _Unauthorized

    @app.exception_handler(_Unauthorized)
    async def unauthorized(request, exc):
        return Response(status_code=401)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"error": "invalid request"}, status_code=422)  # never echoes the input

    async def run(fn, *args):
        if state["pending"] >= 1 + max_queue:
            return None
        state["pending"] += 1
        try:
            async with semaphore:
                return await asyncio.to_thread(fn, *args)
        finally:
            state["pending"] -= 1

    busy = lambda: JSONResponse({"error": "busy"}, status_code=503, headers={"Retry-After": "5"})

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/embed", dependencies=[Depends(require_secret)])
    async def embed(body: EmbedRequest):
        if any(len(t) > MAX_EMBED_CHARS or not t for t in body.texts):
            return JSONResponse({"error": "invalid request"}, status_code=422)
        vectors = await run(lambda: get_models().embed_texts(body.texts))
        if vectors is None:
            return busy()
        return {"vectors": vectors, "dimension": len(vectors[0]) if vectors else EMBEDDING_DIMENSION}

    @app.post("/rerank", dependencies=[Depends(require_secret)])
    async def rerank(body: RerankRequest):
        if any(len(d) > MAX_RERANK_CHARS or not d for d in body.documents):
            return JSONResponse({"error": "invalid request"}, status_code=422)
        ranked = await run(lambda: get_models().rerank(body.query, body.documents, body.top_n))
        if ranked is None:
            return busy()
        return {"results": [{"index": int(i), "score": float(s)} for i, s in ranked]}

    return app


def __getattr__(name):
    """`uvicorn scientific_dss_kag.search_models_service:app` builds the app on first use, so importing the module
    never needs the secret or the models."""
    if name == "app":
        value = globals()["app"] = create_app()
        return value
    raise AttributeError(name)
