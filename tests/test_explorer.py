"""explorer.py: the research-question explorer end to end with stand-in models (no network), project and exploration
scoping, usage per call with refunds, editing the breakdown, caps, delete rights and promotion to the review set."""
import json

import pytest
from fastapi.testclient import TestClient

from scientific_dss_kag import domain as domain_mod
from scientific_dss_kag import gate
from scientific_dss_kag.explorer import MAX_FOLLOWUPS, _InFlight
from scientific_dss_kag.inference import ChatReply
from scientific_dss_kag.repository import import_file_domain, import_file_layer
from scientific_dss_kag.service_api import Limits, ServiceModels, create_service_app
from scientific_dss_kag.store import MemoryStore
from test_service_api import FakeEmbedder, HeaderAuth, as_, fake_rerank

QUESTION = "What methods are used to model where mosquitoes occur, and how are they validated?"


class Down(Exception):
    pass


class ExplorerChat:
    """Plans two parts with facets, answers a part by citing its first and last passage, composes from what parts cited."""
    def __init__(self):
        self.calls, self.fail = [], None

    def __call__(self, messages, max_tokens=1500, timeout=None):
        system = messages[0]["content"]
        kind = "plan" if "You plan how to answer" in system else "compose" if "answers to its parts" in system else "answer"
        self.calls.append(kind)
        if kind == self.fail:
            raise Down("endpoint down")
        if kind == "plan":
            return ChatReply(json.dumps({"axis": "kinds of methods", "parts": [
                {"label": "Habitat models", "question": "How do presence-background habitat models estimate where mosquitoes occur?",
                 "facets": ["What predictors do habitat models need?", "What are the limits of habitat models?"]},
                {"label": "Validation", "question": "How are mosquito occurrence models validated across space?", "facets": ["What biases affect validation?"]}]}),
                "stop", "fake")
        if kind == "compose":
            allowed = json.loads(system.rsplit("Every evidence ID must be one of: ", 1)[1])
            return ChatReply(json.dumps({"status": "answered", "answer": " ".join(f"Overview point [{e}]." for e in allowed), "gaps": []}), "stop", "fake")
        ids = [e["id"] for e in json.loads(messages[1]["content"])["evidence"]]
        return ChatReply(json.dumps({"status": "answered", "answer": f"A part finding [{ids[0]}]. Another [{ids[-1]}].", "gaps": [], "uncertainties": []}),
                         "stop", "fake")


def _cards(store, project, domain):
    sources = store.document(project, domain, "corpus.json")["sources"]
    return {"cards": [{"source_id": s["id"], "title": s.get("title"), "summary": f"Summary of {s.get('title')}.", "review_status": "candidate",
                       "findings": [{"label": f"{s.get('title')} finding about mosquito habitat validation", "passage_ids": []}],
                       "keywords": ["mosquito"], "method_setting": ""} for s in sources]}


@pytest.fixture
def env(tmp_path):
    store = MemoryStore()
    store.create_project("team-a", "Team A", "alice")
    store.set_member("team-a", "max", "member", "alice")
    store.set_member("team-a", "mia", "member", "alice")
    store.create_project("team-b", "Team B", "bob")
    for name in domain_mod.builtin_layers():
        import_file_layer(store, name)
    import_file_domain(store, "team-a", "vector-borne-disease", domain_id="vbd")
    import_file_domain(store, "team-b", "vector-borne-disease", domain_id="vbd-b")
    for project, domain in (("team-a", "vbd"), ("team-b", "vbd-b")):
        store.set_domain_status(project, domain, "published", "alice" if project == "team-a" else "bob")
        store.put_document(project, domain, "cards.json", _cards(store, project, domain))
    chat = ExplorerChat()
    models = ServiceModels(answer_chat=chat, embedder=FakeEmbedder(), rerank=fake_rerank, answer_model="fake", transport_error=Down)
    limits = Limits(user_daily=100, project_daily=1000, in_depth_user_daily=4, upload_bytes=1024 * 1024, uploads_per_domain=3)
    limits.explore_user_daily = 30
    app = create_service_app(store=store, authenticator=HeaderAuth(), models=models, upload_dir=tmp_path / "uploads", limits=limits, project_creators={"alice"})
    return TestClient(app), store, chat, limits


def _planned(client, user="max", question=QUESTION, domain="vbd"):
    created = client.post(f"/domains/{domain}/explorations", json={"question": question}, headers=as_(user))
    assert created.status_code == 201, created.text
    eid = created.json()["id"]
    planned = client.post(f"/domains/{domain}/explorations/{eid}/plan", headers=as_(user))
    assert planned.status_code == 200, planned.text
    return eid, planned.json()


