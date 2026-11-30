"""Entity graph, evidence links and relation expansion. Offline; fixtures are synthetic."""
import pytest
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.retrieval import Retriever

U = "urn:example:"
M6, M5 = U + "model:modflow6", U + "model:modflow2005"
HEAD, SUBS = U + "variable:groundwater-head", U + "variable:land-subsidence"


def ask(retriever, query, **kw):
    return retriever.retrieve(RetrievalRequest(query=query, mode="ontology", k=20, **kw))


def ids(result):
    return [r["evidence"]["id"] for r in result["results"]]


def test_pilot_domain_graph_is_valid_and_every_reviewed_link_names_its_reviewer():
    graph = Retriever(domain="groundwater-subsidence").graph
    assert len(graph.entities) == 19 and len(graph.edges) == 21 and len(graph.links) == 18
    assert {link.status for link in graph.links} <= {"candidate", "reviewed"}  # the shipped review state changes as a person reviews
    assert all(link.reviewer and link.date for link in graph.links if link.status == "reviewed")
    assert {"origin": "synthetic_fixture"}.items() <= {"origin": graph.entities[M6]["origin"]}.items()
    # requires in catalog.json is read as requiresVariable
    assert {(e["from"], e["relation"]) for e in graph.edges if e["to"] == HEAD} >= {(M6, "requiresVariable"), (M5, "requiresVariable")}


def test_domain_without_entity_files_has_only_catalog_entities():
    graph = Retriever().graph  # vector-borne-disease has no entities.json or links.json
    assert graph.links == [] and all(e["class"] in ("ComputationalModel", "ScientificVariable") for e in graph.entities.values())


def test_seeds_match_labels_and_aliases_on_whole_words_only(pilot):
    graph = Retriever(domain=pilot()).graph
    assert {M6, SUBS} <= set(graph.seeds("How does MF6 handle subsidence?"))
    assert M5 in graph.seeds("Is MODFLOW-2005 suitable?")
    assert graph.seeds("modflow") == [] and graph.seeds("heads of wells") == []  # no partial or plural matching
    assert graph.seeds("zzz") == []
    assert graph.seeds("zzz", explicit=[M6]) == [M6]
    with pytest.raises(ValueError, match="unknown entity"):
        graph.seeds("x", explicit=["urn:nope"])


def test_expand_follows_allowlisted_relations_forward_only_to_depth(pilot):
    graph = Retriever(domain=pilot()).graph
    one = graph.expand([M6], 1)
    assert set(one) == {HEAD, U + "variable:hydraulic-conductivity", U + "variable:pumping-rate", U + "dataset:head-observations", U + "validation:head-calibration"}
    assert one[HEAD] == [{"from": M6, "relation": "requiresVariable", "to": HEAD, "origin": "synthetic_fixture"}]
    assert graph.expand([HEAD], 2) == {}  # a variable has no outgoing expansion edges
    need = U + "need:model-inputs-and-calibration"
    methods = {U + "method:finite-difference-flow", U + "method:interbed-compaction-simulation"}
    d1, d2 = graph.expand([need], 1), graph.expand([need], 2)
    assert set(d1) == methods
    assert methods | {M6, M5, U + "assumption:preconsolidation-head"} == set(d2) and all(len(path) <= 2 for path in d2.values())
    # needsInformation, considers and hasUncertainty are not followed: a decision problem does not expand to its needs
    assert graph.expand([U + "decision:pumping-limits"], 2) == {}


