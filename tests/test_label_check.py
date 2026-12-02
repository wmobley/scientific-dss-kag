"""label_check.py: agreement statistics, sampling, and the Review tab's label spot-check routes (blind two-person review,
settling, the report, show/hide gating what Explore returns); scripts/upload_cards.py."""
import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scientific_dss_kag import domain as domain_mod
from scientific_dss_kag import label_check as lc
from scientific_dss_kag.cards import DESIGNS
from scientific_dss_kag.repository import import_file_domain, import_file_layer
from scientific_dss_kag.service_api import Limits, ServiceModels, create_service_app
from scientific_dss_kag.store import MemoryStore
from test_explorer import Down, ExplorerChat, _planned
from test_service_api import FakeEmbedder, HeaderAuth, as_, fake_rerank

ROOT = Path(__file__).resolve().parents[1]


def test_gwet_ac1_and_wilson():
    assert lc.gwet_ac1([("a", "a")] * 10, ["a", "b"]) == 1.0
    assert round(lc.gwet_ac1([("a", "a")] * 8 + [("a", "b")] * 2, ["a", "b"]), 3) == 0.756
    assert lc.gwet_ac1([], ["a", "b"]) is None
    low, high = lc.wilson(28, 40)
    assert low < 0.70 < high and round(high - low, 2) == 0.27  # about +/-14 points at 0.70 with 40 papers
    out = lc.agreement([("a", "a"), ("a", None), ("b", "b")], ["a", "b"])
    assert out["n"] == 2 and out["agree"] == 1.0  # empty cells are left out, not counted as disagreement


def test_stratified_sample_covers_every_stratum_and_is_reproducible():
    papers = [("dss", f"d{i}", "controlled experiment") for i in range(60)] + [("dss", "r1", "review")]
    papers += [("edss", f"e{i}", "review") for i in range(20)] + [("edss", "m1", "modelling or simulation")]
    chosen = lc.stratified_sample(papers, n=10, seed=3)
    assert len(chosen) == 10 and len(set(chosen)) == 10
    assert {"r1", "m1"} <= {p[1] for p in chosen}  # rare strata are always drawn
    assert chosen == lc.stratified_sample(papers, n=10, seed=3)


ORIGIN = {"design": {"model": "Qwen3-32B", "prompt_sha256": "p1"}}


@pytest.fixture
def env(tmp_path):
    store = MemoryStore()
    store.create_project("team-a", "Team A", "alice")
    for user, role in (("rita", "reviewer"), ("ravi", "reviewer"), ("rosa", "reviewer"), ("max", "member")):
        store.set_member("team-a", user, role, "alice")
    for name in domain_mod.builtin_layers():
        import_file_layer(store, name)
    import_file_domain(store, "team-a", "vector-borne-disease", domain_id="vbd")
    store.set_domain_status("team-a", "vbd", "published", "alice")
    sources = store.document("team-a", "vbd", "corpus.json")["sources"]
    cards = [{"source_id": s["id"], "title": s.get("title"), "summary": "Summary.", "review_status": "candidate", "keywords": ["mosquito"],
              "findings": [{"label": f"{s.get('title')} finding about mosquito habitat validation", "passage_ids": []}], "method_setting": "",
              "design": DESIGNS[i % 3], "descriptors_origin": ORIGIN, "descriptors_rerun": {"design": DESIGNS[i % 3]}} for i, s in enumerate(sources)]
    store.put_document("team-a", "vbd", "cards.json", {"cards": cards})
    models = ServiceModels(answer_chat=ExplorerChat(), embedder=FakeEmbedder(), rerank=fake_rerank, answer_model="fake", transport_error=Down)
    limits = Limits(user_daily=100, project_daily=1000, in_depth_user_daily=4, upload_bytes=1024 * 1024, uploads_per_domain=3)
    limits.explore_user_daily = 30
    app = create_service_app(store=store, authenticator=HeaderAuth(), models=models, upload_dir=tmp_path / "u", limits=limits, project_creators={"alice"})
    return TestClient(app), store, cards


