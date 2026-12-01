"""Service store and database-backed domains: project scoping, layer visibility, the domain cache, and the migration check
that a domain loaded from the store retrieves exactly what the file-backed domain does."""
import os
import pytest

from scientific_dss_kag import domain as domain_mod
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.repository import DomainCache, StoreRepository, import_file_domain, import_file_layer
from scientific_dss_kag.retrieval import Retriever
from scientific_dss_kag.store import MemoryStore, NotFound, StoreError


@pytest.fixture
def store():
    s = MemoryStore()
    s.create_project("team-a", "Team A", "alice")
    s.create_project("team-b", "Team B", "bob")
    return s


def test_project_creator_is_admin_and_members_are_scoped(store):
    assert store.role("team-a", "alice") == "admin"
    assert store.role("team-b", "alice") is None
    store.set_member("team-a", "carol", "reviewer", "alice")
    assert store.memberships("carol") == {"team-a": "reviewer"}
    with pytest.raises(StoreError):
        store.set_member("team-a", "dave", "owner", "alice")
    with pytest.raises(StoreError):
        store.remove_member("team-a", "alice", "alice")  # the last admin stays


def test_ids_are_validated(store):
    for bad in ("../etc", "Team", "", "a" * 61, None):
        with pytest.raises(StoreError):
            store.create_project(bad, "x", "alice")
    with pytest.raises(StoreError):
        store.create_project("team-c", "x", "bad user name")


def test_domain_reads_require_the_owning_project(store):
    store.create_domain("team-a", "gw", "Groundwater", "alice")
    store.put_document("team-a", "gw", "domain.json", {"name": "gw"})
    assert store.domain_project("gw") == "team-a"
    assert store.domain("team-b", "gw") is None
    with pytest.raises(NotFound):
        store.document("team-b", "gw", "domain.json")
    with pytest.raises(NotFound):
        store.put_document("team-b", "gw", "domain.json", {})
    with pytest.raises(StoreError):
        store.put_document("team-a", "gw", "secrets.json", {})


def test_corpus_writes_bump_the_version(store):
    store.create_domain("team-a", "gw", "Groundwater", "alice")
    store.put_document("team-a", "gw", "corpus.json", {"sources": [], "evidence": []})
    store.put_document("team-a", "gw", "corpus.json", {"sources": [], "evidence": []})
    assert store.domain("team-a", "gw")["corpus_version"] == 2


def test_project_layers_are_invisible_to_other_projects(store):
    store.create_layer("shared-one")
    store.create_layer("private-one", "team-a")
    assert store.layer_names("team-a") == ["private-one", "shared-one"]
    assert store.layer_names("team-b") == ["shared-one"]
    store.put_layer_document("private-one", "layer.json", {"name": "private-one"})
    assert StoreRepository(store, "team-b").layer_document("private-one", "layer.json") is None


def test_layer_with_local_text_cannot_be_shared(store, tmp_path, monkeypatch):
    # A user-local part (copyrighted text under DSS_DATA_DIR) forces a project-scoped import.
    layer = tmp_path / "data" / "knowledge" / "dss"
    layer.mkdir(parents=True)
    (layer / "layer.json").write_text('{"name": "dss"}')
    (layer / "corpus.json").write_text('{"sources": [], "evidence": []}')
    monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(ValueError):
        import_file_layer(store, "dss")
    assert import_file_layer(store, "dss", project_id="team-a") == "dss"


def test_service_mode_needs_an_explicit_domain(store):
    with domain_mod.use_repository(StoreRepository(store, "team-a")):
        with pytest.raises(ValueError):
            domain_mod.domain_name(None)
        assert domain_mod.available_domains() == []


@pytest.fixture
def imported(store):
    for name in domain_mod.builtin_layers():
        import_file_layer(store, name)  # built-in parts only (DSS_DATA_DIR is isolated): redistributable, so shared
    import_file_domain(store, "team-a", "vector-borne-disease", domain_id="vbd")
    return store


@pytest.mark.parametrize("query,mode", [("mosquito habitat suitability under climate change", "hybrid"),
                                        ("which datasets record dengue cases", "lexical")])