def test_expansion_pulls_in_evidence_about_what_a_model_requires(pilot):
    result = ask(Retriever(domain=pilot()), "What does MODFLOW 6 need to run?", expand="relations")
    found = ids(result)
    assert {"ev-gw-modflow", "ev-gw-drawdown", "ev-gw-observations"} <= set(found) and "ev-gw-decision" not in found
    assert [s["id"] for s in result["seeds"]] == [M6] and any(e["id"] == HEAD for e in result["expanded"])
    by_id = {r["evidence"]["id"]: r for r in result["results"]}
    assert by_id["ev-gw-modflow"]["via"][0]["path"] == []  # linked directly to the model named in the question
    via = by_id["ev-gw-drawdown"]["via"][0]
    assert via["kind"] == "entity-link" and via["entity"] == HEAD and via["path"][0]["relation"] == "requiresVariable"
    assert "ev-gw-candidate" not in found
    assert result["fallback"] is None and result["inferred_context"] == [] and result["context_applied"] is False


def test_relation_linked_evidence_without_text_overlap_is_kept_with_score_zero(pilot):
    # "zzz" shares no words with any passage; the explicit entity alone makes ev-gw-modflow eligible.
    result = ask(Retriever(domain=pilot()), "zzz", expand="relations", entities=[M6])
    assert "ev-gw-modflow" in ids(result)
    assert all(r["score"] == 0.0 for r in result["results"])


def test_candidate_links_are_ignored(pilot):
    def demote(files):
        for link in files["links"]["links"]:
            link.update(status="candidate", reviewer=None, date=None)
    result = ask(Retriever(domain=pilot(demote)), "What does MODFLOW 6 need to run?", expand="relations")
    assert result["seeds"] and result["results"] == []  # seeds found, but nothing is linked by a reviewed link; no silent widening


def test_expansion_unions_with_an_explicit_class_filter(pilot):
    result = ask(Retriever(domain=pilot()), "What does MODFLOW 6 need?", expand="relations", context=["Uncertainty"])
    by_id = {r["evidence"]["id"]: {v["kind"] for v in r["via"]} for r in result["results"]}
    assert by_id["ev-gw-decision"] == {"class-filter"} and "entity-link" in by_id["ev-gw-observations"]
    assert result["context_applied"] is True


def test_depth_two_reaches_further(pilot):
    r = Retriever(domain=pilot())
    shallow = ask(r, "model inputs", expand="relations", expand_depth=1)
    deep = ask(r, "model inputs", expand="relations", expand_depth=2)
    assert ids(shallow) == ["ev-gw-modflow"]  # the need and its two methods are all described by one passage
    assert set(ids(deep)) == {"ev-gw-modflow", "ev-gw-drawdown"}  # depth 2 reaches the assumption, which the drawdown passage is about


def test_expansion_options_are_rejected_outside_ontology_mode_or_without_expand(pilot):
    r = Retriever(domain=pilot())
    for extra in ({"expand": "relations"}, {"entities": [M6]}, {"infer_context": True}):
        with pytest.raises(ValueError, match="ontology mode only"):
            r.retrieve(RetrievalRequest(query="x", mode="hybrid", **extra))
    with pytest.raises(ValueError, match="expand: relations"):
        ask(r, "x", entities=[M6], context=["Dataset"])
    with pytest.raises(ValueError, match="unknown entity"):
        ask(r, "x", expand="relations", entities=["urn:nope"])
    with pytest.raises(ValueError, match="requires explicit"):
        ask(r, "x")


@pytest.mark.parametrize("mutate,message", [
    (lambda f: f["links"]["links"].append({"evidence_id": "ev-nope", "entity": M6, "status": "candidate"}), "unknown evidence"),
    (lambda f: f["links"]["links"].append({"evidence_id": "ev-gw-modflow", "entity": "urn:nope", "status": "candidate"}), "unknown entity"),
    (lambda f: f["links"]["links"].append({"evidence_id": "ev-gw-modflow", "entity": HEAD, "status": "candidate"}), "concept tags"),
    (lambda f: f["links"]["links"].append(dict(f["links"]["links"][0])), "duplicate link"),
    (lambda f: f["links"]["links"][0].update(status="approved"), "status"),
    (lambda f: f["entities"]["entities"].append(dict(f["entities"]["entities"][0])), "duplicate or invalid entity"),
    (lambda f: f["entities"]["entities"][0].update({"class": "Spaceship"}), "unknown class"),
    (lambda f: f["entities"]["edges"].append({"from": M6, "relation": "teleportsTo", "to": HEAD}), "unknown relation"),
    (lambda f: f["entities"]["edges"].append({"from": M6, "relation": "requiresVariable", "to": "urn:nope"}), "unknown entity"),
    (lambda f: f["entities"]["edges"].append({"from": HEAD, "relation": "requiresVariable", "to": M6}), "domain and range"),
])
def test_inconsistent_entities_edges_and_links_fail_closed(pilot, mutate, message):
    with pytest.raises(ValueError, match=message):
        Retriever(domain=pilot(mutate))