def test_explore_end_to_end(env):
    client, store, chat, _ = env
    eid, view = _planned(client)
    assert view["axis"] == "kinds of methods" and view["status"] == "planned" and [p["label"] for p in view["parts"]] == ["Habitat models", "Validation"]
    first = view["parts"][0]["id"]

    attached = client.post(f"/domains/vbd/explorations/{eid}/parts/{first}/notes", json={"count": 3}, headers=as_("max")).json()
    papers = attached["parts"][0]["attached"]
    assert len(papers) == 3 and all(p["title"] and p["summary"] and p["cited"] is None for p in papers)
    assert chat.calls == ["plan"]  # attaching makes no generation call

    for part in view["parts"]:
        out = client.post(f"/domains/vbd/explorations/{eid}/parts/{part['id']}/answer", headers=as_("max"))
        assert out.status_code == 200, out.text
    parts = {p["id"]: p for p in out.json()["parts"]}
    assert all(p["status"] == "answered" and p["answer"] and p["cited"] for p in parts.values())
    assert all(a["cited"] in (True, False) for a in parts[first]["attached"])  # each attached paper is marked cited or not
    assert chat.calls == ["plan", "answer", "answer"]

    expanded = client.post(f"/domains/vbd/explorations/{eid}/parts/{first}/expand", headers=as_("max")).json()
    subs = [p for p in expanded["parts"] if p["parent_id"] == first and p["kind"] == "subpart"]
    assert [s["question"] for s in subs] == ["What predictors do habitat models need?", "What are the limits of habitat models?"]
    assert client.post(f"/domains/vbd/explorations/{eid}/parts/{subs[0]['id']}/expand", headers=as_("max")).status_code == 422  # one level only

    fu = client.post(f"/domains/vbd/explorations/{eid}/parts/{first}/followups", json={"question": "Which predictor matters most?"}, headers=as_("max")).json()
    follow = [p for p in fu["parts"] if p["kind"] == "followup"]
    assert len(follow) == 1 and follow[0]["status"] == "answered" and follow[0]["parent_id"] == first

    ov = client.post(f"/domains/vbd/explorations/{eid}/overview", headers=as_("max")).json()
    cited_by_parts = {e for p in parts.values() for e in p["cited"]}
    assert ov["overview"] and set(ov["overview_cited"]) <= cited_by_parts and ov["parts"]  # parts stay alongside the overview
    assert set(ov["citations"]) >= cited_by_parts and all(c["title"] and "passage" not in c for c in ov["citations"].values())

    reopened = client.get(f"/domains/vbd/explorations/{eid}", headers=as_("mia")).json()  # every member can see it
    assert reopened["id"] == eid and reopened["can_delete"] is False
    assert [e["id"] for e in client.get("/domains/vbd/explorations", headers=as_("mia")).json()["explorations"]] == [eid]
    actions = [r["action"] for r in store.audit_rows if r["action"].startswith("explore.")]
    assert {"explore.create", "explore.plan", "explore.answer", "explore.expand", "explore.followup", "explore.overview"} <= set(actions)
    assert all(QUESTION not in json.dumps(r["detail"]) for r in store.audit_rows)  # audit rows hold no question text


def test_promote_makes_an_unreviewed_research_question_once(env):
    client, store, _, _ = env
    eid, view = _planned(client)
    first = client.post(f"/domains/vbd/explorations/{eid}/promote", headers=as_("max"))
    assert first.status_code == 200 and first.json()["created"] is True
    qid = first.json()["question_id"]
    root = store.question("team-a", "vbd", qid)
    assert root["question_set"] == "research" and root["origin"] == "human" and root["case"]["query"] == QUESTION
    assert root["case"]["proposed_by"] == "max" and len(root["case"]["children"]) == 2
    child = store.question("team-a", "vbd", root["case"]["children"][0])
    assert child["case"]["parent"] == qid and child["case"]["kind"] == "Habitat models" and "answer" not in json.dumps(child["case"]).lower()
    merged = gate.merge_reviews(store.domain_questions("team-a", "vbd"), store.question_reviews("team-a", "vbd"))
    assert qid in merged["pending"] and qid not in [c["id"] for c in merged["accepted"]]  # unreviewed until a reviewer accepts it
    again = client.post(f"/domains/vbd/explorations/{eid}/promote", headers=as_("max")).json()
    assert again == {"question_id": qid, "created": False}
    other, _ = _planned(client, user="mia")
    dup = client.post(f"/domains/vbd/explorations/{other}/promote", headers=as_("mia"))
    assert dup.status_code == 409 and dup.json()["detail"]["question_id"] == qid