URL = "/domains/vbd/labels/design"


def test_members_cannot_check_labels_and_nothing_exists_before_a_sample(env):
    client, _, cards = env
    assert client.get(URL, headers=as_("max")).status_code in (403, 404)
    view = client.get(URL, headers=as_("rita")).json()
    assert view["sample"] is None and view["drafted"] == len(cards) and view["papers"] == []
    assert client.get("/domains/vbd/labels/quality", headers=as_("rita")).status_code == 404  # phase 1b


def test_one_reviewer_design_check_report_and_show(env):
    client, store, cards = env
    drawn = client.post(f"{URL}/sample", json={}, headers=as_("rita")).json()
    sample = [p["source_id"] for p in drawn["papers"]]
    assert len(sample) == min(20, len(cards)) and drawn["reviewers_required"] == 1 and drawn["sample"]["model"] == "Qwen3-32B"
    assert client.post(f"{URL}/sample", json={}, headers=as_("ravi")).status_code == 409  # replacing needs replace: true
    model = {c["source_id"]: c["design"] for c in cards}
    first, second = sample[0], sample[1]

    blind = next(p for p in client.get(URL, headers=as_("rita")).json()["papers"] if p["source_id"] == first)
    assert blind["revealed"] is False and "model" not in blind  # the model's label is hidden until the paper is reviewed
    assert client.put(f"{URL}/papers/{first}", json={"value": "not a design"}, headers=as_("rita")).status_code == 422
    wrong = next(d for d in DESIGNS if d != model[first])
    row = next(p for p in client.put(f"{URL}/papers/{first}", json={"value": wrong}, headers=as_("rita")).json()["papers"] if p["source_id"] == first)
    assert row["revealed"] and row["model"] == model[first] and row["agreed"] == wrong and not row["needs_settle"]  # one review stands
    assert row["model_matches"] is False and row["can_settle"] and not row["revised"]
    assert client.put(f"{URL}/papers/{first}", json={"value": wrong}, headers=as_("ravi")).status_code == 409  # already reviewed
    out = client.put(f"{URL}/papers/{first}/settle", json={"value": model[first]}, headers=as_("rita"))
    assert out.status_code == 422 and out.json()["detail"]["code"] == "note_required"  # a revision needs a reason
    row = next(p for p in client.put(f"{URL}/papers/{first}/settle", json={"value": model[first], "note": "it is a review"}, headers=as_("rita")).json()["papers"]
               if p["source_id"] == first)
    assert row["agreed"] == model[first] and row["revised"] and row["model_matches"] and row["settle_note"] == "it is a review"
    assert row["review_values"][0]["value"] == wrong  # the blind label is kept

    row = next(p for p in client.put(f"{URL}/papers/{second}", json={"value": None, "note": "unclear"}, headers=as_("ravi")).json()["papers"]
               if p["source_id"] == second)
    assert row["needs_settle"] and row["agreed"] is None  # "can't tell" needs settling
    row = next(p for p in client.put(f"{URL}/papers/{second}/settle", json={"value": model[second], "note": "read the methods"}, headers=as_("rosa")).json()["papers"]
               if p["source_id"] == second)
    assert row["agreed"] == model[second]

    for sid in sample[2:]:
        view = client.put(f"{URL}/papers/{sid}", json={"value": model[sid]}, headers=as_("rita")).json()
    report = view["report"]
    assert report["complete"] and report["person_vs_person"] is None and report["model_vs_rerun"]["agree"] == 1.0
    assert report["model_vs_agreed"]["agree"] == 1.0 and report["revised"] == 1
    assert report["model_vs_blind"]["agree"] == round((len(sample) - 2) / (len(sample) - 1), 3)  # blind: one miss; "can't tell" left out
    assert report["passed"] is (report["model_vs_agreed"]["agree"] >= 0.80) and view["can_show"] is report["passed"]

    eid, plan = _planned(client, user="rita")
    pid = plan["parts"][0]["id"]
    attached = client.post(f"/domains/vbd/explorations/{eid}/parts/{pid}/notes", json={"count": 3}, headers=as_("rita")).json()["parts"][0]["attached"]
    assert all("design" not in a for a in attached)  # not shown yet
    shown = client.post(f"{URL}/show", json={"show": True}, headers=as_("ravi")).json()
    assert shown["shown"] is True and store.label_check("team-a", "vbd", "design")["report"]["passed"]
    attached = client.get(f"/domains/vbd/explorations/{eid}", headers=as_("rita")).json()["parts"][0]["attached"]
    assert attached and all(a["design"] == model[a["source_id"]] for a in attached)

    doc = store.document("team-a", "vbd", "cards.json")  # a re-draft with a new prompt makes the decision stale
    for c in doc["cards"]:
        c["descriptors_origin"] = {"design": {"model": "Qwen3-32B", "prompt_sha256": "p2"}}
    store.put_document("team-a", "vbd", "cards.json", doc)
    stale = client.get(URL, headers=as_("rita")).json()
    assert stale["stale"] and not stale["shown"] and not stale["can_show"]
    attached = client.get(f"/domains/vbd/explorations/{eid}", headers=as_("rita")).json()["parts"][0]["attached"]
    assert all("design" not in a for a in attached)
    redrawn = client.post(f"{URL}/sample", json={}, headers=as_("rita")).json()  # a stale sample can be redrawn without replace
    assert not redrawn["stale"] and redrawn["report"]["reviewed"] == 0