def test_default_behaviour_is_unchanged_without_the_new_options():
    result = Retriever().retrieve(RetrievalRequest(query="MaxEnt habitat validation spatial", mode="ontology", context=["ValidationActivity"], k=20))
    assert [r["evidence"]["id"] for r in result["results"]] == ["ev-sampling"]
    assert result["fallback"] is None and result["context_applied"] is True
    assert result["results"][0]["via"] == [{"kind": "class-filter", "classes": ["ValidationActivity"]}]
    hybrid = Retriever().retrieve(RetrievalRequest(query="MaxEnt habitat validation", mode="hybrid", k=5))
    assert "seeds" not in hybrid and all("via" not in r for r in hybrid["results"])


# ---- link review ----
LINKS = {"links": [{"evidence_id": "e1", "entity": "a", "status": "candidate"}, {"evidence_id": "e1", "entity": "b", "status": "candidate"},
                   {"evidence_id": "e2", "entity": "a", "status": "candidate"}]}


def test_a_reviewed_link_needs_a_reviewer_and_a_date():
    from pydantic import ValidationError
    from scientific_dss_kag.models import Link
    Link(evidence_id="e", entity="a", status="candidate")
    for extra in ({}, {"reviewer": " ", "date": "2026-11-10"}, {"reviewer": "A"}, {"reviewer": "A", "date": "yesterday"}):
        with pytest.raises(ValidationError):
            Link(evidence_id="e", entity="a", status="reviewed", **extra)


def test_apply_link_review_records_one_link_or_a_whole_passage_without_touching_the_input():
    from scientific_dss_kag.entities import apply_link_review
    one = apply_link_review(LINKS, "e1", "reviewed", "Ada", "2026-11-10", entity="a")
    assert [l["status"] for l in one["links"]] == ["reviewed", "candidate", "candidate"] and one["links"][0]["reviewer"] == "Ada"
    both = apply_link_review(LINKS, "e1", "reviewed", " Ada ", "2026-11-10")
    assert [l["status"] for l in both["links"]] == ["reviewed", "reviewed", "candidate"] and both["links"][1]["reviewer"] == "Ada"
    undone = apply_link_review(both, "e1", "candidate", entity="a")
    assert undone["links"][0] == {"evidence_id": "e1", "entity": "a", "status": "candidate", "reviewer": None, "date": None}
    assert all(l["status"] == "candidate" for l in LINKS["links"])
    for args in (("e1", "reviewed", None, "2026-11-10"), ("e1", "reviewed", "Ada", None), ("e1", "reviewed", "Ada", "x"), ("nope", "reviewed", "Ada", "2026-11-10"), ("e1", "approved", "Ada", "2026-11-10")):
        with pytest.raises(ValueError):
            apply_link_review(LINKS, *args)
    with pytest.raises(ValueError):
        apply_link_review(LINKS, "e1", "reviewed", "Ada", "2026-11-10", entity="zzz")


