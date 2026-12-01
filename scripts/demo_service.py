"""Serve the Domain Evidence service with seeded in-memory data and no real models: the development harness for the
interface (docs/design/2026-12-01-react-interface.md) and the source of its test fixtures.

    uv run python scripts/demo_service.py            # http://127.0.0.1:8099/app/?as=alice
    DEMO_PORT=8100 uv run python scripts/demo_service.py

Everyone is signed in as whoever the request names (the `as` query parameter on a loopback address becomes the
interface's development sign-in; `alice` is the project admin, `rita` a reviewer, `max` a member). Nothing touches the
network or a database. The interface itself must have been built (`cd ui && npm run build`), or run the Vite dev server
with DSS_API_URL=http://127.0.0.1:8099.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from fastapi.testclient import TestClient  # noqa: E402

from scientific_dss_kag import domain as domain_mod  # noqa: E402
from scientific_dss_kag.auth import Principal  # noqa: E402
from scientific_dss_kag.repository import import_file_domain, import_file_layer  # noqa: E402
from scientific_dss_kag.service_api import Limits, ServiceModels, create_service_app  # noqa: E402
from scientific_dss_kag.store import MemoryStore  # noqa: E402
from test_explorer import ExplorerChat, _cards  # noqa: E402
from test_service_api import FakeEmbedder, fake_rerank  # noqa: E402

PORT = int(os.environ.get("DEMO_PORT", "8099"))
QUESTION = "What methods are used to model where mosquitoes occur, and how are they validated?"


class AnyoneNamed:
    """The request's x-dev-user header or Bearer token names the person; without either, alice."""

    def principal(self, request):
        name = request.headers.get("x-dev-user") or request.headers.get("authorization", "").removeprefix("Bearer ").strip() or "alice"
        return Principal(name.split()[0][:40] or "alice", "demo")


