"""scripts/build_knowledge_layer.py: deterministic IDs, sha256 guard, junk filter, tags, links, in-repo guard, loading."""
import hashlib
import importlib.util
import json
from pathlib import Path
import pytest
from test_admin import make_pdf, wrap

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_knowledge_layer", ROOT / "scripts/build_knowledge_layer.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

PROSE_A = ("Engage stakeholders iteratively throughout the design of a decision-support tool and evaluate its usability empirically before release. "
           "Tools that skipped this step were abandoned more often, according to the interviews summarized in this report.")
PROSE_B = ("Multi-objective optimization produces a set of trade-off solutions rather than one answer, so the interface must let a decision maker "
           "compare alternatives on several objectives at once without being overwhelmed by the number of dimensions shown.")
REFS = ("Smith J (2019) A paper. Journal 1(2):3-4. doi:10.1/abc. Jones K (2020) Another. Proc 5:6-7. doi:10.2/def. "
        "Lee M (2018) More. J 9:10. Brown P (2017) Last. Conf 3:4.")
# Two paragraphs on one page separated only by line breaks (what pypdf gives for real PDFs), then a reference list and a running header.
PAGES = [wrap(PROSE_A) + wrap(PROSE_B), wrap(REFS), ["Journal of Testing 12(3) page 4"]]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    pdf = tmp_path / "pdfs" / "test.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(make_pdf(PAGES))
    layer_dir = tmp_path / "authoring"
    layer_dir.mkdir()
    entities = {"entities": [{"id": "urn:dss:guidance:engage", "class": "Guidance", "label": "engage stakeholders", "attributes": {"topic": "process"}},
                             {"id": "urn:dss:method:moo", "class": "ScientificMethod", "label": "multi-objective optimization"}], "edges": []}
    (layer_dir / "entities.json").write_text(json.dumps(entities))
    manifest = {"layer": "dss", "review_date": "2026-11-16", "sources": [
        {"key": "testsrc", "title": "Test source", "kind": "report", "topic": "process", "license": "public-domain", "redistributable": True, "pdf": str(pdf), "sha256": None}]}
    (layer_dir / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path / "data"))
    return {"tmp": tmp_path, "pdf": pdf, "manifest": layer_dir / "manifest.json", "entities": layer_dir / "entities.json", "out": tmp_path / "data" / "knowledge" / "dss"}


def run(ws, *extra, out=None, extractor="pypdf"):
    args = ["--manifest", str(ws["manifest"]), "--out", str(out or ws["out"]), "--repo-root", str(ws["tmp"] / "repo"), "--extractor", extractor, *extra]
    build.main(args)
    return json.loads((Path(out or ws["out"]) / "corpus.json").read_text())


def test_hash_must_be_recorded_first_and_mismatches_are_refused(workspace, capsys):
    with pytest.raises(SystemExit) as refused:
        run(workspace)
    assert refused.value.code == 1 and "--record-hash" in capsys.readouterr().err
    corpus = run(workspace, "--record-hash")
    manifest = json.loads(workspace["manifest"].read_text())
    assert manifest["sources"][0]["sha256"] == hashlib.sha256(workspace["pdf"].read_bytes()).hexdigest()
    assert corpus["sources"][0]["id"] == "dk-testsrc" and corpus["synthetic"] is False
    workspace["pdf"].write_bytes(make_pdf([["changed"]]))
    with pytest.raises(SystemExit) as mismatch:
        run(workspace)
    assert mismatch.value.code == 1 and "sha256 does not match" in capsys.readouterr().err


def test_ids_follow_the_raw_split_and_junk_is_dropped_but_numbering_is_stable(workspace, capsys):
    corpus = run(workspace, "--record-hash")
    ids = [e["id"] for e in corpus["evidence"]]
    assert ids == ["ev-dk-testsrc-001", "ev-dk-testsrc-002"]  # the two paragraphs; the reference block (003) is junk
    assert corpus["evidence"][0]["passage"].startswith("Engage stakeholders") and corpus["evidence"][1]["passage"].startswith("Multi-objective")
    ingest = corpus["sources"][0]["ingest"]
    assert ingest["raw_passages"] == 3 and ingest["dropped"] == {"ev-dk-testsrc-003": ingest["dropped"]["ev-dk-testsrc-003"]}
    assert ingest["dropped"]["ev-dk-testsrc-003"] in ("citation-dense", "non-prose")  # the 31-character header never reaches the split (below PASSAGE_MIN)
    assert all(e["review_status"] == "candidate" and e["concepts"] == ["Evidence"] and e["origin"] == "pdf_extract" for e in corpus["evidence"])
    text = corpus["sources"][0]["text"]
    assert all(text[e["start"]:e["end"]] == e["passage"] for e in corpus["evidence"])
    assert "ingest" in corpus["sources"][0] and "at" not in corpus["sources"][0]["ingest"]  # no timestamp: rebuilding is idempotent
    again = run(workspace)
    assert again == corpus