def test_link_review_command_lists_and_records_then_expansion_uses_the_reviewed_links(tmp_path, monkeypatch, capsys):
    import json
    import shutil
    import sys
    from pathlib import Path
    from scientific_dss_kag import cli
    root = Path(__file__).resolve().parents[1]
    shutil.copytree(root / "domains" / "groundwater-subsidence", tmp_path / "domains" / "groundwater-subsidence")
    links_file = tmp_path / "domains" / "groundwater-subsidence" / "links.json"
    start = json.loads(links_file.read_text())
    for link in start["links"]:  # start from a clean slate whatever the shipped review state is
        link.update(status="candidate", reviewer=None, date=None)
    links_file.write_text(json.dumps(start))
    monkeypatch.chdir(tmp_path)
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["scientific-dss", "link-review", "--domain", "groundwater-subsidence", *args])
        try:
            cli.main()
        except SystemExit as exit_:
            if exit_.code not in (0, None):
                raise
    run("--list")
    out = capsys.readouterr().out
    assert "ev-gw-modflow: MODFLOW simulates" in out and out.count("candidate") == 18
    with pytest.raises(SystemExit) as refused:  # a decision without a reviewer is refused and writes nothing
        run("--evidence-id", "ev-gw-modflow", "--status", "reviewed")
    assert refused.value.code not in (0, None)
    assert all(l["status"] == "candidate" for l in json.loads(Path("domains/groundwater-subsidence/links.json").read_text())["links"])
    run("--evidence-id", "ev-gw-modflow", "--status", "reviewed", "--reviewer", "Ada Lovelace", "--date", "2026-11-10")
    saved = json.loads(Path("domains/groundwater-subsidence/links.json").read_text())["links"]
    assert sum(l["status"] == "reviewed" for l in saved) == 5 and {l["reviewer"] for l in saved if l["status"] == "reviewed"} == {"Ada Lovelace"}
    # the file still loads and the promoted links now make evidence eligible
    monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path / "userdata"))
    (tmp_path / "userdata" / "domains").mkdir(parents=True)
    shutil.copytree(tmp_path / "domains" / "groundwater-subsidence", tmp_path / "userdata" / "domains" / "gw-reviewed")
    result = ask(Retriever(domain="gw-reviewed"), "What does MODFLOW 6 need to run?", expand="relations")
    assert ids(result) == ["ev-gw-modflow"]


# ---- 0.2.0: guides allowlist, attributes, inbound walk, layer merge ----
from scientific_dss_kag.entities import CHAIN_RELATIONS, EntityGraph, GUIDES_TARGETS
from scientific_dss_kag.models import Evidence

G = "urn:test:"
CHAIN = [
    {"id": G + "pub:review", "class": "Publication", "label": "a review", "attributes": {"kind": "review"}},
    {"id": G + "pub:primary", "class": "Publication", "label": "a primary study", "attributes": {"kind": "primary"}},
    {"id": G + "finding:1", "class": "Finding", "label": "highlighting distracted half of the participants"},
    {"id": G + "claim:1", "class": "ScientificClaim", "label": "automatic highlighting can distract"},
    {"id": G + "guidance:1", "class": "Guidance", "label": "make highlighting optional", "attributes": {"topic": "presentation"}},
    {"id": G + "cond:1", "class": "ApplicabilityCondition", "label": "evaluation phase, alternatives",
     "attributes": {"phase": "EvaluationChoice", "classes": ["Alternative", "Stakeholder"], "user_characteristics": ["novice"], "component": "trade-off plot"}},
    {"id": G + "req:1", "class": "Requirement", "label": "highlighting can be switched off"},
    {"id": G + "artifact:1", "class": "Artifact", "label": "trade-off plot"},
    {"id": G + "method:moo", "class": "ScientificMethod", "label": "multi-objective optimization"},
]
EDGES = [
    {"from": G + "pub:review", "relation": "cites", "to": G + "pub:primary"},
    {"from": G + "pub:primary", "relation": "reports", "to": G + "finding:1"},
    {"from": G + "finding:1", "relation": "contradicts", "to": G + "claim:1"},
    {"from": G + "claim:1", "relation": "justifies", "to": G + "guidance:1"},
    {"from": G + "guidance:1", "relation": "appliesUnder", "to": G + "cond:1"},
    {"from": G + "guidance:1", "relation": "derivesRequirement", "to": G + "req:1"},
    {"from": G + "guidance:1", "relation": "guides", "to": G + "artifact:1"},
    {"from": G + "guidance:1", "relation": "guides", "to": G + "method:moo"},
]
EV = [Evidence(id="ev-t-1", source_id="s", source_hash="0" * 64, passage="p", start=0, end=1, concepts=["Evidence", "Publication"], review_status="reviewed", origin="test")]


