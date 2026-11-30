"""Search models: the small embedding model (Qwen/Qwen3-Embedding-0.6B, 1024-dim) and the re-scorer
(BAAI/bge-reranker-v2-m3) behind two small interfaces, `Embedder` and `Reranker`, so the query service can take them
in-process (`local`), from a separate processor-only pod (`remote`) or, until local model libraries are approved,
from the user's Vista FlexServ job (`vista`). Embed and re-score stay separate interfaces so they can split later.

`search_models_from_env()` picks the backend from DSS_SEARCH_MODELS. A backend object also carries the surface the
existing consumers use: `.embed(texts) -> (vectors, usage)` and `.settings.embedding_model` (what `VistaEmbeddings`
reads from its client) and `.rerank(query, docs, top_n=...) -> [(index, score)]` (what the xrerank and cards
strategies call), so it can be passed where the Vista client is passed today.

The remote backend sends the shared secret (DSS_SEARCH_MODELS_SECRET) in `X-DSS-Service-Secret` only to a host
allowed by `normalize_search_models_url`; the secret and the request text never appear in an error. The local backend
imports `sentence_transformers` only when constructed.
"""
from __future__ import annotations
import json
import math
import os
import re
import threading
from types import SimpleNamespace
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit
import httpx
from .context_inference import ClassifierError
from .settings import LOOPBACK_HOSTS

EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"  # what a Vista job serves
# In the search-models pod (processor only) the default is a small re-scorer: about 24 times faster than bge-reranker-v2-m3 on a
# processor, with answer agreement within run-to-run spread on the Yanez sentence set (verification log, 2026-11-22).
LOCAL_RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
EMBEDDING_DIMENSION = 1024
MAX_RERANK_DOCUMENTS = 128      # documents per rerank call
MAX_EMBED_TEXTS = 64            # texts per embed call
MAX_EMBED_CHARS = 8000
MAX_RERANK_CHARS = 4000
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
SECRET_HEADER = "X-DSS-Service-Secret"
SECRET_ENV = "DSS_SEARCH_MODELS_SECRET"
URL_ENV = "DSS_SEARCH_MODELS_URL"
BACKENDS = ("vista", "remote", "local")
LOCAL_UNAVAILABLE = "local model libraries are not installed (needs approval)"

_POD_HOST = re.compile(r"[a-z0-9][a-z0-9-]*\.pods\.[a-z0-9][a-z0-9-]*\.tapis\.io")
_SERVICE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")  # a bare compose service name: no dots


@runtime_checkable
class Embedder(Protocol):
    embedding_model: str
    dimension: int

    def embed_query(self, text: str) -> list[float]: ...
    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


@runtime_checkable
class Reranker(Protocol):
    rerank_model: str

    def rerank(self, query: str, documents: list[str], top_n: int | None = None) -> list[tuple[int, float]]:
        """[(index, score)] best first; at most MAX_RERANK_DOCUMENTS documents per call."""


def rerank_all(reranker, query, documents, top_n=None):
    """Re-score any number of documents: chunks of MAX_RERANK_DOCUMENTS, indexes made global, merged best first."""
    merged = []
    for start in range(0, len(documents), MAX_RERANK_DOCUMENTS):
        chunk = documents[start:start + MAX_RERANK_DOCUMENTS]
        merged.extend((start + i, s) for i, s in reranker.rerank(query, chunk, top_n=top_n))
    merged.sort(key=lambda x: (-x[1], x[0]))
    return merged[:top_n] if top_n else merged


def _check_rerank_args(query, documents):
    if not isinstance(query, str) or not query or not documents or len(documents) > MAX_RERANK_DOCUMENTS \
            or any(not isinstance(d, str) or not d for d in documents):
        raise ValueError(f"rerank takes a query and 1 to {MAX_RERANK_DOCUMENTS} non-empty documents")


def _check_texts(texts):
    if not texts or any(not isinstance(t, str) or not t for t in texts):
        raise ValueError("embed takes one or more non-empty strings")


def _unit(vector):
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0 or not math.isfinite(norm):
        raise ValueError("bad vector")
    return [x / norm for x in vector]