def test_tags_promote_and_a_keep_tag_overrides_the_junk_filter(workspace):
    tags = {"ev-dk-testsrc-001": {"concepts": ["Guidance"], "keep": True}, "ev-dk-testsrc-003": {"keep": True}, "ev-dk-testsrc-002": {"keep": False}}
    tags_path = workspace["tmp"] / "tags.json"
    tags_path.write_text(json.dumps(tags))
    run(workspace, "--record-hash")
    with pytest.raises(SystemExit):  # promoting needs a reviewer handle
        run(workspace, "--tags", str(tags_path))
    corpus = run(workspace, "--tags", str(tags_path), "--reviewer", "wmobley")
    by_id = {e["id"]: e for e in corpus["evidence"]}
    assert set(by_id) == {"ev-dk-testsrc-001", "ev-dk-testsrc-003"}
    assert by_id["ev-dk-testsrc-001"]["review_status"] == "reviewed" and by_id["ev-dk-testsrc-001"]["concepts"] == ["Evidence", "Guidance"]
    assert by_id["ev-dk-testsrc-003"]["review_status"] == "candidate"
    assert corpus["sources"][0]["ingest"]["review"] == {"by": "wmobley", "date": "2026-11-16"}
    bad = workspace["tmp"] / "bad-tags.json"
    bad.write_text(json.dumps({"ev-dk-testsrc-001": {"concepts": ["Spaceship"]}}))
    with pytest.raises(SystemExit):
        run(workspace, "--tags", str(bad), "--reviewer", "wmobley")


def test_promote_sources_makes_every_kept_passage_reviewed_evidence_without_tags(workspace):
    # Whole-source promotion widens the retrieval pool without authoring: passages become reviewed, concepts stay ["Evidence"],
    # tagged passages keep their tags, and the reviewer handle is still required.
    run(workspace, "--record-hash")
    with pytest.raises(SystemExit):
        run(workspace, "--promote-sources", "all")
    tags_path = workspace["tmp"] / "tags.json"
    tags_path.write_text(json.dumps({"ev-dk-testsrc-001": {"concepts": ["Guidance"]}}))
    corpus = run(workspace, "--tags", str(tags_path), "--reviewer", "wmobley", "--promote-sources", "testsrc")
    by_id = {e["id"]: e for e in corpus["evidence"]}
    assert all(e["review_status"] == "reviewed" for e in by_id.values())
    assert by_id["ev-dk-testsrc-001"]["concepts"] == ["Evidence", "Guidance"] and by_id["ev-dk-testsrc-002"]["concepts"] == ["Evidence"]
    assert corpus["sources"][0]["ingest"]["review"]["by"] == "wmobley"
    untouched = run(workspace, "--reviewer", "wmobley", "--promote-sources", "othersrc")  # a key that names no source promotes nothing
    assert all(e["review_status"] == "candidate" for e in untouched["evidence"])


def test_links_add_the_entity_class_to_the_passage_and_unknown_entities_fail(workspace):
    links = {"links": [{"evidence_id": "ev-dk-testsrc-002", "entity": "urn:dss:method:moo", "status": "reviewed", "reviewer": "wmobley", "date": "2026-11-16"},
                       {"evidence_id": "ev-dk-othersrc-001", "entity": "urn:dss:method:moo", "status": "candidate"}]}
    links_path = workspace["tmp"] / "links.json"
    links_path.write_text(json.dumps(links))
    tags_path = workspace["tmp"] / "tags.json"
    tags_path.write_text(json.dumps({"ev-dk-testsrc-002": {"concepts": ["Guidance"]}}))
    corpus = run(workspace, "--record-hash", "--links", str(links_path), "--tags", str(tags_path), "--reviewer", "wmobley")
    moo = next(e for e in corpus["evidence"] if e["id"] == "ev-dk-testsrc-002")
    assert moo["concepts"] == ["Evidence", "Guidance", "ScientificMethod"]
    written = json.loads((workspace["out"] / "links.json").read_text())["links"]
    assert [l["evidence_id"] for l in written] == ["ev-dk-testsrc-002"]  # the other source's link is left for its own build
    links_path.write_text(json.dumps({"links": [{"evidence_id": "ev-dk-testsrc-002", "entity": "urn:dss:nope", "status": "candidate"}]}))
    with pytest.raises(SystemExit):
        run(workspace, "--links", str(links_path))