def test_explorations_are_scoped_to_project_domain_and_id(env):
    client, store, _, _ = env
    eid, view = _planned(client)
    pid = view["parts"][0]["id"]
    b_eid, b_view = _planned(client, user="bob", domain="vbd-b")
    base = f"/domains/vbd/explorations/{eid}"
    # a non-member sees nothing
    for method, path in (("get", "/domains/vbd/explorations"), ("get", base), ("post", base + "/plan"), ("post", f"{base}/parts/{pid}/answer"),
                         ("post", f"{base}/promote"), ("delete", base)):
        assert getattr(client, method)(path, headers=as_("bob")).status_code == 404
    # another project's exploration id through this project's domain finds nothing, and so does a part id of another exploration
    assert client.get(f"/domains/vbd/explorations/{b_eid}", headers=as_("max")).status_code == 404
    assert client.post(f"/domains/vbd/explorations/{b_eid}/plan", headers=as_("max")).status_code == 404
    assert client.post(f"{base}/parts/{b_view['parts'][0]['id']}/answer", headers=as_("max")).status_code == 404
    assert client.get("/domains/vbd/explorations/not-an-id", headers=as_("max")).status_code == 404


def test_members_need_a_published_domain(env):
    client, store, _, _ = env
    store.set_domain_status("team-a", "vbd", "review", "alice")
    assert client.post("/domains/vbd/explorations", json={"question": QUESTION}, headers=as_("max")).status_code == 404
    assert client.post("/domains/vbd/explorations", json={"question": QUESTION}, headers=as_("alice")).status_code == 201


def test_usage_is_reserved_per_call_and_given_back_on_endpoint_failure(env):
    client, store, chat, limits = env
    eid, view = _planned(client)
    assert store.usage(username="max", kind="explore") == 1
    chat.fail = "answer"
    pid = view["parts"][0]["id"]
    failed = client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/answer", headers=as_("max")).json()
    part = next(p for p in failed["parts"] if p["id"] == pid)
    assert part["status"] == "failed" and store.usage(username="max", kind="explore") == 1  # the failed call was given back
    chat.fail = "plan"
    assert client.post(f"/domains/vbd/explorations/{eid}/plan", headers=as_("max")).status_code == 503
    assert store.usage(username="max", kind="explore") == 1
    chat.fail = None
    limits.explore_user_daily = 2
    assert client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/answer", headers=as_("max")).status_code == 200
    blocked = client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/answer", headers=as_("max"))
    assert blocked.status_code == 429 and blocked.json()["detail"]["code"] == "daily_limit"
    assert next(p for p in client.get(f"/domains/vbd/explorations/{eid}", headers=as_("max")).json()["parts"] if p["id"] == pid)["status"] == "answered"


def test_editing_the_breakdown(env):
    client, _, _, _ = env
    eid, view = _planned(client)
    first, second = view["parts"]
    client.post(f"/domains/vbd/explorations/{eid}/parts/{first['id']}/answer", headers=as_("max"))
    client.post(f"/domains/vbd/explorations/{eid}/parts/{first['id']}/expand", headers=as_("max"))
    body = {"parts": [{"id": first["id"], "label": "Habitat", "question": "How do habitat models handle sampling bias?", "facets": []},
                      {"label": "Costs", "question": "What do mosquito surveys cost?"}]}
    edited = client.put(f"/domains/vbd/explorations/{eid}/parts", json=body, headers=as_("max")).json()
    tops = [p for p in edited["parts"] if p["kind"] == "part"]
    assert [p["label"] for p in tops] == ["Habitat", "Costs"]
    assert tops[0]["id"] == first["id"] and tops[0]["status"] == "stale" and tops[0]["answer"] is None and tops[0]["attached"] == []
    assert not [p for p in edited["parts"] if p["parent_id"] == first["id"]]  # its sub-parts went with the old question
    assert second["id"] not in [p["id"] for p in edited["parts"]]  # the removed part is gone
    too_many = {"parts": [{"question": f"Question number {i} about mosquitoes?"} for i in range(6)]}
    assert client.put(f"/domains/vbd/explorations/{eid}/parts", json=too_many, headers=as_("max")).status_code == 422