class SearchModels:
    """Base: both interfaces on one object, plus the Vista-client-shaped surface the existing consumers use."""
    embedding_model = EMBEDDING_MODEL
    rerank_model = RERANK_MODEL
    _dimension = None

    @property
    def settings(self):
        return SimpleNamespace(embedding_model=self.embedding_model, rerank_model=self.rerank_model)

    @property
    def embedder(self) -> Embedder:
        return self

    @property
    def reranker(self) -> Reranker:
        return self

    @property
    def dimension(self):
        if self._dimension is None:
            self._dimension = len(self.embed_query("dimension probe"))
        return self._dimension

    def embed_query(self, text):
        return self.embed_texts([text])[0]

    def embed(self, texts, timeout=None):
        """VistaEmbeddings' client surface: (vectors, usage)."""
        return self.embed_texts(list(texts)), {}

    def embed_texts(self, texts):  # pragma: no cover - interface
        raise NotImplementedError

    def rerank(self, query, documents, top_n=None):  # pragma: no cover - interface
        raise NotImplementedError


class VistaSearchModels(SearchModels):
    """The existing behaviour: an InferenceClient on the user's FlexServ job (embeddings and rerank routes)."""

    def __init__(self, client):
        self.client = client
        self.embedding_model = client.settings.embedding_model or EMBEDDING_MODEL
        self.rerank_model = client.settings.rerank_model or RERANK_MODEL

    def embed_texts(self, texts):
        from .inference import EMBED_BATCH
        _check_texts(texts)
        out = []
        for start in range(0, len(texts), EMBED_BATCH):
            vectors, _ = self.client.embed(list(texts[start:start + EMBED_BATCH]))
            out.extend(vectors)
        return out

    def rerank(self, query, documents, top_n=None):
        _check_rerank_args(query, documents)
        return self.client.rerank(query, list(documents), top_n=top_n)


def normalize_search_models_url(value):
    """Base URL of the search-models pod. https for a Tapis pod host (`*.pods.<tenant>.tapis.io`), a loopback host or a
    bare compose service name; plain http only for loopback or a bare service name. No credentials, query or path."""
    try:
        parts = urlsplit((value or "").strip())
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise ValueError("DSS_SEARCH_MODELS_URL is not a valid URL") from None
    local = host in LOOPBACK_HOSTS or (host is not None and _SERVICE_NAME.fullmatch(host) is not None)
    pod = host is not None and _POD_HOST.fullmatch(host) is not None
    if not (local or pod) or parts.scheme not in ("http", "https") or (parts.scheme == "http" and not local) \
            or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ValueError("DSS_SEARCH_MODELS_URL must be https to a Tapis pod host (*.pods.<tenant>.tapis.io), or loopback / "
                         "a compose service name; no credentials, query or path")
    return f"{parts.scheme}://{parts.netloc}"


