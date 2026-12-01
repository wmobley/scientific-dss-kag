"""scripts/spot_check_descriptors.py: agreement statistics, stratified sampling and scoring against the pass marks."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spot_check_descriptors", ROOT / "scripts" / "spot_check_descriptors.py")
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)


def test_gwet_ac1_and_wilson():
    assert sc.gwet_ac1([("a", "a")] * 10, ["a", "b"]) == 1.0
    assert round(sc.gwet_ac1([("a", "a")] * 8 + [("a", "b")] * 2, ["a", "b"]), 3) == 0.756
    assert sc.gwet_ac1([], ["a", "b"]) is None
    low, high = sc.wilson(28, 40)
    assert low < 0.70 < high and round(high - low, 2) == 0.27  # about +/-14 points at 0.70 with 40 papers
    out = sc.agreement([("a", "a"), ("a", None), ("b", "b")], ["a", "b"])
    assert out["n"] == 2 and out["agree"] == 1.0  # empty cells are left out, not counted as disagreement


def test_stratified_sample_covers_every_stratum_and_is_reproducible():
    papers = [("dss", f"d{i}", "controlled experiment") for i in range(60)] + [("dss", "r1", "review")]
    papers += [("edss", f"e{i}", "review") for i in range(20)] + [("edss", "m1", "modelling or simulation")]
    chosen = sc.stratified_sample(papers, n=10, seed=3)
    assert len(chosen) == 10 and len(set(chosen)) == 10
    assert {"r1", "m1"} <= {p[1] for p in chosen}  # rare strata are always drawn
    assert chosen == sc.stratified_sample(papers, n=10, seed=3)


def test_score_field_gates_on_model_vs_consensus():
    key = {"papers": [{"sheet_id": f"s{i}", "source_id": f"p{i}", "model": {"design": "review" if i < 9 else "case study"}} for i in range(10)]}
    consensus = {f"s{i}": {"design": "review"} for i in range(10)}
    sheets = {"A": consensus, "B": {**consensus, "s0": {"design": "case study"}}, "consensus": consensus}
    report = sc.score_field("design", key, sheets, rerun={f"p{i}": {"design": "review"} for i in range(10)})
    d = report["design"]
    assert d["model_vs_consensus"]["agree"] == 0.9 and d["passed"] is True
    assert d["person_vs_person"]["agree"] == 0.9 and d["model_vs_rerun"]["agree"] == 0.9
    qkey = {"papers": [{"sheet_id": "s1", "source_id": "p1", "model": {k: "partly" for k in sc.QUALITY_ITEMS}}]}
    qsheet = {"s1": {k: "no" for k in sc.QUALITY_ITEMS}}
    q = sc.score_field("quality", qkey, {"A": qsheet, "B": qsheet, "consensus": qsheet})
    assert q["aim"]["model_vs_consensus"]["agree"] == 1.0  # partly and no both count as "not met"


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