def test_two_reviewer_rules_for_quality():
    rev = lambda who, value, t: {"source_id": "p", "kind": "review", "reviewer": who, "value": value, "decided_at": t}  # noqa: E731
    rows = [rev("rita", "yes", "1"), rev("ravi", "no", "2"), rev("rosa", "yes", "3")]
    reviews, settled = lc.paper_state(rows, "p", required=2)
    assert [r["reviewer"] for r in reviews] == ["rita", "ravi"] and settled is None  # only the first two count
    assert lc.agreed_value(reviews, None, 2) is None and lc.agreed_value(reviews, "yes", 2) == "yes"
    assert lc.agreed_value(reviews[:1], None, 2) is None  # one of two reviews is not enough
    assert lc.agreed_value([rev("rita", "yes", "1"), rev("ravi", "yes", "2")], None, 2) == "yes"
    assert lc.agreed_value(reviews[:1], None, 1) == "yes" and lc.agreed_value([rev("rita", None, "1")], None, 1) is None


def test_show_is_refused_until_the_check_passes(env):
    client, _, _ = env
    assert client.post(f"{URL}/show", json={"show": True}, headers=as_("rita")).status_code == 409
    client.post(f"{URL}/sample", json={}, headers=as_("rita"))
    out = client.post(f"{URL}/show", json={"show": True}, headers=as_("rita"))
    assert out.status_code == 409 and out.json()["detail"]["code"] == "not_passed"
    assert client.post(f"{URL}/show", json={"show": False}, headers=as_("rita")).status_code == 200  # hiding is always allowed


def test_upload_cards_keeps_top_level_keys_and_compares_by_default():
    spec2 = importlib.util.spec_from_file_location("upload_cards", ROOT / "scripts" / "upload_cards.py")
    up = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(up)
    from scientific_dss_kag.store import MemoryStore
    store = MemoryStore()
    store.create_layer("dss", None)
    doc = {"cards": [{"source_id": "p", "design": "review", "venue": "CHI"}], "descriptors_checked": {"design": {"passed": True}}}
    before, after = up.upload(store, "dss", doc)
    assert before["cards"] == 0 and after == {"cards": 1, "with_design": 1, "with_venue": 1, "checked": {"design": True, "quality": None}}
    assert store.layer_document("dss", "cards.json") is None  # compare only
    up.upload(store, "dss", doc, write=True)
    assert store.layer_document("dss", "cards.json")["descriptors_checked"] == {"design": {"passed": True}}