def test_database_domain_retrieves_exactly_like_the_file_domain(imported, query, mode):
    request = RetrievalRequest(query=query, mode=mode, k=5)
    from_files = Retriever(domain="vector-borne-disease").retrieve(request)
    from_store = DomainCache(imported).get("team-a", "vbd")
    with domain_mod.use_repository(StoreRepository(imported, "team-a")):
        result = from_store.retrieve(request)
    assert from_store.corpus_hash == Retriever(domain="vector-borne-disease").corpus_hash
    assert [r["evidence"]["id"] for r in result["results"]] == [r["evidence"]["id"] for r in from_files["results"]]
    assert [round(r["score"], 9) for r in result["results"]] == [round(r["score"], 9) for r in from_files["results"]]


def test_domain_cache_reuses_and_rebuilds(imported):
    built = []
    cache = DomainCache(imported, size=2, factory=lambda domain: built.append(domain) or object())
    first = cache.get("team-a", "vbd")
    assert cache.get("team-a", "vbd") is first and built == ["vbd"]
    imported.put_document("team-a", "vbd", "corpus.json", imported.document("team-a", "vbd", "corpus.json"))
    assert cache.get("team-a", "vbd") is not first and built == ["vbd", "vbd"]
    with pytest.raises(NotFound):
        cache.get("team-b", "vbd")


def test_jobs_audit_usage_and_tokens(store):
    store.create_domain("team-a", "gw", "Groundwater", "alice")
    job = store.create_job("team-a", "gw", "process", {"steps": ["extract"]}, "alice")
    assert store.job("team-b", job["id"]) is None
    claimed = store.claim_job()
    assert claimed["id"] == job["id"] and claimed["state"] == "running" and store.claim_job() is None
    store.update_job(job["id"], state="done", progress={"extract": 3})
    assert store.job("team-a", job["id"])["progress"] == {"extract": 3}
    assert any(a["action"] == "job.create" for a in store.audit_rows)
    assert store.add_usage("alice", "team-a", "tejas") == 1 and store.add_usage("alice", "team-a", "tejas", 2) == 3
    assert store.usage(username="alice") == 3 and store.usage(username="bob") == 0
    store.put_user_token("alice", b"ciphertext")
    assert store.user_token("alice") == b"ciphertext"
    store.delete_user_token("alice")
    assert store.user_token("alice") is None


def test_two_reviewer_records(store):
    store.create_domain("team-a", "gw", "Groundwater", "alice")
    store.put_question("team-a", "gw", "q-1", "sentences", "drafted", {"query": "q?"})
    store.record_review("team-a", "gw", "q-1", "alice", "accept")
    store.record_review("team-a", "gw", "q-1", "carol", "edit", edited_case={"query": "q2?"})
    assert {r["reviewer"]: r["decision"] for r in store.question_reviews("team-a", "gw")} == {"alice": "accept", "carol": "edit"}
    with pytest.raises(StoreError):
        store.record_review("team-a", "gw", "q-1", "carol", "edit")
    with pytest.raises(NotFound):
        store.record_review("team-b", "gw", "q-1", "bob", "accept")


@pytest.mark.skipif(not os.environ.get("DSS_TEST_DB_PASSWORD"), reason="set DSS_TEST_DB_PASSWORD to run against a local PostgreSQL with pgvector")
def test_postgres_store_round_trip(monkeypatch):
    from scientific_dss_kag.store import DatabaseSettings, PostgresStore
    pg = PostgresStore(DatabaseSettings(password=os.environ["DSS_TEST_DB_PASSWORD"], port=int(os.environ.get("DSS_TEST_DB_PORT", "5439"))))
    pg.migrate()
    import secrets
    project = "t-" + secrets.token_hex(4)
    pg.create_project(project, "Test", "alice")
    pg.create_domain(project, project + "-d", "D", "alice")
    pg.put_document(project, project + "-d", "domain.json", {"name": "x", "layers": []})
    assert pg.document(project, project + "-d", "domain.json") == {"name": "x", "layers": []}
    assert pg.domain(project, project + "-d")["corpus_version"] == 0
    other = "t-" + secrets.token_hex(4)
    pg.create_project(other, "Other", "bob")
    with pytest.raises(NotFound):
        pg.document(other, project + "-d", "domain.json")
    job = pg.create_job(project, project + "-d", "process", {}, "alice")
    assert pg.job(other, job["id"]) is None
    assert pg.add_usage("alice", project, "tejas") == 1
    assert project + "-d" in pg.domain_ids()
    pg.put_question(project, project + "-d", "rq-1", "research", "drafted", {"query": "q"})   # migration 003 allows the set
    assert pg.question(project, project + "-d", "rq-1")["question_set"] == "research"