def chain(entities=CHAIN, edges=EDGES, links=(), layer="dss"):
    return EntityGraph.from_records(entities, edges, list(links), EV, layer=layer)


def test_chain_loads_without_a_catalog_and_stamps_the_layer():
    g = chain()
    assert len(g.entities) == 9 and len(g.edges) == 8 and all(e["layer"] == "dss" for e in g.entities.values())
    assert g.entities[G + "cond:1"]["attributes"] == {"phase": "EvaluationChoice", "classes": ["Alternative", "Stakeholder"], "user_characteristics": ["novice"], "component": "trade-off plot"}
    assert g.entities[G + "method:moo"]["attributes"] == {}
    assert g.describe(G + "guidance:1")["layer"] == "dss"


@pytest.mark.parametrize("edge,message", [
    ({"from": G + "guidance:1", "relation": "guides", "to": G + "claim:1"}, "guides must go from Guidance"),       # not an allowlisted target
    ({"from": G + "claim:1", "relation": "guides", "to": G + "artifact:1"}, "guides must go from Guidance"),       # wrong source
    ({"from": G + "pub:review", "relation": "about", "to": G + "finding:1"}, "domain and range"),                 # about has range Thing but is not edge-able
    ({"from": G + "finding:1", "relation": "cites", "to": G + "pub:primary"}, "domain and range"),                # exact matching still applies elsewhere
])
def test_guides_is_the_only_any_range_edge_and_is_allowlisted(edge, message):
    with pytest.raises(ValueError, match=message):
        chain(edges=EDGES + [edge])
    assert "about" not in GUIDES_TARGETS


@pytest.mark.parametrize("entity,message", [
    ({"id": G + "x", "class": "Publication", "label": "x", "attributes": {"kind": "blog"}}, "kind must be one of"),
    ({"id": G + "x", "class": "Guidance", "label": "x", "attributes": {"topic": "vibes"}}, "topic must be one of"),
    ({"id": G + "x", "class": "ApplicabilityCondition", "label": "x", "attributes": {"phase": "Deployment"}}, "phase must be one of"),
    ({"id": G + "x", "class": "ApplicabilityCondition", "label": "x", "attributes": {"classes": ["Spaceship"]}}, "not ontology classes"),
    ({"id": G + "x", "class": "ApplicabilityCondition", "label": "x", "attributes": {"component": ""}}, "component must be"),
    ({"id": G + "x", "class": "Finding", "label": "x", "attributes": {"kind": "review"}}, "not allowed on class"),
    ({"id": G + "x", "class": "Artifact", "label": "x", "attributes": "presentation"}, "attributes must be an object"),
])
def test_attribute_vocabularies_are_validated(entity, message):
    with pytest.raises(ValueError, match=message):
        chain(entities=CHAIN + [entity])


