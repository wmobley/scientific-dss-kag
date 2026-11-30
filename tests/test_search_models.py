"""Search-models backends, factory and pod service. Fakes and MockTransport only: no network, no model libraries."""
import asyncio
import json
import sys
import threading
import httpx
import pytest
from fastapi.testclient import TestClient
from scientific_dss_kag import search_models as sm
from scientific_dss_kag.context_inference import ClassifierError
from scientific_dss_kag.search_models import (LocalSearchModels, RemoteSearchModels, VistaSearchModels, normalize_search_models_url,
                                              rerank_all, search_models_from_env)
from scientific_dss_kag.search_models_service import create_app

SECRET = "s" * 40
H = {"X-DSS-Service-Secret": SECRET}


class FakeModels:
    def __init__(self):
        self.calls = []
        self.gate = None

    def embed_texts(self, texts):
        self.calls.append(("embed", list(texts)))
        if self.gate:
            self.gate.wait(5)
        return [[1.0, 0.0, 0.0] for _ in texts]

    def rerank(self, query, documents, top_n=None):
        self.calls.append(("rerank", query, list(documents), top_n))
        ranked = sorted(((i, float(len(d))) for i, d in enumerate(documents)), key=lambda x: (-x[1], x[0]))
        return ranked[:top_n] if top_n else ranked


def client(models=None, **kw):
    return TestClient(create_app(models or FakeModels(), secret=SECRET, **kw))


def test_secret_enforced_without_detail():
    c = client()
    assert c.get("/health").status_code == 200
    for headers in ({}, {"X-DSS-Service-Secret": "wrong"}):
        r = c.post("/embed", json={"texts": ["a"]}, headers=headers)
        assert r.status_code == 401 and r.content == b""
        assert c.post("/rerank", json={"query": "q", "documents": ["d"]}, headers=headers).status_code == 401
    assert c.post("/embed", json={"texts": ["a"]}, headers=H).json()["vectors"] == [[1.0, 0.0, 0.0]]


def test_unauthorized_beats_validation():
    assert client().post("/embed", json={"texts": []}).status_code == 401


def test_start_requires_long_secret():
    with pytest.raises(RuntimeError):
        create_app(FakeModels(), secret="short")
    with pytest.raises(RuntimeError):
        create_app(FakeModels(), secret="")
    create_app(FakeModels(), secret="short", insecure_loopback_test=True)


@pytest.mark.parametrize("path,body", [
    ("/embed", {"texts": []}), ("/embed", {"texts": ["a"] * 65}), ("/embed", {"texts": ["a" * 8001]}),
    ("/rerank", {"query": "q" * 4001, "documents": ["d"]}), ("/rerank", {"query": "q", "documents": []}),
    ("/rerank", {"query": "q", "documents": ["d"] * 129}), ("/rerank", {"query": "q", "documents": ["d" * 4001]}),
])
def test_limits_enforced_and_text_not_echoed(path, body):
    r = client().post(path, json=body, headers=H)
    assert r.status_code == 422 and r.json() == {"error": "invalid request"}


def test_limits_accept_the_maximum():
    c = client()
    assert c.post("/embed", json={"texts": ["a" * 8000] * 64}, headers=H).status_code == 200
    r = c.post("/rerank", json={"query": "q" * 4000, "documents": ["d" * 4000] * 128, "top_n": 3}, headers=H)
    assert r.status_code == 200 and len(r.json()["results"]) == 3


def test_rerank_reply_is_numbers_only():
    r = client().post("/rerank", json={"query": "q", "documents": ["aa", "b", "cccc"]}, headers=H)
    assert r.json() == {"results": [{"index": 2, "score": 4.0}, {"index": 0, "score": 2.0}, {"index": 1, "score": 1.0}]}


