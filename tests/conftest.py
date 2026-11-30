import json
from pathlib import Path
from shutil import copytree
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Tests never see the developer's local data/ (admin corpora, built knowledge layers): DSS_DATA_DIR points at an empty
    temporary directory unless a test's own fixture sets it. Without this, a built dss layer under data/ would load into
    every Retriever and slow or change the suite."""
    monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path / "isolated-data"))


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    """Factory for a user domain copied from groundwater-subsidence with every link promoted to reviewed.

    pilot(mutate=None) -> domain name. `mutate` receives {"corpus", "catalog", "entities", "links"} (parsed JSON) and may edit them
    before they are written, so a test can break one thing at a time."""
    def make(mutate=None, name="gw-pilot"):
        dest = tmp_path / "domains" / name
        copytree(ROOT / "domains" / "groundwater-subsidence", dest)
        monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path))
        files = {stem: json.loads((dest / f"{stem}.json").read_text()) for stem in ("corpus", "catalog", "entities", "links")}
        for link in files["links"]["links"]:
            link.update(status="reviewed", reviewer="Test Reviewer", date="2026-11-10")
        if mutate:
            mutate(files)
        for stem, value in files.items():
            (dest / f"{stem}.json").write_text(json.dumps(value))
        return name
    return make


def _sha(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


REVIEW_TEXT = ("Automatic highlighting was regarded as distracting by half of the participants in one study, while another study found "
               "that guided exploration helped users with an external locus of control. The review recommends making adaptive highlighting optional.")
PRIMARY_TEXT = ("In our experiment, highlighting interventions distracted 12 of 24 participants and did not improve task accuracy overall.")
USGS_TEXT = ("Engage stakeholders iteratively throughout the design of a decision-support tool and evaluate usability empirically.")
MOO_TEXT = ("Multi-objective optimization produces a set of trade-off solutions; presenting more than four objectives at once overwhelms most decision makers.")

DSS_ENTITIES = {
    "entities": [
        {"id": "urn:dss:publication:review-1", "class": "Publication", "label": "adaptive visualization review", "attributes": {"kind": "review"}},
        {"id": "urn:dss:publication:primary-1", "class": "Publication", "label": "highlighting experiment", "attributes": {"kind": "primary"}},
        {"id": "urn:dss:publication:usgs-dss", "class": "Publication", "label": "USGS decision-support tool report", "attributes": {"kind": "report"}},
        {"id": "urn:dss:finding:highlighting-distracts", "class": "Finding", "label": "highlighting distracted half of the participants"},
        {"id": "urn:dss:claim:highlighting-helps", "class": "ScientificClaim", "label": "automatic highlighting improves analysis"},
        {"id": "urn:dss:guidance:optional-highlighting", "class": "Guidance", "label": "make adaptive highlighting optional", "attributes": {"topic": "presentation"}},
        {"id": "urn:dss:guidance:engage-stakeholders", "class": "Guidance", "label": "engage stakeholders iteratively", "attributes": {"topic": "process"}},
        {"id": "urn:dss:guidance:limit-objectives", "class": "Guidance", "label": "show at most four objectives at once", "attributes": {"topic": "methodology"}},
        {"id": "urn:dss:condition:evaluation-alternatives", "class": "ApplicabilityCondition", "label": "evaluating alternatives for mixed-expertise users",
         "attributes": {"phase": "EvaluationChoice", "classes": ["Alternative", "Stakeholder"], "user_characteristics": ["novice", "external locus of control"], "component": "trade-off plot"}},
        {"id": "urn:dss:condition:identification", "class": "ApplicabilityCondition", "label": "problem identification", "attributes": {"phase": "Identification", "classes": ["Stakeholder", "DecisionProblem"]}},
        {"id": "urn:dss:condition:any-evaluation", "class": "ApplicabilityCondition", "label": "any evaluation", "attributes": {"phase": "EvaluationChoice"}},
        {"id": "urn:dss:requirement:highlight-toggle", "class": "Requirement", "label": "the user can switch highlighting off; acceptance: a toggle exists and persists"},
        {"id": "urn:dss:artifact:trade-off-plot", "class": "Artifact", "label": "trade-off plot"},
        {"id": "urn:dss:method:moo", "class": "ScientificMethod", "label": "multi-objective optimization", "aliases": ["MOO", "Pareto optimization"]},
    ],
    "edges": [
        {"from": "urn:dss:publication:review-1", "relation": "cites", "to": "urn:dss:publication:primary-1"},
        {"from": "urn:dss:publication:primary-1", "relation": "reports", "to": "urn:dss:finding:highlighting-distracts"},
        {"from": "urn:dss:finding:highlighting-distracts", "relation": "contradicts", "to": "urn:dss:claim:highlighting-helps"},
        {"from": "urn:dss:claim:highlighting-helps", "relation": "justifies", "to": "urn:dss:guidance:optional-highlighting"},
        {"from": "urn:dss:guidance:optional-highlighting", "relation": "appliesUnder", "to": "urn:dss:condition:evaluation-alternatives"},
        {"from": "urn:dss:guidance:optional-highlighting", "relation": "derivesRequirement", "to": "urn:dss:requirement:highlight-toggle"},
        {"from": "urn:dss:guidance:optional-highlighting", "relation": "guides", "to": "urn:dss:artifact:trade-off-plot"},
        {"from": "urn:dss:guidance:engage-stakeholders", "relation": "appliesUnder", "to": "urn:dss:condition:identification"},
        {"from": "urn:dss:guidance:limit-objectives", "relation": "appliesUnder", "to": "urn:dss:condition:any-evaluation"},
        {"from": "urn:dss:guidance:limit-objectives", "relation": "guides", "to": "urn:dss:method:moo"},
    ],
}


def dss_corpus():
    sources = [{"id": "dk-review-1", "title": "Synthetic adaptive-visualization review", "text": REVIEW_TEXT, "origin": "synthetic_test", "license": "synthetic"},
               {"id": "dk-primary-1", "title": "Synthetic highlighting experiment", "text": PRIMARY_TEXT, "origin": "synthetic_test", "license": "synthetic"},
               {"id": "dk-usgs-dss", "title": "Synthetic USGS report", "text": USGS_TEXT, "origin": "synthetic_test", "license": "public-domain"},
               {"id": "dk-moo-1", "title": "Synthetic MOO note", "text": MOO_TEXT, "origin": "synthetic_test", "license": "synthetic"}]
    def ev(i, source, concepts, status="reviewed"):
        return {"id": f"ev-dk-{source[3:]}-{i:03d}", "source_id": source, "source_hash": _sha(next(s["text"] for s in sources if s["id"] == source)),
                "passage": next(s["text"] for s in sources if s["id"] == source), "start": 0, "end": len(next(s["text"] for s in sources if s["id"] == source)),
                "concepts": concepts, "review_status": status, "origin": "synthetic_test"}
    evidence = [ev(1, "dk-review-1", ["Evidence", "Publication", "Guidance", "ScientificClaim"]),
                ev(1, "dk-primary-1", ["Evidence", "Publication", "Finding"]),
                ev(1, "dk-usgs-dss", ["Evidence", "Publication", "Guidance"]),
                ev(1, "dk-moo-1", ["Evidence", "Guidance", "ScientificMethod"], status="candidate")]
    return {"version": "test", "synthetic": True, "sources": sources, "evidence": evidence}


DSS_LINKS = {"links": [
    {"evidence_id": "ev-dk-review-1-001", "entity": "urn:dss:publication:review-1", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"},
    {"evidence_id": "ev-dk-review-1-001", "entity": "urn:dss:guidance:optional-highlighting", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"},
    {"evidence_id": "ev-dk-primary-1-001", "entity": "urn:dss:finding:highlighting-distracts", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"},
    {"evidence_id": "ev-dk-primary-1-001", "entity": "urn:dss:publication:primary-1", "status": "candidate"},
    {"evidence_id": "ev-dk-usgs-dss-001", "entity": "urn:dss:guidance:engage-stakeholders", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"},
    {"evidence_id": "ev-dk-moo-1-001", "entity": "urn:dss:guidance:limit-objectives", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"},
]}


@pytest.fixture
def dss_layer(tmp_path, monkeypatch):
    """Factory for a user-local `dss` knowledge layer under DSS_DATA_DIR (the same tmp_path the `pilot` fixture uses).

    dss_layer(mutate=None) -> "dss". `mutate` receives {"layer", "corpus", "entities", "links"} before they are written."""
    def make(mutate=None):
        # An empty stand-in for the built-in part: the committed knowledge/dss carries real authored entities, which would
        # otherwise merge into these synthetic tests. Only the "knowledge" resource directory is redirected.
        from scientific_dss_kag import domain as domain_module
        from scientific_dss_kag.resources import resource_dir as real_resource_dir
        builtin = tmp_path / "builtin-knowledge" / "dss"
        builtin.mkdir(parents=True, exist_ok=True)
        (builtin / "layer.json").write_text(json.dumps({"name": "dss", "title": "Generalized DSS knowledge: presentation, decision-analytic methodology, process"}))
        (builtin / "corpus.json").write_text(json.dumps({"synthetic": False, "sources": [], "evidence": []}))
        monkeypatch.setattr(domain_module, "resource_dir", lambda name: tmp_path / "builtin-knowledge" if name == "knowledge" else real_resource_dir(name))
        dest = tmp_path / "knowledge" / "dss"
        dest.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path))
        files = {"layer": {"name": "dss", "title": "test dss layer"}, "corpus": dss_corpus(),
                 "entities": json.loads(json.dumps(DSS_ENTITIES)), "links": json.loads(json.dumps(DSS_LINKS))}
        if mutate:
            mutate(files)
        for stem, value in files.items():
            (dest / f"{stem}.json").write_text(json.dumps(value))
        return "dss"
    return make
