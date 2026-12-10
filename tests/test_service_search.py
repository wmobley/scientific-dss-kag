"""POST /domains/{id}/search: passages with ids, years and a corpus version, no chat call, no answer, its own daily count,
and no query text in the audit (spec: docs/design/2026-12-10-wildfire-recovery-literature-domain.md, section 6)."""
import pytest
from fastapi.testclient import TestClient

from scientific_dss_kag import domain as domain_mod
from scientific_dss_kag.repository import import_file_domain, import_file_layer
from scientific_dss_kag.service_api import Limits, ServiceModels, create_service_app
from scientific_dss_kag.store import MemoryStore
from test_service_api import FakeEmbedder, HeaderAuth, as_, fake_rerank

QUERY = {"query": "mosquito habitat and breeding sites"}


class NoChat:
    """Fails the test if the search route ever calls the chat model."""
    calls = 0

    def __call__(self, *args, **kwargs):
        NoChat.calls += 1
        raise AssertionError("the search route must not call the chat model")


def make(tmp_path, embedder=None, **limits):
    store = MemoryStore()
    store.create_project("team-a", "Team A", "alice")
    store.set_member("team-a", "max", "member", "alice")
    store.create_project("team-b", "Team B", "bob")
    for name in domain_mod.builtin_layers():
        import_file_layer(store, name)
    import_file_domain(store, "team-a", "vector-borne-disease", domain_id="vbd")
    NoChat.calls = 0
    models = ServiceModels(answer_chat=NoChat(), embedder=embedder or FakeEmbedder(), rerank=fake_rerank, answer_model="fake")
    caps = {"user_daily": 5, "project_daily": 100, "in_depth_user_daily": 4, "upload_bytes": 1024, "uploads_per_domain": 3,
            "search_user_daily": 3, **limits}
    app = create_service_app(store=store, authenticator=HeaderAuth(), models=models, upload_dir=tmp_path / "u", limits=Limits(**caps))
    return TestClient(app), store


def test_a_member_gets_passages_with_ids_years_and_a_corpus_version(tmp_path):
    client, store = make(tmp_path)
    response = client.post("/domains/vbd/search", json={**QUERY, "k": 4}, headers=as_("alice"))
    assert response.status_code == 200
    body = response.json()
    assert len(body["corpus_version"]) == 16 and body["mode"] == "vector-vista-xrerank64-cap1"
    assert 1 <= len(body["results"]) <= 4
    first = body["results"][0]
    assert first["passage_id"] and first["source_id"] and "year" in first and first["support"] == "full_text"
    assert NoChat.calls == 0 and "answer" not in body
    # the same corpus gives the same version
    again = client.post("/domains/vbd/search", json=QUERY, headers=as_("alice")).json()
    assert again["corpus_version"] == body["corpus_version"]


def test_a_found_passage_can_be_fetched_by_its_id(tmp_path):
    client, _ = make(tmp_path)
    hit = client.post("/domains/vbd/search", json=QUERY, headers=as_("alice")).json()["results"][0]
    passage = client.get(f"/domains/vbd/passages/{hit['passage_id']}", headers=as_("alice"))
    assert passage.status_code == 200


def test_non_members_and_unpublished_domains_are_hidden(tmp_path):
    client, _ = make(tmp_path)
    assert client.post("/domains/vbd/search", json=QUERY, headers=as_("bob")).status_code == 404
    assert client.post("/domains/vbd/search", json=QUERY, headers=as_("max")).status_code == 404  # draft, member role
    assert client.post("/domains/vbd/search", json=QUERY).status_code == 401


def test_k_and_query_length_are_bounded(tmp_path):
    client, _ = make(tmp_path)
    for body in ({**QUERY, "k": 0}, {**QUERY, "k": 21}, {"query": "ab"}, {"query": "x" * 501}):
        assert client.post("/domains/vbd/search", json=body, headers=as_("alice")).status_code == 422


def test_searches_have_their_own_daily_count_and_leave_the_answer_allowance_alone(tmp_path):
    client, store = make(tmp_path, search_user_daily=3, user_daily=1)
    for _ in range(3):
        assert client.post("/domains/vbd/search", json=QUERY, headers=as_("alice")).status_code == 200
    limited = client.post("/domains/vbd/search", json=QUERY, headers=as_("alice"))
    assert limited.status_code == 429 and limited.json()["detail"]["code"] == "daily_limit"
    assert store.usage(username="alice", kind="search") == 3
    # three searches against a user allowance of one: a question is still allowed
    from scientific_dss_kag.store import _limit_hit
    assert _limit_hit(store.usage, "alice", "team-a", "plain", 1, 1, 100, None) is None


def test_a_failed_search_gives_the_count_back(tmp_path):
    class Broken(FakeEmbedder):
        def embedding_scores(self, query, evidence, corpus_hash):
            raise RuntimeError("search models down")

    client, store = make(tmp_path, embedder=Broken())
    response = client.post("/domains/vbd/search", json=QUERY, headers=as_("alice"))
    assert response.status_code == 503 and response.json()["detail"]["code"] == "search_unavailable"
    assert store.usage(username="alice", kind="search") == 0


def test_a_domain_without_vectors_is_refused_and_not_counted(tmp_path, monkeypatch):
    class Unprepared(FakeEmbedder):
        def missing_count(self, evidence):
            return 10_000

    monkeypatch.setenv("DSS_MAX_INLINE_EMBED", "256")
    client, store = make(tmp_path, embedder=Unprepared())
    response = client.post("/domains/vbd/search", json=QUERY, headers=as_("alice"))
    assert response.status_code == 503 and response.json()["detail"]["code"] == "index_not_ready"
    assert store.usage(username="alice", kind="search") == 0


def test_the_audit_records_the_search_without_the_query(tmp_path):
    client, store = make(tmp_path)
    client.post("/domains/vbd/search", json=QUERY, headers=as_("alice"))
    rows = [a for a in store.audit_rows if a["action"] == "search"]
    assert rows and rows[-1]["detail"]["domain"] == "vbd" and "query" not in rows[-1]["detail"]
    assert "mosquito" not in str(rows[-1])


@pytest.mark.parametrize("path", ["/domains/{domain_id}/search"])
def test_the_route_requires_sign_in(tmp_path, path):
    from scientific_dss_kag.auth import route_requires_sign_in
    client, _ = make(tmp_path)
    route = next(r for r in client.app.routes if getattr(r, "path", None) == path)
    assert route_requires_sign_in(route)
