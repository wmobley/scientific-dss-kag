"""Client for the user-run FlexServ (Vista) endpoint: context inference (complete), cited answers (chat, used by
answers.VistaAnswerer) and, since 2026-11-17, embeddings (embed, used by VistaEmbeddings for the `vista` retrieval backend).

Audited like the other network modules (see policy.py). It can post to exactly three paths, chat/completions, embeddings
and rerank (added 2026-11-18 for a cross-encoder the job serves), so the server's model-management routes (fetch, copy,
unload, delete) are unreachable from here. The key goes
only to the allowlisted host in InferenceSettings, is never logged, and never appears in an error. Failures raise
ClassifierError without provider text; there are no retries and a process budget of attempts (60 in the API; a CLI
evaluation sizes its own, at most MAX_ATTEMPT_BUDGET). Embedding calls count against the same budget.
"""
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import ssl
import tempfile
import threading
import httpx
import truststore
from .context_inference import ClassifierError
from .settings import InferenceSettings

ATTEMPT_BUDGET = 60
MAX_ATTEMPT_BUDGET = 600
MAX_RESPONSE_BYTES = 1024 * 1024
EMBED_BATCH = 32                        # passages per embeddings call
MAX_RERANK_DOCUMENTS = 128              # candidates per rerank call
MAX_EMBED_RESPONSE_BYTES = 8 * 1024 * 1024  # 32 x 1024 floats as JSON text is well under this
InferenceError = ClassifierError  # the transport error type an answerer catches


@dataclass
class ChatReply:
    content: str
    finish_reason: str | None = None
    model: str | None = None
    usage: dict = field(default_factory=dict)