def test_caps_and_delete_rights(env):
    client, store, _, _ = env
    eid, view = _planned(client)
    pid = view["parts"][0]["id"]
    for i in range(MAX_FOLLOWUPS):
        assert client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/followups", json={"question": f"Follow-up {i}?"}, headers=as_("max")).status_code == 200
    assert client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/followups", json={"question": "One more?"}, headers=as_("max")).status_code == 429
    long_question = {"question": "x" * 1001}
    assert client.post("/domains/vbd/explorations", json=long_question, headers=as_("max")).status_code == 422
    assert client.delete(f"/domains/vbd/explorations/{eid}", headers=as_("mia")).status_code == 403
    assert client.delete(f"/domains/vbd/explorations/{eid}", headers=as_("alice")).status_code == 200  # a project admin may
    assert client.get(f"/domains/vbd/explorations/{eid}", headers=as_("max")).status_code == 404
    own, _ = _planned(client, user="mia")
    assert client.delete(f"/domains/vbd/explorations/{own}", headers=as_("mia")).status_code == 200


def test_removing_an_attached_paper(env):
    client, _, _, _ = env
    eid, view = _planned(client)
    pid = view["parts"][0]["id"]
    papers = client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/notes", json={}, headers=as_("max")).json()["parts"][0]["attached"]
    out = client.patch(f"/domains/vbd/explorations/{eid}/parts/{pid}", json={"remove_paper": papers[0]["source_id"]}, headers=as_("max")).json()
    assert [a["source_id"] for a in out["parts"][0]["attached"]] == [a["source_id"] for a in papers[1:]]


def test_in_flight_cap():
    cap = _InFlight(2)
    assert cap.acquire("u") and cap.acquire("u") and not cap.acquire("u") and cap.acquire("v")
    cap.release("u")
    assert cap.acquire("u")


def test_attaching_makes_no_embedding_call(env, monkeypatch):
    client, store, chat, _ = env
    eid, view = _planned(client)
    pid = view["parts"][0]["id"]
    calls = []
    monkeypatch.setattr(FakeEmbedder, "embedding_scores", lambda self, q, ev, h: calls.append(len(ev)) or ({}, []))
    out = client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/notes", json={"count": 3}, headers=as_("max"))
    assert out.status_code == 200 and len(out.json()["parts"][0]["attached"]) == 3
    assert calls == []  # cards are re-scored directly; the slow embedding step is skipped


def test_attaching_reports_a_failed_rerank(tmp_path):
    from scientific_dss_kag.service_api import ServiceModels
    store = MemoryStore()
    store.create_project("team-a", "Team A", "alice")
    for name in domain_mod.builtin_layers():
        import_file_layer(store, name)
    import_file_domain(store, "team-a", "vector-borne-disease", domain_id="vbd")
    store.set_domain_status("team-a", "vbd", "published", "alice")
    store.put_document("team-a", "vbd", "cards.json", _cards(store, "team-a", "vbd"))

    def broken_rerank(query, documents, top_n=None):
        raise RuntimeError("pod busy")

    models = ServiceModels(answer_chat=ExplorerChat(), embedder=FakeEmbedder(), rerank=broken_rerank, answer_model="fake", transport_error=Down)
    client = TestClient(create_service_app(store=store, authenticator=HeaderAuth(), models=models, upload_dir=tmp_path / "u", project_creators=set()))
    eid, view = _planned(client, user="alice")
    out = client.post(f"/domains/vbd/explorations/{eid}/parts/{view['parts'][0]['id']}/notes", json={}, headers=as_("alice"))
    assert out.status_code == 503 and out.json()["detail"]["code"] == "search_unavailable"


def test_attached_papers_carry_descriptors_gated_by_their_own_documents_checks(env):
    client, store, _, _ = env
    doc = store.document("team-a", "vbd", "cards.json")
    origin = {"design": {"model": "m", "prompt_sha256": "p"}}
    for card in doc["cards"]:
        card.update({"venue": "Malaria Journal", "countries": ["KE", "GB"], "first_author_country": "KE", "design": "modelling or simulation",
                     "descriptors_origin": origin})
    store.put_document("team-a", "vbd", "cards.json", doc)
    eid, view = _planned(client)
    pid = view["parts"][0]["id"]
    papers = client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/notes", json={"count": 3}, headers=as_("max")).json()["parts"][0]["attached"]
    assert papers and all(p["venue"] == "Malaria Journal" and p["countries"] == ["KE", "GB"] and p["first_author_country"] == "KE" for p in papers)
    assert all("design" not in p and "quality" not in p for p in papers)  # not checked yet: left out of the response
    store.put_document("team-a", "vbd", "cards.json", {**doc, "descriptors_checked": {"design": {"passed": True, "model": "m", "prompt_sha256": "p"}}})
    again = client.get(f"/domains/vbd/explorations/{eid}", headers=as_("max")).json()["parts"][0]["attached"]
    assert all(p["design"] == "modelling or simulation" for p in again)
    assert all("_checked" not in p for p in again)