def test_walk_inbound_assembles_the_evidence_chain_and_expand_walks_it_both_ways():
    g = chain()
    reached = g.walk([G + "guidance:1"], CHAIN_RELATIONS, "in", depth=5)
    assert set(reached) == {G + "claim:1", G + "finding:1", G + "pub:primary", G + "pub:review"}
    assert [e["relation"] for e in reached[G + "pub:review"]] == ["justifies", "contradicts", "reports", "cites"]
    assert g.walk([G + "guidance:1"], CHAIN_RELATIONS, "in", depth=1) == {G + "claim:1": [{**EDGES[3], "origin": "synthetic_fixture"}]}
    # Since 2026-11-18 query expansion walks the chain both ways: a guidance seed reaches its claim (1) and the finding (2)
    two = g.expand([G + "guidance:1"], 2)
    assert set(two) == {G + "claim:1", G + "cond:1", G + "req:1", G + "artifact:1", G + "method:moo", G + "finding:1"}
    assert [e["relation"] for e in two[G + "finding:1"]] == ["justifies", "contradicts"]
    # and a finding seed reaches its claim and publication at depth 1, the review and the guidance at depth 2
    one = g.expand([G + "finding:1"], 1)
    assert set(one) == {G + "claim:1", G + "pub:primary"}
    assert set(g.expand([G + "finding:1"], 2)) == {G + "claim:1", G + "pub:primary", G + "pub:review", G + "guidance:1"}
    with pytest.raises(ValueError, match="direction"):
        g.walk([G + "finding:1"], CHAIN_RELATIONS, "sideways", depth=1)
    assert g.walk([G + "pub:review"], {"cites", "reports"}, "out", depth=2).keys() == {G + "pub:primary", G + "finding:1"}