def test_built_part_loads_as_the_user_local_dss_layer_and_reviewed_passages_are_retrievable(workspace):
    from scientific_dss_kag.models import RetrievalRequest
    from scientific_dss_kag.retrieval import Retriever
    tags_path = workspace["tmp"] / "tags.json"
    tags_path.write_text(json.dumps({"ev-dk-testsrc-001": {"concepts": ["Guidance"]}}))
    run(workspace, "--record-hash", "--tags", str(tags_path), "--reviewer", "wmobley")
    r = Retriever(domain="groundwater-subsidence")
    unit = r.layers["dss"]
    assert [p["location"] for p in unit.parts] == ["builtin", "user"] and "dk-testsrc" in unit.sources
    found = r.retrieve(RetrievalRequest(query="engage stakeholders iteratively", mode="hybrid", layers=["dss"], k=3))
    assert [x["evidence"]["id"] for x in found["results"]] == ["ev-dk-testsrc-001"] and found["results"][0]["layer"] == "dss"


def test_writing_inside_the_repository_needs_redistributable_sources(workspace, capsys):
    repo = workspace["tmp"] / "repo"
    (repo / "knowledge" / "dss").mkdir(parents=True)
    run(workspace, "--record-hash", out=repo / "knowledge" / "dss")  # public-domain source: allowed
    manifest = json.loads(workspace["manifest"].read_text())
    manifest["sources"][0]["redistributable"] = False
    workspace["manifest"].write_text(json.dumps(manifest))
    with pytest.raises(SystemExit) as refused:
        run(workspace, out=repo / "knowledge" / "dss")
    assert refused.value.code == 1 and "redistributable" in capsys.readouterr().err
    run(workspace)  # outside the repository is fine


def test_unknown_source_and_missing_pdf_are_clear_errors(workspace, capsys):
    with pytest.raises(SystemExit):
        run(workspace, "--sources", "nope")
    assert "unknown sources" in capsys.readouterr().err
    manifest = json.loads(workspace["manifest"].read_text())
    manifest["sources"][0]["pdf"] = str(workspace["tmp"] / "missing.pdf")
    workspace["manifest"].write_text(json.dumps(manifest))
    with pytest.raises(SystemExit):
        run(workspace, "--sources", "testsrc")
    assert "download it first" in capsys.readouterr().err


@pytest.mark.skipif(not build.pdftotext_available(), reason="poppler's pdftotext is not installed")
def test_pdftotext_extractor_is_used_when_present_and_recorded(workspace):
    corpus = run(workspace, "--record-hash", extractor="pdftotext")
    ingest = corpus["sources"][0]["ingest"]
    assert ingest["extractor"] == "pdftotext" and ingest["extractor_version"] and ingest["pages"] == 3
    assert corpus["evidence"][0]["passage"].startswith("Engage stakeholders")


def test_running_headers_footers_and_boilerplate_are_stripped():
    topics = ["stakeholders", "usability", "funding", "maintenance"]
    pages = []
    for n, topic in enumerate(topics, 1):
        pages.append(f"Journal of Testing 12(3)\nA real paragraph about {topic} that differs on every page and must survive the cleaning step intact.\n{n} of 4\nDownloaded from https://example.org/x on 2026")
    text = "\n\n".join(pages)
    cleaned = build.strip_running_lines(text, 4)
    assert "Journal of Testing" not in cleaned and "Downloaded from" not in cleaned and " of 4" not in cleaned
    assert cleaned.count("A real paragraph about") == 4  # recurring lines go, varying body lines stay
    assert build.is_junk("See the Terms and Conditions (https://onlinelibrary.wiley.com/terms-and-conditions) on Wiley Online Library for rules of use.") == "boilerplate"


def test_conservative_cleaning_keeps_wrapped_citations_and_citation_dense_prose():
    page = "Journal of Things 12 (2020) 1\nUptake is low (Smith et al.,\n2010).\nMore text on this page about uptake and use.\n"
    text = "\n\n".join(page.replace("2010", str(2010 + i)) for i in range(4))
    legacy = build.strip_running_lines(text, 4)
    conservative = build.strip_running_lines(text, 4, "conservative")
    assert "Journal of Things" not in legacy and "Journal of Things" not in conservative  # the header goes either way
    assert "2010)." not in legacy and "2010)." in conservative  # the wrapped citation tail survives only in conservative mode
    prose = ("Such decisions require a compromise around social, economic and environmental issues, with many alternatives and "
             "sources of uncertainty to weigh (French and Geldermann, 2005; Liu et al., 2008; Matthies et al., 2007; Reichert et al., 2015). "
             "This renders the decision process difficult for the people involved.")
    entry = ("Smith, J., Lee, K., 2011. A title about things. Journal 12, 1-10. Jones, A., 2012. Another title. Journal 13, 2-20. "
             "Brown, B., 2013. Third title here. Journal 14, 3-30. White, C., 2014. Fourth title. Journal 15, 4-40.")
    assert build.is_junk(prose) == "citation-dense" and build.is_junk(prose, "conservative") is None
    assert build.is_junk(entry) == "citation-dense" and build.is_junk(entry, "conservative") == "citation-dense"