def build():
    store = MemoryStore()
    store.create_project("gw-team", "Groundwater team", "alice")
    store.set_member("gw-team", "rita", "reviewer", "alice")
    store.set_member("gw-team", "max", "member", "alice")
    store.set_member("gw-team", "mia", "member", "alice")
    for name in domain_mod.builtin_layers():
        try:
            import_file_layer(store, name)
        except ValueError:  # a layer whose text is user-local in this checkout (copyrighted): not needed for the demo
            continue
    import_file_domain(store, "gw-team", "vector-borne-disease", domain_id="vbd")
    store.set_domain_status("gw-team", "vbd", "published", "alice")
    store.put_document("gw-team", "vbd", "cards.json", _cards(store, "gw-team", "vbd"))
    import_file_domain(store, "gw-team", "vector-borne-disease", domain_id="gw-draft")
    doc = store.document("gw-team", "gw-draft", "domain.json")
    store.put_document("gw-team", "gw-draft", "domain.json", {**doc, "title": "Groundwater subsidence (draft)"})
    doc = store.document("gw-team", "vbd", "domain.json")
    store.put_document("gw-team", "vbd", "domain.json", {**doc, "coverage": {"ingested": 9, "cited": 12, "missing": ["x", "y", "z"]}})
    store.put_question("gw-team", "vbd", "q-s-1", "sentences", "drafted", {"query": "Where do Aedes mosquitoes breed in cities?", "rubric": "Standing water in containers."})
    store.put_question("gw-team", "vbd", "q-s-2", "sentences", "drafted", {"query": "Which temperature range limits dengue transmission?", "rubric": "Roughly 18 to 34 degrees C."})
    store.put_question("gw-team", "vbd", "q-p-1", "paragraphs", "drafted", {"query": "How do habitat suitability models use climate data?", "rubric": "Temperature and rainfall predictors drive presence-background models."})
    store.put_question("gw-team", "vbd", "q-r-1", "research", "drafted", {"query": QUESTION, "section": "2", "expected_sources": ["a", "b", "c"], "cited_not_ingested": 2,
                                                                          "linked_questions": {"paragraph": [{"id": "q-p-1", "query": "How do habitat suitability models use climate data?"}],
                                                                                               "sentence": [{"id": "q-s-1", "query": "Where do Aedes mosquitoes breed in cities?"}]}})
    store.put_question("gw-team", "vbd", "q-r-1a", "research", "drafted", {"query": "What predictors do habitat models need?", "parent": "q-r-1", "kind": "subsection", "section": "2.1"})
    store.put_question("gw-team", "vbd", "q-r-1b", "research", "drafted", {"query": "How are models validated across space?", "parent": "q-r-1", "kind": "subsection", "section": "2.2"})
    store.put_question("gw-team", "vbd", "q-h-1", "human", "human", {"query": "Does land use change explain outbreaks?", "rubric": "Partly; deforestation edges matter."})
    store.record_benchmark_run("gw-team", "vbd", {"search": "plain"}, {}, [{"case_id": "q-s-1", "verdict": "agrees", "source_recall": 1.0}])

    models = ServiceModels(answer_chat=ExplorerChat(), embedder=FakeEmbedder(), rerank=fake_rerank, answer_model="fake")
    limits = Limits(user_daily=1000, project_daily=10000, in_depth_user_daily=400, upload_bytes=1024 * 1024, uploads_per_domain=30)
    limits.explore_user_daily = 300
    upload_dir = Path(tempfile.mkdtemp()) / "uploads"
    app = create_service_app(store=store, authenticator=AnyoneNamed(), models=models, upload_dir=upload_dir, limits=limits, project_creators={"alice"})

    client = TestClient(app)
    as_alice = {"x-dev-user": "alice"}
    client.post("/domains/vbd/questions/q-s-1/review", json={"decision": "accept"}, headers=as_alice)
    client.post("/domains/vbd/questions/q-s-1/review", json={"decision": "accept"}, headers={"x-dev-user": "rita"})
    client.post("/domains/vbd/questions/q-s-2/review", json={"decision": "reject"}, headers=as_alice)
    client.post("/domains/vbd/questions/q-p-1/review", json={"decision": "accept"}, headers=as_alice)
    client.post("/domains/vbd/questions/q-p-1/review", json={"decision": "reject"}, headers={"x-dev-user": "rita"})  # a disagreement for the admin to settle
    for i, name in enumerate(("walling-2017-review.pdf", "smith-2019-habitat.pdf", "lee-2021-validation.pdf")):
        pdf = b"%PDF-1.7\n" + name.encode() + b"x" * (200 + i)
        client.post(f"/domains/vbd/uploads?filename={name}", content=pdf, headers={**as_alice, "content-type": "application/pdf"})
    client.post("/domains/vbd/jobs", json={"kind": "process"}, headers=as_alice)
    job = client.post("/domains/vbd/jobs", json={"kind": "check"}, headers=as_alice).json()
    store.claim_job()
    client.post(f"/domains/vbd/jobs/{job['id']}/cancel", headers=as_alice)
    eid = client.post("/domains/vbd/explorations", json={"question": QUESTION}, headers=as_alice).json()["id"]
    view = client.post(f"/domains/vbd/explorations/{eid}/plan", headers=as_alice).json()
    for p in view["parts"]:
        client.post(f"/domains/vbd/explorations/{eid}/parts/{p['id']}/notes", json={"count": 5}, headers=as_alice)
        client.post(f"/domains/vbd/explorations/{eid}/parts/{p['id']}/answer", headers=as_alice)
    first = view["parts"][0]["id"]
    client.post(f"/domains/vbd/explorations/{eid}/parts/{first}/expand", headers=as_alice)
    client.post(f"/domains/vbd/explorations/{eid}/parts/{first}/followups", json={"question": "Which predictor matters most?"}, headers=as_alice)
    client.post(f"/domains/vbd/explorations/{eid}/overview", headers=as_alice)
    client.post("/domains/vbd/explorations", json={"question": "How does land use change alter vector habitats?"}, headers={"x-dev-user": "max"})
    return app


if __name__ == "__main__":
    import uvicorn

    print(f"Domain Evidence demo: http://127.0.0.1:{PORT}/app/?as=alice  (also ?as=rita, ?as=max)")
    uvicorn.run(build(), host="127.0.0.1", port=PORT, log_level="warning")