def test_links_on_a_layer_graph_follow_the_same_concept_tag_rule():
    g = chain(links=[{"evidence_id": "ev-t-1", "entity": G + "pub:review", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"}])
    assert g.linked_evidence({G + "pub:review": []}) == {"ev-t-1": [(G + "pub:review", [])]}
    with pytest.raises(ValueError, match="concept tags"):
        chain(links=[{"evidence_id": "ev-t-1", "entity": G + "guidance:1", "status": "candidate"}])


def test_merge_keeps_both_layers_and_rejects_shared_ids(pilot):
    domain = Retriever(domain=pilot()).graph
    merged = domain.merge(chain())
    assert len(merged.entities) == len(domain.entities) + 9 and len(merged.edges) == len(domain.edges) + 8
    assert merged.entities[M6]["layer"] == "domain" and merged.entities[G + "guidance:1"]["layer"] == "dss"
    assert merged.walk([G + "guidance:1"], CHAIN_RELATIONS, "in", depth=5).keys() == {G + "claim:1", G + "finding:1", G + "pub:primary", G + "pub:review"}
    with pytest.raises(ValueError, match="more than one knowledge layer"):
        merged.merge(chain())


# ---- rank_links (opt-in, 2026-11-16) ----
def test_rank_links_lets_relation_linked_evidence_compete_for_the_top_k_and_default_is_unchanged(pilot):
    r = Retriever(domain=pilot())
    baseline = ask(r, "zzz", expand="relations", entities=[M6])
    assert "ev-gw-modflow" in ids(baseline) and all(res["score"] == 0.0 for res in baseline["results"]) and baseline["method"].endswith("trigram-256)")
    ranked = ask(r, "zzz", expand="relations", entities=[M6], rank_links=True)
    assert set(ids(ranked)) == set(ids(baseline)) and ids(ranked)[0] == "ev-gw-modflow"  # depth-0 reach (the named model's own passage) ranks first
    assert all(res["score"] > 0.0 for res in ranked["results"]) and ranked["method"].endswith(",graph-reach)")
    # with text overlap, depth-1 reach (the model's own passage) outranks depth-2 reach when the texts tie
    k2 = r.retrieve(RetrievalRequest(query="model inputs", mode="ontology", expand="relations", expand_depth=2, rank_links=True, k=2))
    assert ids(k2)[0] == "ev-gw-modflow" and ids(k2) == ["ev-gw-modflow", "ev-gw-drawdown"]
    plain = r.retrieve(RetrievalRequest(query="model inputs", mode="ontology", expand="relations", expand_depth=2, k=2))
    assert set(ids(plain)) == set(ids(k2))  # same eligibility; only the scores differ
    assert all(res["score"] > 0 for res in k2["results"]) and k2["results"][0]["score"] > plain["results"][0]["score"]  # the graph signal adds to the fusion
    with pytest.raises(ValueError, match="rank_links"):
        ask(r, "x", rank_links=True, context=["Dataset"])
    with pytest.raises(ValueError, match="ontology mode only"):
        r.retrieve(RetrievalRequest(query="x", mode="hybrid", rank_links=True))


def test_link_review_all_promotes_every_link_with_one_reviewer(tmp_path, monkeypatch, capsys):
    import json
    import shutil
    import sys
    from pathlib import Path
    from scientific_dss_kag import cli
    root = Path(__file__).resolve().parents[1]
    shutil.copytree(root / "domains" / "groundwater-subsidence", tmp_path / "domains" / "groundwater-subsidence")
    links_file = tmp_path / "domains" / "groundwater-subsidence" / "links.json"
    start = json.loads(links_file.read_text())
    for link in start["links"]:
        link.update(status="candidate", reviewer=None, date=None)
    links_file.write_text(json.dumps(start))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "link-review", "--domain", "groundwater-subsidence", "--all", "--status", "reviewed"])
    with pytest.raises(SystemExit) as refused:  # still needs a reviewer
        cli.main()
    assert refused.value.code not in (0, None)
    monkeypatch.setattr(sys, "argv", ["scientific-dss", "link-review", "--domain", "groundwater-subsidence", "--all", "--status", "reviewed", "--reviewer", "wmobley", "--date", "2026-11-17"])
    cli.main()
    saved = json.loads(links_file.read_text())["links"]
    assert all(l["status"] == "reviewed" and l["reviewer"] == "wmobley" and l["date"] == "2026-11-17" for l in saved) and "every link" in capsys.readouterr().out


def test_rank_links_two_levels_put_directly_linked_evidence_above_depth_two_reach(pilot):
    r = Retriever(domain=pilot())
    # "model inputs" seeds the information need; its own passage (ev-gw-modflow, linked at depth 1 via addressedBy) and the
    # depth-2 reach (ev-gw-drawdown via the assumption) both match the text; with rank_links the shallower reach wins the tie.
    deep = r.retrieve(RetrievalRequest(query="model inputs", mode="ontology", expand="relations", expand_depth=2, rank_links=True, k=2))
    assert ids(deep) == ["ev-gw-modflow", "ev-gw-drawdown"]
    # a passage linked directly to the entity named in the question (depth 0) gets the extra direct ranking
    direct = ask(r, "zzz", expand="relations", entities=[M6], rank_links=True)
    scores = {res["evidence"]["id"]: res["score"] for res in direct["results"]}
    assert scores["ev-gw-modflow"] > max(v for k, v in scores.items() if k != "ev-gw-modflow")


def test_soft_context_boosts_instead_of_filtering(pilot):
    r = Retriever(domain=pilot())
    hard = ask(r, "observation data to validate the simulation", infer_context=True)
    soft = ask(r, "observation data to validate the simulation", infer_context=True, soft_context=True)
    assert soft["context_mode"] == "soft" and soft["context_applied"] is True and soft["fallback"] is None and soft["method"].endswith(",soft-context)")
    assert set(ids(soft)) >= set(ids(hard))  # nothing the filter kept is lost
    assert len(soft["results"]) >= len(hard["results"])  # and the rest of the reviewed pool stays eligible
    first = soft["results"][0]
    assert any(v["kind"] == "class-filter" for v in first["via"])  # class matches rank first when their text also matches
    assert any(any(v["kind"] == "unfiltered" for v in res["via"]) for res in soft["results"])  # unmatched passages are marked as such
    with pytest.raises(ValueError, match="soft_context"):
        ask(r, "x", soft_context=True, context=["Dataset"])
    with pytest.raises(ValueError, match="ontology mode only"):
        r.retrieve(RetrievalRequest(query="x", mode="hybrid", soft_context=True, infer_context=True))