def test_reserve_usage_is_one_step_under_simultaneous_requests():
    import threading
    from scientific_dss_kag.store import MemoryStore
    store = MemoryStore()
    results, start = [], threading.Barrier(20)

    def ask():
        start.wait()
        results.append(store.reserve_usage("alice", "team-a", "plain", 1, user_daily=5, project_daily=100))

    threads = [threading.Thread(target=ask) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(None) == 5 and results.count("user") == 15
    assert store.usage(username="alice") == 5  # refused requests record nothing


def test_reserve_usage_names_the_limit_hit():
    from scientific_dss_kag.store import MemoryStore
    store = MemoryStore()
    assert store.reserve_usage("alice", "p", "in_depth", 2, user_daily=10, project_daily=3, kind_daily=4) is None
    assert store.reserve_usage("bob", "p", "plain", 2, user_daily=10, project_daily=3) == "project"
    assert store.reserve_usage("alice", "q", "in_depth", 4, user_daily=10, project_daily=100, kind_daily=4) == "kind"
    assert store.reserve_usage("alice", "q", "plain", 9, user_daily=10, project_daily=100) == "user"
    assert store.usage(username="alice") == 2 and store.usage(username="bob") == 0


@pytest.mark.skipif(not os.environ.get("DSS_TEST_DB_PASSWORD"), reason="set DSS_TEST_DB_PASSWORD to run against a local PostgreSQL with pgvector")
def test_postgres_reserve_usage_under_simultaneous_requests():
    import secrets
    import threading
    from scientific_dss_kag.store import DatabaseSettings, PostgresStore
    pg = PostgresStore(DatabaseSettings(password=os.environ["DSS_TEST_DB_PASSWORD"], port=int(os.environ.get("DSS_TEST_DB_PORT", "5439"))))
    pg.migrate()
    project, user = "t-" + secrets.token_hex(4), "u" + secrets.token_hex(4)
    pg.create_project(project, "Test", user)
    results, start = [], threading.Barrier(12)

    def ask():
        start.wait()
        results.append(pg.reserve_usage(user, project, "plain", 1, user_daily=4, project_daily=100))

    threads = [threading.Thread(target=ask) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(None) == 4 and pg.usage(username=user) == 4


def _exploration_round_trip(store, project, domain, other):
    """Explorations by project, domain and id together; one row per part; claim-while-running; cascade on delete."""
    from scientific_dss_kag.store import StoreError
    record = store.create_exploration(project, domain, "alice", "What kinds of methods are used here?")
    eid = record["id"]
    assert record["status"] == "new" and store.exploration(other, domain, eid) is None and store.exploration(project, "nope", eid) is None
    a, b = "p-" + "a" * 32, "p-" + "b" * 32
    store.put_part(project, domain, eid, {"id": a, "kind": "part", "position": 0, "label": "A", "question": "First part question?", "facets": ["f1"]})
    store.put_part(project, domain, eid, {"id": b, "kind": "subpart", "parent_id": a, "position": 1, "question": "Sub part question?"})
    assert [p["id"] for p in store.exploration_parts(project, domain, eid)] == [a, b]
    assert store.update_part(project, domain, eid, a, unless_status="running", status="running") is True
    assert store.update_part(project, domain, eid, a, unless_status="running", status="running") is False  # already running
    store.update_part(project, domain, eid, a, status="answered", answer="text", cited=["ev-1"], attached=[{"source_id": "s1", "cited": True}])
    part = store.exploration_parts(project, domain, eid)[0]
    assert part["status"] == "answered" and part["cited"] == ["ev-1"] and part["attached"] == [{"source_id": "s1", "cited": True}]
    store.update_exploration(project, domain, eid, axis="kinds of methods", status="planned", overview_cited=["ev-1"])
    assert store.exploration(project, domain, eid)["overview_cited"] == ["ev-1"]
    with pytest.raises(StoreError):
        store.update_exploration(project, domain, eid, status="bogus")
    with pytest.raises(NotFound):
        store.put_part(other, domain, eid, {"id": a, "kind": "part", "question": "Other project question?"})
    assert store.count_explorations(project, domain, "alice") == 1 and [e["id"] for e in store.domain_explorations(project, domain)] == [eid]
    store.delete_parts(project, domain, eid, [b])
    assert [p["id"] for p in store.exploration_parts(project, domain, eid)] == [a]
    store.delete_exploration(project, domain, eid)
    assert store.exploration(project, domain, eid) is None


def test_memory_store_explorations():
    store = MemoryStore()
    store.create_project("p1", "P", "alice"); store.create_project("p2", "Q", "bob")
    store.create_domain("p1", "d1", "D", "alice")
    _exploration_round_trip(store, "p1", "d1", "p2")


@pytest.mark.skipif(not os.environ.get("DSS_TEST_DB_PASSWORD"), reason="set DSS_TEST_DB_PASSWORD to run against a local PostgreSQL with pgvector")
def test_postgres_store_explorations():
    import secrets
    from scientific_dss_kag.store import DatabaseSettings, PostgresStore
    pg = PostgresStore(DatabaseSettings(password=os.environ["DSS_TEST_DB_PASSWORD"], port=int(os.environ.get("DSS_TEST_DB_PORT", "5439"))))
    pg.migrate()
    project, other = "t-" + secrets.token_hex(4), "t-" + secrets.token_hex(4)
    pg.create_project(project, "Test", "alice"); pg.create_project(other, "Other", "bob")
    pg.create_domain(project, project + "-d", "D", "alice")
    _exploration_round_trip(pg, project, project + "-d", other)
    pg.create_layer("t" + secrets.token_hex(4))  # migration 004 lets a layer hold cards.json
    name = [n for n in pg.layer_names(project) if n.startswith("t")][-1]
    pg.put_layer_document(name, "cards.json", {"cards": []})
    assert pg.layer_document(name, "cards.json") == {"cards": []}


def _label_round_trip(store, project, domain):
    store.put_label_check(project, domain, "design", "rita", sample=["dk-a", "dk-b"], seed=7, model="m", prompt_sha256="p")
    store.record_label(project, domain, "design", "dk-a", "review", "rita", "review", "fine")
    store.record_label(project, domain, "design", "dk-a", "review", "rita", "case study")  # a reviewer's later label replaces theirs
    store.record_label(project, domain, "design", "dk-a", "settle", "ravi", "review")
    store.record_label(project, domain, "design", "dk-a", "settle", "rosa", "case study")  # one settled value per paper
    rows = store.label_reviews(project, domain, "design")
    assert [(r["kind"], r["reviewer"], r["value"]) for r in rows] == [("review", "rita", "case study"), ("settle", "rosa", "case study")]
    check = store.label_check(project, domain, "design")
    assert check["sample"] == ["dk-a", "dk-b"] and check["shown"] is False and check["model"] == "m"
    store.put_label_check(project, domain, "design", "ravi", sample=["dk-a", "dk-b"], seed=7, model="m", prompt_sha256="p", shown=True, report={"passed": True})
    assert store.label_check(project, domain, "design")["shown"] is True and len(store.label_reviews(project, domain, "design")) == 2
    store.put_label_check(project, domain, "design", "rita", sample=["dk-c"], seed=7, model="m", prompt_sha256="p2", clear_reviews=True)
    assert store.label_reviews(project, domain, "design") == [] and store.label_check(project, domain, "design")["sample"] == ["dk-c"]
    with pytest.raises(StoreError):
        store.put_label_check(project, domain, "colour", "rita", sample=[], seed=7, model="m", prompt_sha256="p")
    with pytest.raises(StoreError):
        store.record_label(project, domain, "design", "bad id!", "review", "rita", "review")


def test_label_checks_in_memory():
    from scientific_dss_kag.store import MemoryStore
    store = MemoryStore()
    store.create_project("team-a", "A", "alice")
    store.create_domain("team-a", "gw", "GW", "alice")
    _label_round_trip(store, "team-a", "gw")
    with pytest.raises(NotFound):
        store.record_label("team-a", "gw", "quality", "dk-a", "review", "rita", "yes")  # no check drawn for that field


@pytest.mark.skipif(not os.environ.get("DSS_TEST_DB_PASSWORD"), reason="set DSS_TEST_DB_PASSWORD to run against a local PostgreSQL with pgvector")
def test_label_checks_in_postgres():
    import secrets
    from scientific_dss_kag.store import DatabaseSettings, PostgresStore
    pg = PostgresStore(DatabaseSettings(password=os.environ["DSS_TEST_DB_PASSWORD"], port=int(os.environ.get("DSS_TEST_DB_PORT", "5439"))))
    pg.migrate()
    project = "t-" + secrets.token_hex(4)
    pg.create_project(project, "Test", "alice")
    pg.create_domain(project, project + "-d", "D", "alice")
    _label_round_trip(pg, project, project + "-d")
