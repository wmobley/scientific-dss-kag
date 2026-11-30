"""Vista inference client, settings, API routing and policy. MockTransport only: no network, no real credentials."""
import json
import httpx
import pytest
from fastapi.testclient import TestClient
from scientific_dss_kag.api import create_app
from scientific_dss_kag.context_inference import ClassifierError
from scientific_dss_kag.inference import ATTEMPT_BUDGET, MAX_ATTEMPT_BUDGET, ChatReply, InferenceClient
from scientific_dss_kag.openai_provider import OpenAIProvider
from scientific_dss_kag.policy import check_policy
from scientific_dss_kag.settings import InferenceSettings, OpenAISettings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def tree(base, files):
    for name, text in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return base


KEY = "vista-key-not-real-0123456789"
URL = "https://vista.tacc.utexas.edu:60731"
SETTINGS = dict(base_url=URL, model="Qwen3-32B", api_key=KEY)


def chat(content, finish="stop"):
    return {"id": "x", "model": "Qwen3-32B", "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}]}


def client_for(reply, calls, status=200):
    def handler(request):
        calls.append(request)
        return httpx.Response(status, json=reply if status == 200 else {"error": "secret body " + KEY})
    return InferenceClient(InferenceSettings(**SETTINGS), transport=httpx.MockTransport(handler))


def test_settings_accept_only_the_allowlisted_https_host_and_need_all_three_values():
    s = InferenceSettings(**SETTINGS)
    assert s.configured and s.endpoint == URL + "/v1" and KEY not in repr(s)
    assert not InferenceSettings().configured
    for bad in ("http://vista.tacc.utexas.edu:60731", "https://evil.example.com:60731", "https://user:pw@vista.tacc.utexas.edu", "https://vista.tacc.utexas.edu/v1?x=1", "ftp://vista.tacc.utexas.edu"):
        with pytest.raises(ValueError):
            InferenceSettings(**{**SETTINGS, "base_url": bad})
    with pytest.raises(ValueError):
        InferenceSettings(base_url=URL, model="", api_key=KEY)
    with pytest.raises(ValueError):
        InferenceSettings(base_url=URL, model="Qwen3-32B", api_key="")
    with pytest.raises(ValueError):
        InferenceSettings(**{**SETTINGS, "model": "bad model!"})
    with pytest.raises(ValueError):
        InferenceClient(InferenceSettings())


def test_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env here
    for name in ("DSS_INFER_BASE_URL", "DSS_INFER_MODEL", "DSS_INFER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert not InferenceSettings.from_env().configured
    monkeypatch.setenv("DSS_INFER_BASE_URL", URL)
    monkeypatch.setenv("DSS_INFER_MODEL", "Qwen3-32B")
    monkeypatch.setenv("DSS_INFER_API_KEY", KEY)
    assert InferenceSettings.from_env().configured


def test_client_posts_only_to_chat_completions_with_the_key_and_thinking_off():
    calls = []
    client = client_for(chat('{"classes": ["Dataset"]}'), calls)
    assert client.complete([{"role": "user", "content": "q"}]) == '{"classes": ["Dataset"]}'
    request = calls[0]
    assert request.url.host == "vista.tacc.utexas.edu" and request.url.port == 60731 and request.url.path == "/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["model"] == "Qwen3-32B" and body["temperature"] == 0 and body["chat_template_kwargs"] == {"enable_thinking": False}
    assert client.status()["http_attempts"] == 1 and KEY not in str(client.status())


@pytest.mark.parametrize("status,reply", [(500, None), (401, None), (200, {"choices": []}), (200, {"nope": 1}), (200, chat(None))])
def test_failures_raise_a_classifier_error_without_provider_text_or_the_key(status, reply):
    client = client_for(reply, [], status=status)
    with pytest.raises(ClassifierError) as caught:
        client.complete([{"role": "user", "content": "q"}])
    assert KEY not in str(caught.value) and "secret body" not in str(caught.value)


def test_transport_errors_are_wrapped_and_there_is_an_attempt_budget():
    def handler(request):
        raise httpx.ConnectError("boom " + KEY)
    client = InferenceClient(InferenceSettings(**SETTINGS), transport=httpx.MockTransport(handler))
    with pytest.raises(ClassifierError) as caught:
        client.complete([])
    assert KEY not in str(caught.value) and caught.value.__cause__ is None
    client.calls = ATTEMPT_BUDGET
    with pytest.raises(ClassifierError, match="budget"):
        client.complete([])


# ---- API ----
def app_with(infer=None, provider=None):
    return TestClient(create_app(settings=OpenAISettings(), domain="groundwater-subsidence", infer=infer, provider=provider), base_url="http://127.0.0.1")


def post(api, **kw):
    return api.post("/retrieve", json={"query": "observation data to validate the simulation", "mode": "ontology", "infer_context": True, "k": 1, **kw})


def test_offline_inference_needs_no_model_call_and_no_configuration():
    with app_with() as api:
        body = post(api).json()
        assert body["inferred_context"] and body["inferred_context"][0]["method"] == "offline-terms" and body["fallback"] is None


def test_vista_backend_unconfigured_is_an_explicit_error_and_requires_localhost(monkeypatch):
    for name in ("DSS_INFER_BASE_URL", "DSS_INFER_MODEL", "DSS_INFER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(ROOT / "tests")  # no .env
    with app_with() as api:
        response = post(api, infer_backend="vista")
        assert response.status_code == 503 and response.json()["detail"]["code"] == "vista_unavailable"
    with TestClient(create_app(settings=OpenAISettings(), domain="groundwater-subsidence", infer=client_for(chat("{}"), []))) as remote:  # Host: testserver
        assert post(remote, infer_backend="vista").status_code == 403


def test_vista_backend_classifies_through_the_client_and_reports_the_method():
    calls = []
    with app_with(infer=client_for(chat('{"classes": ["Dataset", "ValidationActivity", "Bogus"]}'), calls)) as api:
        body = post(api, infer_backend="vista").json()
        assert [i["class"] for i in body["inferred_context"]] == ["Dataset", "ValidationActivity"]
        assert body["inferred_context"][0]["method"] == "llm:vista:Qwen3-32B" and body["context_applied"] is True
        assert api.get("/integrations").json()["inference"]["endpoint_host"] == "vista.tacc.utexas.edu:60731"
    assert len(calls) == 1 and KEY not in json.dumps(body)


def test_vista_failure_falls_back_instead_of_failing_the_search():
    with app_with(infer=client_for(None, [], status=500)) as api:
        response = post(api, infer_backend="vista", k=3)
        assert response.status_code == 200 and response.json()["fallback"] == "classifier_unavailable" and response.json()["results"]


def tejas_provider(calls, content):
    def handler(request):
        calls.append(json.loads(request.content))
        assert request.url.host == "ai.tejas.tacc.utexas.edu"
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(500, json={})  # these tests are about classification, not embeddings
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(200, json=chat(content))
    return OpenAIProvider(OpenAISettings(enabled=True, api_key="tejas-key-not-real"), transport=httpx.MockTransport(handler))


def test_tejas_backend_uses_the_configured_chat_model_and_validates_names():
    calls = []
    with app_with(provider=tejas_provider(calls, '{"classes": ["Uncertainty", "Nonsense"]}')) as api:
        body = post(api, infer_backend="tejas", k=1).json()
        assert [i["class"] for i in body["inferred_context"]] == ["Uncertainty"] and body["inferred_context"][0]["method"] == "llm:tejas:gpt-oss-120b"
    assert calls[0]["model"] == "gpt-oss-120b" and "response_format" not in calls[0]


def test_tejas_backend_disabled_provider_is_an_explicit_error_and_a_bad_reply_falls_back():
    with app_with() as api:  # provider disabled: OpenAI model features are off
        assert post(api, infer_backend="tejas").status_code == 503
    with app_with(provider=tejas_provider([], "I cannot comply")) as api:
        assert post(api, infer_backend="tejas", k=3).json()["fallback"] == "no_confident_classes"


def test_tejas_classification_and_an_openai_backend_share_one_operation_lock():
    calls = []
    with app_with(provider=tejas_provider(calls, '{"classes": ["Dataset"]}')) as api:
        # the embedding call would fail on the mock (no embeddings route), but the point is the lock: classification must not deadlock
        response = post(api, infer_backend="tejas", backend="openai")
        assert response.status_code != 429 and calls  # classification ran inside the single operation


def test_invalid_request_fields_are_rejected():
    with app_with() as api:
        for extra in ({"expand_depth": 3}, {"expand_depth": 0}, {"entities": [" "]}, {"infer_backend": "gpt"}, {"expand": "all"}, {"entities": ["x"] * 11}):
            assert post(api, **extra).status_code == 422


def test_entities_endpoint_lists_the_domain_graph_read_only():
    with app_with() as api:
        body = api.get("/entities").json()
        assert body["domain"] == "groundwater-subsidence" and len(body["entities"]) == 19 and len(body["links"]) == 18 and body["edges"]
        assert api.post("/entities", json={}).status_code == 405


# ---- policy ----
def test_repository_complies_with_policy_including_the_inference_client():
    assert check_policy(ROOT)["ok"], check_policy(ROOT)["violations"]


def test_policy_flags_a_non_allowlisted_inference_url_and_other_network_modules(tmp_path):
    good = tree(tmp_path / "good", {".env.example": f"DSS_INFER_BASE_URL={URL}\nDSS_INFER_MODEL=Qwen3-32B\n"})
    assert check_policy(good)["ok"]
    bad = tree(tmp_path / "bad", {".env.example": "DSS_INFER_BASE_URL=https://evil.example.com/v1\n", "src/pkg/classify.py": "import httpx\nc = httpx.Client()\n",
                                  "src/pkg/inference.py": "import httpx\nc = httpx.Client()\n"})
    violations = check_policy(bad)["violations"]
    assert any("evil.example.com" in v for v in violations)
    assert any("classify.py" in v and "network" in v for v in violations) and not any("inference.py" in v for v in violations)


# ---- 0.2.0: chat() for answers, per-call timeout, budget bounds, model names with an organization segment ----
def test_chat_returns_finish_reason_model_and_usage_and_passes_the_per_call_timeout():
    calls = []
    reply = {**chat('{"status": "abstained", "claims": [], "gaps": ["none"], "uncertainties": []}', finish="length"), "usage": {"total_tokens": 7, "junk": -1}}
    client = client_for(reply, calls)
    out = client.chat([{"role": "user", "content": "q"}], max_tokens=1800, timeout=180)
    assert isinstance(out, ChatReply) and out.finish_reason == "length" and out.model == "Qwen3-32B" and out.usage == {"total_tokens": 7}
    body = json.loads(calls[0].content)
    assert body["max_tokens"] == 1800 and body["chat_template_kwargs"] == {"enable_thinking": False}
    assert calls[0].extensions["timeout"]["read"] == 180
    default = client_for(chat("x"), calls)
    default.complete([{"role": "user", "content": "q"}])
    assert json.loads(calls[1].content)["max_tokens"] == 400 and calls[1].extensions["timeout"]["read"] == 90


def test_attempt_budget_is_bounded_and_the_api_default_stays_at_sixty():
    settings = InferenceSettings(**SETTINGS)
    assert InferenceClient(settings).attempt_budget == ATTEMPT_BUDGET == 60
    assert InferenceClient(settings, attempt_budget=MAX_ATTEMPT_BUDGET).status()["http_attempt_limit"] == 600
    for bad in (0, -1, MAX_ATTEMPT_BUDGET + 1, "60", 1.5):
        with pytest.raises(ValueError, match="attempt_budget"):
            InferenceClient(settings, attempt_budget=bad)


@pytest.mark.parametrize("name,ok", [("Qwen/Qwen3-32B", True), ("Qwen/Qwen3.5-0.8B", True), ("gpt-oss-120b", True), ("E5-Mistral-7B-Instruct", True),
                                     ("../x", False), ("a//b", False), ("a/b/c", False), ("/a", False), ("a/", False), (".hidden", False), ("-x", False), ("bad model!", False), ("", False)])
def test_model_pattern_allows_one_organization_segment(name, ok):
    import re
    from scientific_dss_kag.settings import MODEL_PATTERN
    assert bool(re.fullmatch(MODEL_PATTERN, name)) is ok
    if ok:
        assert InferenceSettings(**{**SETTINGS, "model": name}).model == name
        assert OpenAISettings(response_model=name).response_model == name
    else:
        with pytest.raises(ValueError):
            InferenceSettings(**{**SETTINGS, "model": name})


# ---- embeddings route and the vista retrieval backend (2026-11-17) ----
import math
from scientific_dss_kag.inference import EMBED_BATCH, VistaEmbeddings
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.retrieval import Retriever

EMBED_SETTINGS = {**SETTINGS, "embedding_model": "Qwen/Qwen3-Embedding-0.6B"}


def embedding_reply(texts, dim=16):
    """Deterministic unit vectors: each text's vector is a hash-seeded direction, so similar texts are not similar (fine for plumbing tests)."""
    rows = []
    for i, text in enumerate(texts):
        seed = sum(ord(c) for c in text)
        raw = [math.sin(seed * (j + 1)) for j in range(dim)]
        rows.append({"index": i, "embedding": [x * 3 for x in raw]})  # not normalized on purpose: the client normalizes
    return {"object": "list", "model": "/app/models/private/Qwen--Qwen3-Embedding-0.6B", "data": rows, "usage": {"prompt_tokens": 7, "total_tokens": 7}}


def embed_client(calls, dim=16, status=200, reply=None):
    def handler(request):
        calls.append(request)
        if status != 200:
            return httpx.Response(status, json={"error": "secret " + KEY})
        body = json.loads(request.content)
        return httpx.Response(200, json=reply if reply is not None else embedding_reply(body["input"], dim))
    return InferenceClient(InferenceSettings(**EMBED_SETTINGS), transport=httpx.MockTransport(handler), attempt_budget=50)


def test_embed_posts_to_embeddings_normalizes_and_validates():
    calls = []
    client = embed_client(calls)
    vectors, usage = client.embed(["alpha", "beta"])
    assert calls[0].url.path == "/v1/chat/completions".replace("chat/completions", "embeddings") and calls[0].headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(calls[0].content)
    assert body == {"model": "Qwen/Qwen3-Embedding-0.6B", "input": ["alpha", "beta"], "encoding_format": "float"}
    assert len(vectors) == 2 and all(abs(math.sqrt(sum(x * x for x in v)) - 1) < 1e-9 for v in vectors) and usage == {"prompt_tokens": 7, "total_tokens": 7}
    assert client.status()["http_attempts"] == 1  # embedding calls spend the same budget
    with pytest.raises(ValueError):
        client.embed([])
    with pytest.raises(ValueError):
        client.embed(["x"] * (EMBED_BATCH + 1))
    with pytest.raises(ClassifierError):
        InferenceClient(InferenceSettings(**SETTINGS), transport=httpx.MockTransport(lambda r: httpx.Response(200))).embed(["x"])  # no embedding model
    for bad in ({"data": []}, {"data": [{"index": 0, "embedding": [1.0] * 16}, {"index": 0, "embedding": [1.0] * 16}]},
                {"data": [{"index": 0, "embedding": [0.0] * 16}, {"index": 1, "embedding": [1.0] * 16}]},
                {"data": [{"index": 0, "embedding": [1.0] * 16}, {"index": 1, "embedding": [1.0] * 8}]}):
        with pytest.raises(ClassifierError) as info:
            embed_client([], reply=bad).embed(["a", "b"])
        assert KEY not in str(info.value)
    with pytest.raises(ClassifierError) as info:
        embed_client([], status=500).embed(["a"])
    assert "500" in str(info.value) and KEY not in str(info.value)
    with pytest.raises(ValueError):
        InferenceSettings(**{**EMBED_SETTINGS, "embedding_model": "bad model!"})


def test_vista_embeddings_cache_passages_without_text_and_reuse_them_across_subsets(dss_layer, tmp_path):
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    calls = []
    embedder = VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors")
    res = r.retrieve(RetrievalRequest(query="highlighting", mode="hybrid", backend="vista", k=5, layers=["dss", "domain"]), embedder)
    assert res["backend"] == "vista" and res["method"] == "rrf(token-overlap,vista:Qwen/Qwen3-Embedding-0.6B)"
    assert [u["operation"] for u in res["embedding_usage"]] == ["corpus_embeddings", "query_embedding"]
    pool = sum(1 for e in r.evidence_for(["dss", "domain"]) if e.review_status == "reviewed")
    assert res["embedding_usage"][0]["passages"] == pool and len(calls) == 2
    cache = json.loads(embedder.cache_path.read_text())
    assert cache["embedding_model"] == "Qwen/Qwen3-Embedding-0.6B" and cache["dimension"] == 16 and len(cache["rows"]) == pool
    assert set(cache["rows"][0]) == {"id", "source_hash", "vector"} and "passage" not in embedder.cache_path.read_text()
    # A subset (the review excluded) and a repeated query spend no corpus call; a new query spends exactly one.
    r.retrieve(RetrievalRequest(query="highlighting", mode="hybrid", backend="vista", k=5, layers=["dss"], exclude_sources=["dk-review-1"]), embedder)
    assert len(calls) == 2
    r.retrieve(RetrievalRequest(query="stakeholders", mode="hybrid", backend="vista", k=5, layers=["dss", "domain"]), embedder)
    assert len(calls) == 3
    # A fresh object reads both caches back: a known query spends no call (2026-11-20, query vectors persisted by sha256),
    # a new query spends exactly one, and the query file holds hashes and numbers only.
    again = VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors")
    r.retrieve(RetrievalRequest(query="highlighting", mode="hybrid", backend="vista", k=5, layers=["dss", "domain"]), again)
    assert len(calls) == 3
    r.retrieve(RetrievalRequest(query="uncertainty display", mode="hybrid", backend="vista", k=5, layers=["dss", "domain"]), again)
    assert len(calls) == 4 and json.loads(calls[-1].content)["input"] == ["uncertainty display"]
    qcache = json.loads(again.query_cache_path.read_text())
    assert qcache["embedding_model"] == "Qwen/Qwen3-Embedding-0.6B" and len(qcache["rows"]) == 3 and set(qcache["rows"][0]) == {"query_sha256", "vector"}
    assert "highlighting" not in again.query_cache_path.read_text() and "uncertainty" not in again.query_cache_path.read_text()
    # Without an embedder the backend is unavailable, and lexical mode never uses it.
    from scientific_dss_kag.retrieval import IntegrationUnavailable
    with pytest.raises(IntegrationUnavailable):
        r.retrieve(RetrievalRequest(query="x", mode="hybrid", backend="vista", k=5, layers=["dss"]))
    with pytest.raises(ValueError):
        r.retrieve(RetrievalRequest(query="x", mode="lexical", backend="vista", k=5), embedder)
    with pytest.raises(ValueError):
        VistaEmbeddings(InferenceClient(InferenceSettings(**SETTINGS), transport=httpx.MockTransport(lambda r: httpx.Response(200))))


def test_vista_backend_configurations_and_api_availability(dss_layer, monkeypatch):
    from scientific_dss_kag.evaluation import CONFIGURATIONS, VISTA_CONFIGURATIONS, request_for
    from scientific_dss_kag.models import AnswerCase
    assert {"hybrid-vista", "ontology-soft-expand-rank-vista", "vector-vista", "ontology-soft-expand-rank-vector-vista"} <= set(VISTA_CONFIGURATIONS)
    case = AnswerCase.model_validate({"id": "c", "query": "q", "context": ["Finding"], "expected_ids": ["ev-dk-review-1-001"], "layers": ["dss"]})
    assert request_for(case, "hybrid-vista", 8).backend == "vista" and request_for(case, "hybrid", 8).backend == "offline"
    assert request_for(case, "ontology-soft-expand-rank-vista", 8).soft_context is True
    assert request_for(case, "vector-vista", 8).fusion == "vector" and request_for(case, "hybrid-vista", 8).fusion == "rrf"
    dss_layer()
    for name in ("DSS_INFER_BASE_URL", "DSS_INFER_MODEL", "DSS_INFER_API_KEY", "DSS_INFER_EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)
    with app_with() as api:  # no DSS_INFER_* configured: the backend is an explicit 503, not a silent fallback
        response = api.post("/retrieve", json={"query": "highlighting", "mode": "hybrid", "backend": "vista", "k": 3, "layers": ["dss"]})
    assert response.status_code == 503 and response.json()["detail"]["code"] == "vista_unavailable"


# ---- rerank route and the xrerank strategy (2026-11-18) ----
RERANK_SETTINGS = {**SETTINGS, "rerank_model": "BAAI/bge-reranker-v2-m3"}


def rerank_client(calls, reply=None, status=200):
    def handler(request):
        calls.append(request)
        if status != 200:
            return httpx.Response(status, json={"error": "secret " + KEY})
        body = json.loads(request.content)
        n = len(body["documents"])
        rows = reply if reply is not None else [{"index": i, "relevance_score": (n - i) / n if i != 1 else 2.0} for i in range(n)]
        return httpx.Response(200, json={"id": "r", "model": body["model"], "results": rows, "usage": {"prompt_tokens": 3}})
    return InferenceClient(InferenceSettings(**RERANK_SETTINGS), transport=httpx.MockTransport(handler), attempt_budget=20)


def test_rerank_posts_to_the_rerank_route_and_returns_sorted_scores():
    calls = []
    client = rerank_client(calls)
    order = client.rerank("q", ["a", "b", "c"], top_n=2)
    assert calls[0].url.path == "/v1/rerank" and calls[0].headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(calls[0].content)
    assert body == {"model": "BAAI/bge-reranker-v2-m3", "query": "q", "documents": ["a", "b", "c"], "return_documents": False, "top_n": 2}
    assert order[0] == (1, 2.0) and [i for i, _ in order] == [1, 0, 2] and client.status()["http_attempts"] == 1
    with pytest.raises(ValueError):
        client.rerank("q", [])
    with pytest.raises(ClassifierError):
        InferenceClient(InferenceSettings(**SETTINGS), transport=httpx.MockTransport(lambda r: httpx.Response(200))).rerank("q", ["a"])
    for bad in ([{"index": 7, "relevance_score": 1.0}], [{"index": 0, "relevance_score": 1.0}, {"index": 0, "relevance_score": 0.5}], [{"index": "0", "relevance_score": 1.0}]):
        with pytest.raises(ClassifierError) as info:
            rerank_client([], reply=bad).rerank("q", ["a", "b"])
        assert KEY not in str(info.value)
    with pytest.raises(ClassifierError) as info:
        rerank_client([], status=503).rerank("q", ["a"])
    assert KEY not in str(info.value)
    with pytest.raises(ValueError):
        InferenceSettings(**{**RERANK_SETTINGS, "rerank_model": "bad model!"})


def test_xrerank_strategy_orders_candidates_by_cross_encoder_scores(dss_layer):
    from scientific_dss_kag.evaluation import STRATEGY_CONFIGURATIONS, strategy_for
    from scientific_dss_kag.retrieval import Retriever
    from scientific_dss_kag.strategies import RetrievalStrategies
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    base = RetrievalRequest(query="highlighting", mode="hybrid", k=2, layers=["dss", "domain"])
    wide = [x["evidence"]["id"] for x in r.retrieve(base.model_copy(update={"k": 4}))["results"]]
    calls = []
    runner = RetrievalStrategies(r, chat=None, candidates=4, rerank=rerank_client(calls).rerank)
    out = runner.run(base, "xrerank")
    assert [x["evidence"]["id"] for x in out["results"]] == [wide[1], wide[0]]  # index 1 scored highest in the fake, then index 0
    assert out["strategy"] == {"name": "xrerank", "candidates": len(wide), "reranked": len(wide), "parse_failure": False, "error": None, "calls": 1, "latency_s": out["strategy"]["latency_s"], "per_source_cap": 0}
    assert json.loads(calls[0].content)["top_n"] == 2 and len(json.loads(calls[0].content)["documents"]) == len(wide)
    failing = RetrievalStrategies(r, chat=None, candidates=4, rerank=rerank_client([], status=500).rerank).run(base, "xrerank")
    assert failing["strategy"]["parse_failure"] is True and [x["evidence"]["id"] for x in failing["results"]] == wide[:2]
    with pytest.raises(ValueError, match="rerank client"):
        RetrievalStrategies(r, chat=None).run(base, "xrerank")
    assert strategy_for("vector-vista-xrerank64") == ("xrerank", 64) and "vector-vista-route3-xrerank64" in STRATEGY_CONFIGURATIONS


def test_vista_embeddings_with_passage_context_use_their_own_cache_and_prefix_only_passages(dss_layer, tmp_path):
    from scientific_dss_kag.cards import CardDoc, passage_context
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    context = passage_context(r, "title")
    assert context and all(v and "\n" not in v for v in context.values())
    calls = []
    plain = VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors")
    ctx = VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors", context=context, context_name="title")
    assert ctx.cache_path.name.endswith(".ctx-title.json") and ctx.cache_path != plain.cache_path and ctx.query_cache_path == plain.query_cache_path
    req = RetrievalRequest(query="highlighting", mode="hybrid", backend="vista", k=5, layers=["dss"])
    r.retrieve(req, ctx)
    sent = json.loads(calls[0].content)["input"]
    pool = [e for e in r.evidence_for(["dss"]) if e.review_status == "reviewed"]
    assert sent == [f"{context[e.source_id]}\n\n{e.passage}" for e in pool]  # each passage carries its paper's prefix
    text = ctx.cache_path.read_text()
    assert "passage" not in text and not any(v in text for v in context.values())  # vectors and hashes only, never the prefix
    assert not plain.cache_path.exists()  # the plain cache is untouched
    # a changed prefix is re-embedded; an unchanged one is not
    n = len(calls)
    r.retrieve(req, VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors", context=context, context_name="title"))
    assert len(calls) == n  # passages and the query both cached
    changed = {k: v + " (revised)" for k, v in context.items()}
    r.retrieve(req, VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors", context=changed, context_name="title"))
    assert len(calls) == n + 1 and json.loads(calls[-1].content)["input"][0].startswith(next(iter(changed.values()))[:5])
    # paper cards are not prefixed
    card = CardDoc(id="card-x", source_id=pool[0].source_id, source_hash="0" * 64, passage="card text")
    assert ctx._text(card) == "card text"
    with pytest.raises(ValueError):
        VistaEmbeddings(embed_client(calls), cache_dir=tmp_path / "vectors", context=context, context_name="Bad Name")


def test_vista_embeddings_embed_a_corpus_once_under_simultaneous_first_questions(dss_layer, tmp_path):
    import threading
    import time
    dss_layer()
    r = Retriever(domain="groundwater-subsidence")
    evidence = r.evidence_for(["dss", "domain"])
    calls = []
    client = embed_client(calls)
    slow_embed = client.embed

    def embed(texts, timeout=None):  # widen the race: a slow model call is when duplicate work used to happen
        time.sleep(0.02)
        return slow_embed(texts)

    client.embed = embed
    embedder = VistaEmbeddings(client, cache_dir=tmp_path / "vectors")
    results, errors, start = [], [], threading.Barrier(8)

    def ask(i):
        start.wait()
        try:
            results.append(embedder.embedding_scores(f"question {i % 2}", evidence, r.corpus_hash)[0])
        except Exception as exc:  # e.g. "dictionary changed size during iteration" while saving the cache
            errors.append(exc)

    threads = [threading.Thread(target=ask, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(results) == 8
    corpus_calls = [c for c in calls if len(json.loads(c.content)["input"]) > 1]
    batches = math.ceil(len(evidence) / EMBED_BATCH)
    assert len(corpus_calls) == batches  # the corpus once, not once per thread
    assert len(calls) == batches + 2      # plus one call per distinct question
    assert len(json.loads(embedder.cache_path.read_text())["rows"]) == len({e.id for e in evidence})