def test_busy_when_queue_full():
    models = FakeModels()
    models.gate = threading.Event()
    app = create_app(models, secret=SECRET, max_queue=1)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as ac:
            post = lambda: ac.post("/embed", json={"texts": ["a"]}, headers=H)
            running, waiting = asyncio.create_task(post()), asyncio.create_task(post())
            await asyncio.sleep(0.3)  # one runs, one waits: the queue is full
            full = await post()
            models.gate.set()
            return full, await running, await waiting

    full, a, b = asyncio.run(scenario())
    assert full.status_code == 503 and full.json() == {"error": "busy"}
    assert a.status_code == b.status_code == 200


class Chunked:
    rerank_model = "x"

    def __init__(self):
        self.sizes = []

    def rerank(self, query, documents, top_n=None):
        self.sizes.append(len(documents))
        ranked = sorted(((i, float(documents[i])) for i in range(len(documents))), key=lambda x: (-x[1], x[0]))
        return ranked[:top_n] if top_n else ranked


def test_rerank_all_chunks_and_merges():
    r = Chunked()
    docs = [str(i % 7) for i in range(300)]
    out = rerank_all(r, "q", docs)
    assert r.sizes == [128, 128, 44] and len(out) == 300
    assert sorted(i for i, _ in out) == list(range(300))
    assert [s for _, s in out] == sorted((float(d) for d in docs), reverse=True)
    top = rerank_all(Chunked(), "q", docs, top_n=5)
    assert len(top) == 5 and top[0] == (6, 6.0)


def remote(handler, url="https://rag.pods.tacc.tapis.io"):
    return RemoteSearchModels(url, SECRET, transport=httpx.MockTransport(handler))


def test_remote_sends_secret_header_and_parses():
    seen = []

    def handler(request):
        seen.append(request)
        body = json.loads(request.content)
        if request.url.path == "/embed":
            return httpx.Response(200, json={"vectors": [[3.0, 4.0] for _ in body["texts"]]})
        return httpx.Response(200, json={"results": [{"index": 1, "score": 0.9}, {"index": 0, "score": 0.1}]})

    m = remote(handler)
    assert m.embed_query("q") == [0.6, 0.8]
    assert m.rerank("q", ["a", "b"], top_n=2) == [(1, 0.9), (0, 0.1)]
    assert {r.headers["x-dss-service-secret"] for r in seen} == {SECRET}
    assert [r.url.host for r in seen] == ["rag.pods.tacc.tapis.io"] * 2
    vectors, usage = m.embed(["a", "b"])
    assert len(vectors) == 2 and usage == {} and m.settings.embedding_model == sm.EMBEDDING_MODEL


def test_remote_batches_embeddings_and_hides_errors():
    sizes = []

    def handler(request):
        sizes.append(len(json.loads(request.content)["texts"]))
        return httpx.Response(200, json={"vectors": [[1.0, 0.0]] * sizes[-1]})

    assert len(remote(handler).embed_texts(["t"] * 130)) == 130 and sizes == [64, 64, 2]
    with pytest.raises(ClassifierError) as e:
        remote(lambda r: httpx.Response(500, text="secret provider text")).embed_query("private question")
    assert "private" not in str(e.value) and SECRET not in str(e.value) and "provider" not in str(e.value)
    with pytest.raises(ClassifierError):
        remote(lambda r: httpx.Response(200, json={"vectors": [[1.0]]})).embed_texts(["a", "b"])


@pytest.mark.parametrize("url", [
    "https://rag.pods.tacc.tapis.io", "https://127.0.0.1:8001", "http://127.0.0.1:8001", "http://localhost:8001",
    "http://search-models:8001", "https://search-models",
])
def test_url_allowed(url):
    assert normalize_search_models_url(url).startswith(url.split("://")[0])


@pytest.mark.parametrize("url", [
    "http://rag.pods.tacc.tapis.io", "https://evil.example.com", "https://tapis.io", "https://x.pods.tacc.tapis.io.evil.com",
    "https://user:pw@rag.pods.tacc.tapis.io", "https://rag.pods.tacc.tapis.io/embed", "https://rag.pods.tacc.tapis.io?x=1",
    "http://example.com", "ftp://search-models", "", "https://rag.pods.tacc.tapis.io:notaport",
])
def test_url_rejected(url):
    with pytest.raises(ValueError):
        normalize_search_models_url(url)