class RemoteSearchModels(SearchModels):
    """Calls the search-models pod over HTTPS. One request per call, no retries, no redirects, size-capped replies."""

    def __init__(self, url, secret, transport=None, timeout=120):
        if not isinstance(secret, str) or not secret:
            raise ValueError(f"{SECRET_ENV} is not set")
        self.base_url = normalize_search_models_url(url)
        self._client = httpx.Client(base_url=self.base_url + "/", timeout=timeout, follow_redirects=False, trust_env=False,
                                    transport=transport, headers={SECRET_HEADER: secret})

    def _post(self, path, body):
        try:
            with self._client.stream("POST", path, json=body) as response:
                if not 200 <= response.status_code < 300:
                    raise ClassifierError(f"The search-models service returned HTTP {response.status_code}.")
                parts, size = [], 0
                for part in response.iter_bytes():
                    size += len(part)
                    if size > MAX_RESPONSE_BYTES:
                        raise ClassifierError("The search-models response was too large.")
                    parts.append(part)
            return json.loads(b"".join(parts))
        except ClassifierError:
            raise
        except (httpx.HTTPError, ValueError):
            raise ClassifierError("The search-models request failed or returned an unreadable reply.") from None

    def embed_texts(self, texts):
        _check_texts(texts)
        out = []
        for start in range(0, len(texts), MAX_EMBED_TEXTS):
            batch = list(texts[start:start + MAX_EMBED_TEXTS])
            data = self._post("embed", {"texts": batch})
            try:
                vectors = data["vectors"]
                if not isinstance(vectors, list) or len(vectors) != len(batch) or len({len(v) for v in vectors}) != 1 \
                        or any(type(x) not in (int, float) or not math.isfinite(x) for v in vectors for x in v):
                    raise ValueError("vectors")
                out.extend(_unit(v) for v in vectors)
            except (ValueError, KeyError, TypeError):
                raise ClassifierError("The search-models service returned unreadable vectors.") from None
        return out

    def rerank(self, query, documents, top_n=None):
        _check_rerank_args(query, documents)
        body = {"query": query, "documents": list(documents)}
        if top_n:
            body["top_n"] = int(top_n)
        data = self._post("rerank", body)
        try:
            out = []
            for row in data["results"]:
                index, score = row["index"], row["score"]
                if type(index) is not int or not 0 <= index < len(documents) or type(score) not in (int, float) or not math.isfinite(score):
                    raise ValueError("row")
                out.append((index, float(score)))
            if len({i for i, _ in out}) != len(out):
                raise ValueError("duplicate")
        except (ValueError, KeyError, TypeError):
            raise ClassifierError("The search-models service returned unreadable scores.") from None
        return sorted(out, key=lambda x: (-x[1], x[0]))

    def close(self):
        self._client.close()


class LocalSearchModels(SearchModels):
    """In-process models via sentence-transformers. Needs the `local-models` extra (not installed by default)."""

    def __init__(self, embedding_model=None, rerank_model=None):
        try:  # imported here, never at module import time
            from sentence_transformers import CrossEncoder, SentenceTransformer
        except ImportError:
            raise RuntimeError(LOCAL_UNAVAILABLE) from None
        self.embedding_model = embedding_model or os.environ.get("DSS_SEARCH_MODELS_EMBED_MODEL") or EMBEDDING_MODEL
        self.rerank_model = rerank_model or os.environ.get("DSS_SEARCH_MODELS_RERANK_MODEL") or LOCAL_RERANK_MODEL
        self._embedder = SentenceTransformer(self.embedding_model)
        self._cross = CrossEncoder(self.rerank_model, max_length=512)
        # One model call at a time, as the search-models pod does with its semaphore: inside the query service, request
        # threads share these models, and simultaneous PyTorch calls on the same processor cores stalled in testing.
        self._lock = threading.Lock()

    def embed_texts(self, texts):
        _check_texts(texts)
        with self._lock:
            rows = self._embedder.encode(list(texts), normalize_embeddings=True, convert_to_numpy=True)
        return [[float(x) for x in row] for row in rows]

    def rerank(self, query, documents, top_n=None):
        _check_rerank_args(query, documents)
        with self._lock:
            scores = self._cross.predict([(query, d) for d in documents])
        ranked = sorted(((i, float(s)) for i, s in enumerate(scores)), key=lambda x: (-x[1], x[0]))
        return ranked[:top_n] if top_n else ranked


def search_models_from_env(env=None, vista_client=None, transport=None):
    """DSS_SEARCH_MODELS = vista | remote | local. `vista` needs `vista_client` (an InferenceClient)."""
    env = os.environ if env is None else env
    choice = (env.get("DSS_SEARCH_MODELS") or "").strip().lower()
    if choice not in BACKENDS:
        raise ValueError(f"DSS_SEARCH_MODELS must be one of {', '.join(BACKENDS)}")
    if choice == "vista":
        if vista_client is None:
            raise ValueError("DSS_SEARCH_MODELS=vista needs the Vista inference client")
        return VistaSearchModels(vista_client)
    if choice == "remote":
        return RemoteSearchModels(env.get(URL_ENV, ""), env.get(SECRET_ENV, ""), transport=transport)
    return LocalSearchModels()