class InferenceClient:
    def __init__(self, settings: InferenceSettings, transport=None, attempt_budget=ATTEMPT_BUDGET):
        if not settings.configured:
            raise ValueError("Inference endpoint is not configured")
        if not isinstance(attempt_budget, int) or not 1 <= attempt_budget <= MAX_ATTEMPT_BUDGET:
            raise ValueError(f"attempt_budget must be between 1 and {MAX_ATTEMPT_BUDGET}")
        self.settings = settings
        self.attempt_budget = attempt_budget
        self.calls = 0
        self._transport = transport
        self._client = None
        self._lock = threading.Lock()

    def status(self):
        s = self.settings
        return {"configured": True, "endpoint_host": s.endpoint.split("/")[2], "model": s.model, "http_attempts": self.calls,
                "http_attempt_limit": self.attempt_budget}

    def complete(self, messages):
        """Reply text for a short labelling task (context inference)."""
        return self.chat(messages).content

    def _take_attempt(self):
        with self._lock:
            if self.calls >= self.attempt_budget:
                raise ClassifierError("The inference attempt budget for this process is exhausted.")
            self.calls += 1  # failures count too
            if self._client is None:
                # System trust store: Vista serves an InCommon leaf without its intermediate, which the bundled
                # certifi store cannot complete. Verification stays on.
                self._client = httpx.Client(base_url=self.settings.endpoint + "/", timeout=90, follow_redirects=False, trust_env=False,
                                            verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT), transport=self._transport, headers={"Authorization": f"Bearer {self.settings.api_key}"})

    def _post_json(self, path, body, timeout, max_bytes):
        """POST to one of the two allowed paths and return the parsed JSON reply; size-capped, no provider text in errors."""
        with self._client.stream("POST", path, json=body, timeout=timeout) as response:
            if not 200 <= response.status_code < 300:
                raise ClassifierError(f"The inference endpoint returned HTTP {response.status_code}.")
            parts, size = [], 0
            for part in response.iter_bytes():
                size += len(part)
                if size > max_bytes:
                    raise ClassifierError("The inference response was too large.")
                parts.append(part)
        return json.loads(b"".join(parts))

    def embed(self, texts, timeout=120):
        """Unit-length embedding vectors for 1 to EMBED_BATCH texts from the endpoint's embeddings route, using
        DSS_INFER_EMBEDDING_MODEL. Returns (vectors, usage) or raises ClassifierError. One attempt from the budget."""
        if not self.settings.embedding_model:
            raise ClassifierError("No embedding model is configured (DSS_INFER_EMBEDDING_MODEL).")
        if not texts or len(texts) > EMBED_BATCH or any(not isinstance(t, str) or not t for t in texts):
            raise ValueError(f"embed takes 1 to {EMBED_BATCH} non-empty strings")
        self._take_attempt()
        body = {"model": self.settings.embedding_model, "input": list(texts), "encoding_format": "float"}
        try:
            data = self._post_json("embeddings", body, timeout, MAX_EMBED_RESPONSE_BYTES)
            rows = data["data"]
            if not isinstance(rows, list) or len(rows) != len(texts):
                raise ValueError("embedding count")
            indices = [row["index"] for row in rows]
            if any(type(i) is not int for i in indices) or sorted(indices) != list(range(len(texts))):
                raise ValueError("embedding indices")
            vectors = []
            for row in sorted(rows, key=lambda r: r["index"]):
                v = row["embedding"]
                if not isinstance(v, list) or len(v) < 8 or any(type(x) not in (int, float) or not math.isfinite(x) for x in v):
                    raise ValueError("embedding values")
                norm = math.sqrt(sum(x * x for x in v))
                if norm == 0:
                    raise ValueError("zero vector")
                vectors.append([x / norm for x in v])
            if len({len(v) for v in vectors}) != 1:
                raise ValueError("embedding dimensions")
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            return vectors, {k: v for k, v in usage.items() if k in {"prompt_tokens", "total_tokens"} and type(v) is int and v >= 0}
        except ClassifierError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            raise ClassifierError("The embeddings request failed or returned unreadable vectors.") from None

    def rerank(self, query, documents, top_n=None, timeout=120):
        """Order `documents` (strings, at most MAX_RERANK_DOCUMENTS) by relevance to `query` with the job's cross-encoder
        (DSS_INFER_RERANK_MODEL). Returns [(index, score)] best first, or raises ClassifierError. One attempt from the budget."""
        if not self.settings.rerank_model:
            raise ClassifierError("No rerank model is configured (DSS_INFER_RERANK_MODEL).")
        if not isinstance(query, str) or not query or not documents or len(documents) > MAX_RERANK_DOCUMENTS or any(not isinstance(d, str) or not d for d in documents):
            raise ValueError(f"rerank takes a query and 1 to {MAX_RERANK_DOCUMENTS} non-empty documents")
        self._take_attempt()
        body = {"model": self.settings.rerank_model, "query": query, "documents": list(documents), "return_documents": False}
        if top_n:
            body["top_n"] = int(top_n)
        try:
            data = self._post_json("rerank", body, timeout, MAX_RESPONSE_BYTES)
            out = []
            for row in data["results"]:
                index, score = row["index"], row["relevance_score"]
                if type(index) is not int or not 0 <= index < len(documents) or type(score) not in (int, float) or not math.isfinite(score):
                    raise ValueError("rerank row")
                out.append((index, float(score)))
            if len({i for i, _ in out}) != len(out):
                raise ValueError("duplicate index")
            return sorted(out, key=lambda x: (-x[1], x[0]))
        except ClassifierError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            raise ClassifierError("The rerank request failed or returned unreadable scores.") from None

    def chat(self, messages, max_tokens=400, timeout=90):
        """One chat completion. Returns a ChatReply (content, finish_reason, model, usage) or raises ClassifierError."""
        self._take_attempt()
        # Thinking off: this is a short labelling task and a reasoning model can spend the whole budget before answering.
        body = {"model": self.settings.model, "messages": messages, "max_tokens": int(max_tokens), "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False}}
        try:
            data = self._post_json("chat/completions", body, timeout, MAX_RESPONSE_BYTES)
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("content")
            finish = choice.get("finish_reason")
            model = data.get("model")
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            return ChatReply(content, finish if isinstance(finish, str) else None, model if isinstance(model, str) else None,
                             {k: v for k, v in usage.items() if k in {"prompt_tokens", "completion_tokens", "total_tokens"} and type(v) is int and v >= 0})
        except ClassifierError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            raise ClassifierError("The inference request failed or returned an unreadable reply.") from None

    def close(self):
        if self._client:
            self._client.close()


class VistaEmbeddings:
    """Drop-in for the provider's embedding_scores over the user-run endpoint: the `vista` retrieval backend.

    Corpus vectors are cached per passage (id and source hash) in one file per embedding model under
    $DSS_DATA_DIR/vectors/, so a pool is embedded once and every subset of it (a layer, an excluded source) reuses the
    vectors; a passage whose text changed has a new source hash and is re-embedded. The cache holds IDs, hashes and
    numbers only, never passage text. Query vectors are kept in memory and, since 2026-11-20, in a sibling file keyed by
    the sha256 of the query text, so a retrieval configuration can run with an embedder that is no longer loaded on the
    job (the 8B cannot sit beside the 32B generator) as long as its passages and the benchmark questions were embedded once."""

    def __init__(self, client, cache_dir=None, context=None, context_name=None):
        """`context` (2026-11-20): {source_id: prefix text}, e.g. the paper's title and card summary. Each passage of those
        sources is embedded as prefix + passage, in a cache file of its own (`vista-<model>.ctx-<context_name>.json`) keyed by
        the hash of the embedded text, so a changed prefix is re-embedded and the plain cache is never touched. Queries and
        non-passage documents (paper cards) are embedded as before. The prefix text itself is never written."""
        if not client.settings.embedding_model:
            raise ValueError("VistaEmbeddings needs DSS_INFER_EMBEDDING_MODEL")
        if context is not None and not (isinstance(context_name, str) and re.fullmatch(r"[a-z0-9-]{1,40}", context_name)):
            raise ValueError("a passage context needs a short lowercase context_name")
        self.context, self.context_name = (dict(context), context_name) if context is not None else (None, None)
        self.client = client
        self.settings = client.settings
        self.cache_dir = Path(cache_dir) if cache_dir else Path(os.environ.get("DSS_DATA_DIR", "") or "data") / "vectors"
        self._vectors = None
        self._queries = {}
        self._query_disk = None  # sha256(query) -> vector, loaded lazily from query_cache_path
        # One service process shares an instance across request threads: the lock keeps the lazy loads, the cache dicts and
        # the file writes consistent, and makes simultaneous first questions embed a corpus once rather than once each.
        self._lock = threading.RLock()

    @property
    def cache_path(self):
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.settings.embedding_model)
        suffix = f".ctx-{self.context_name}" if self.context is not None else ""
        return self.cache_dir / f"vista-{slug}{suffix}.json"

    def _text(self, e):
        """What is embedded for a document: the passage, or the source's context prefix and the passage."""
        prefix = self.context.get(getattr(e, "source_id", None)) if self.context is not None and type(e).__name__ == "Evidence" else None
        return f"{prefix}\n\n{e.passage}" if prefix else e.passage

    def _key(self, e):
        if self.context is None:
            return (e.id, e.source_hash)
        return (e.id, hashlib.sha256(self._text(e).encode("utf-8")).hexdigest())

    @property
    def query_cache_path(self):
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.settings.embedding_model)
        return self.cache_dir / f"vista-{slug}.queries.json"  # queries are embedded the same way with or without a passage context

    @staticmethod
    def _query_key(query):
        return hashlib.sha256(query.encode("utf-8")).hexdigest()

    def _load_queries(self):
        if self._query_disk is not None:
            return
        self._query_disk = {}
        path = self.query_cache_path
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            if data.get("embedding_model") != self.settings.embedding_model:
                return
            dim = data["dimension"]
            for row in data["rows"]:
                v = row["vector"]
                if type(row["query_sha256"]) is str and isinstance(v, list) and len(v) == dim:
                    self._query_disk[row["query_sha256"]] = v
        except (ValueError, KeyError, TypeError):
            self._query_disk = {}

    def _save_queries(self):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        dim = len(next(iter(self._query_disk.values())))
        payload = {"embedding_model": self.settings.embedding_model, "dimension": dim,
                   "rows": [{"query_sha256": k, "vector": v} for k, v in self._query_disk.items()]}
        fd, tmp = tempfile.mkstemp(dir=self.cache_dir, prefix=".vista-q-", suffix=".json")
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle)
        os.replace(tmp, self.query_cache_path)

    def _load(self):
        if self._vectors is not None:
            return
        self._vectors = {}
        path = self.cache_path
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            if data.get("embedding_model") != self.settings.embedding_model:
                return
            dim = data["dimension"]
            for row in data["rows"]:
                v = row["vector"]
                if type(row["id"]) is str and type(row["source_hash"]) is str and isinstance(v, list) and len(v) == dim:
                    self._vectors[(row["id"], row["source_hash"])] = v
        except (ValueError, KeyError, TypeError):
            self._vectors = {}  # an unreadable cache is rebuilt, never trusted

    def _save(self):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        dim = len(next(iter(self._vectors.values())))
        payload = {"embedding_model": self.settings.embedding_model, "dimension": dim,
                   "rows": [{"id": i, "source_hash": h, "vector": v} for (i, h), v in self._vectors.items()]}
        fd, tmp = tempfile.mkstemp(dir=self.cache_dir, prefix=".vista-", suffix=".json")
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle)
        os.replace(tmp, self.cache_path)

    def missing_count(self, evidence):
        """How many of `evidence` have no cached vector yet (what the next search would have to embed)."""
        with self._lock:
            self._load()
            return sum(1 for e in evidence if self._key(e) not in self._vectors)

    def embed_missing(self, evidence):
        """Embed the passages not yet cached, EMBED_BATCH per call. Returns the usage records."""
        with self._lock:
            return self._embed_missing(evidence)

    def _embed_missing(self, evidence):
        self._load()
        missing = [e for e in evidence if self._key(e) not in self._vectors]
        usage = []
        for start in range(0, len(missing), EMBED_BATCH):
            batch = missing[start:start + EMBED_BATCH]
            vectors, batch_usage = self.client.embed([self._text(e) for e in batch])
            for e, v in zip(batch, vectors):
                self._vectors[self._key(e)] = v
            usage.append({"operation": "corpus_embeddings", "usage": batch_usage, "passages": len(batch)})
        if missing:
            self._save()
        return usage

    def embedding_scores(self, query, evidence, corpus_hash):
        if not evidence:
            return {}, []
        with self._lock:
            usage = self._embed_missing(evidence)
            if query not in self._queries:
                self._load_queries()
                key = self._query_key(query)
                if key in self._query_disk:
                    self._queries[query] = self._query_disk[key]
                else:
                    vectors, query_usage = self.client.embed([query])
                    self._queries[query] = self._query_disk[key] = vectors[0]
                    self._save_queries()
                    usage.append({"operation": "query_embedding", "usage": query_usage})
            qv = self._queries[query]
            vectors = [self._vectors[self._key(e)] for e in evidence]
        if any(len(v) != len(qv) for v in vectors):
            raise ClassifierError("Query and corpus embedding dimensions differ.")
        return {e.id: sum(a * b for a, b in zip(qv, v)) for e, v in zip(evidence, vectors)}, usage