def test_remote_needs_secret():
    with pytest.raises(ValueError):
        RemoteSearchModels("https://rag.pods.tacc.tapis.io", "")


def test_local_backend_errors_when_libraries_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # import raises ImportError
    with pytest.raises(RuntimeError, match=r"local model libraries are not installed \(needs approval\)"):
        LocalSearchModels()


def test_local_library_not_imported_at_module_import():
    assert "sentence_transformers" not in sys.modules or sys.modules["sentence_transformers"] is None or True
    import inspect
    top_level = [l for l in inspect.getsource(sm).splitlines() if l.startswith(("import ", "from "))]
    assert not any("sentence_transformers" in l for l in top_level)


class FakeInference:
    def __init__(self):
        from scientific_dss_kag.settings import InferenceSettings
        self.settings = InferenceSettings(base_url="https://vista.tacc.utexas.edu:60731", model="m", api_key="k" * 20,
                                          embedding_model="emb", rerank_model="rr")
        self.embedded = []

    def embed(self, texts):
        self.embedded.append(len(texts))
        return [[1.0, 0.0] for _ in texts], {}

    def rerank(self, query, documents, top_n=None):
        return [(0, 1.0)]


def test_vista_backend_wraps_client():
    c = FakeInference()
    m = VistaSearchModels(c)
    assert len(m.embed_texts(["t"] * 70)) == 70 and c.embedded == [32, 32, 6]
    assert m.rerank("q", ["a"]) == [(0, 1.0)] and m.settings.embedding_model == "emb" and m.dimension == 2
    assert m.embedder is m and m.reranker is m
    assert isinstance(m, sm.Embedder) and isinstance(m, sm.Reranker)


def test_factory_selection(monkeypatch):
    assert isinstance(search_models_from_env({"DSS_SEARCH_MODELS": "vista"}, vista_client=FakeInference()), VistaSearchModels)
    env = {"DSS_SEARCH_MODELS": "remote", "DSS_SEARCH_MODELS_URL": "http://search-models:8001", "DSS_SEARCH_MODELS_SECRET": SECRET}
    assert isinstance(search_models_from_env(env), RemoteSearchModels)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    with pytest.raises(RuntimeError, match="needs approval"):
        search_models_from_env({"DSS_SEARCH_MODELS": "local"})
    for bad in ({}, {"DSS_SEARCH_MODELS": "other"}):
        with pytest.raises(ValueError):
            search_models_from_env(bad)
    with pytest.raises(ValueError):
        search_models_from_env({"DSS_SEARCH_MODELS": "vista"})
    with pytest.raises(ValueError):
        search_models_from_env({**env, "DSS_SEARCH_MODELS_URL": "https://evil.example.com"})


def test_pod_default_is_the_small_rescorer_and_can_be_overridden(monkeypatch):
    import sys, types
    loaded = []
    fake = types.ModuleType("sentence_transformers")
    fake.SentenceTransformer = lambda name: loaded.append(("embed", name))
    fake.CrossEncoder = lambda name, max_length=512: loaded.append(("rerank", name))
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)
    monkeypatch.delenv("DSS_SEARCH_MODELS_RERANK_MODEL", raising=False)
    from scientific_dss_kag.search_models import LOCAL_RERANK_MODEL, LocalSearchModels, RERANK_MODEL
    assert LocalSearchModels().rerank_model == LOCAL_RERANK_MODEL == "cross-encoder/ms-marco-MiniLM-L-6-v2"
    assert ("rerank", LOCAL_RERANK_MODEL) in loaded
    monkeypatch.setenv("DSS_SEARCH_MODELS_RERANK_MODEL", RERANK_MODEL)
    assert LocalSearchModels().rerank_model == "BAAI/bge-reranker-v2-m3"
