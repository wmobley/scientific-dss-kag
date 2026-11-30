"""Admin: corpus creation from PDFs, access control, atomic storage, deletion, index endpoints. Offline: PDFs are built here."""
import hashlib
import json
import pytest
from fastapi.testclient import TestClient
from scientific_dss_kag import admin
from scientific_dss_kag.api import create_app
from scientific_dss_kag.domain import available_domains, is_user_domain
from scientific_dss_kag.models import RetrievalRequest
from scientific_dss_kag.openai_provider import ProviderError
from scientific_dss_kag.retrieval import Retriever
from scientific_dss_kag.settings import OpenAISettings

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PARAGRAPH_A = ("Groundwater withdrawals lower hydraulic head in an aquifer system and the resulting stress can compact fine grained interbeds. "
               "Compaction below the preconsolidation head is largely permanent.")
PARAGRAPH_B = ("Land surface displacement is measured with extensometers and satellite methods, while head is measured in monitoring wells. "
               "Vertical datums must be reconciled before simulated and observed values are compared.")


def make_pdf(pages):
    """A minimal valid PDF; each page is a list of text lines."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        content = "BT /F1 11 Tf 14 TL 40 760 Td " + " ".join(f"({l.replace(chr(92), '').replace('(', '[').replace(')', ']')}) Tj T*" for l in lines) + " ET"
        stream = content.encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        content_number = len(objects)
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>" % content_number)
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def wrap(text, width=70):
    words, lines, line = text.split(), [], ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return lines + [line]


GOOD_PDF = make_pdf([wrap(PARAGRAPH_A) + [""] + wrap(PARAGRAPH_B)])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DSS_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


LOCAL = "http://127.0.0.1:8091"


def local(app):
    return TestClient(app, base_url=LOCAL)


def make_client(**kwargs):
    kwargs.setdefault("admin_token", TOKEN)
    app = create_app(OpenAISettings(enabled=False, api_key=""), domain="groundwater-subsidence", store=kwargs.pop("store", None), **kwargs)
    return local(app)


def new_corpus(client, name="my-papers"):
    assert client.post("/admin/domains", json={"name": name, "title": "My papers"}, headers=AUTH).status_code == 200
    return name


def preview(client, name, data=GOOD_PDF):
    return client.post(f"/admin/domains/{name}/preview", content=data, headers={**AUTH, "X-Filename": "paper one.pdf"})


def confirm(client, name, preview_id, **extra):
    body = {"preview_id": preview_id, "title": "Paper one", "license": "CC-BY-4.0", "origin": "doi:10.0/example", **extra}
    return client.post(f"/admin/domains/{name}/confirm", json=body, headers=AUTH)


# ---------- access control ----------

def test_admin_surface_does_not_exist_without_a_token(env):
    client = make_client(admin_token="")
    for method, path in (("get", "/admin"), ("get", "/admin.js"), ("get", "/admin/domains"), ("post", "/admin/domains")):
        assert getattr(client, method)(path).status_code == 404
    assert client.get("/health").json()["admin_enabled"] is False


def test_token_and_localhost_are_both_required(env):
    client = make_client()
    assert client.get("/admin/domains").status_code == 401
    assert client.post("/admin/domains").status_code == 401  # auth is checked before the body, so a bad body does not reveal anything
    assert client.get("/admin/domains", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/admin/domains", headers={"Authorization": f"Basic {TOKEN}"}).status_code == 401
    assert client.get("/admin/domains", headers=AUTH).status_code == 200
    assert TestClient(client.app, base_url="http://evil.example").get("/admin/domains", headers=AUTH).status_code == 403
    assert client.get("/admin/domains", headers={**AUTH, "Origin": "http://evil.example"}).status_code == 403
    assert client.get("/admin/domains", headers={**AUTH, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/admin").status_code == 200 and client.get("/admin.js").status_code == 200


def test_unauthenticated_uploads_get_the_small_body_limit(env):
    client = make_client()
    assert client.post("/admin/domains/x/preview", content=b"x" * 70000).status_code == 413
    assert client.post("/admin/domains/x/preview", content=b"x" * 70000, headers={"Authorization": "Bearer wrong"}).status_code == 413


# ---------- domains ----------

def test_create_validates_names_and_never_shadows_a_builtin(env):
    client = make_client()
    for bad in ("", "Upper", "-lead", "has space", "a/b", "..", "x" * 61, None, 5):
        assert client.post("/admin/domains", json={"name": bad, "title": "t"}, headers=AUTH).status_code == 422
    assert client.post("/admin/domains", json={"name": "my-papers", "title": ""}, headers=AUTH).status_code == 422
    assert client.post("/admin/domains", json={"name": "groundwater-subsidence", "title": "t"}, headers=AUTH).status_code == 409
    new_corpus(client)
    assert client.post("/admin/domains", json={"name": "my-papers", "title": "t"}, headers=AUTH).status_code == 409
    assert is_user_domain("my-papers") and "my-papers" in available_domains()
    assert not (env / "data" / "domains" / "my-papers" / "x").exists()


def test_a_new_corpus_is_valid_empty_and_claims_nothing_aligned(env):
    client = make_client()
    name = new_corpus(client)
    retriever = Retriever(domain=name)
    assert retriever.evidence == [] and retriever.corpus["synthetic"] is False
    assert json.loads((env / "data/domains" / name / "crosswalk.json").read_text())["entries"] == []
    assert client.post("/admin/active-domain", json={"name": name}, headers=AUTH).json()["active"] == name
    assert client.post("/evaluate", json={"k": 3}).status_code == 422  # no benchmark for a user corpus
    assert client.get("/health").json()["synthetic"] is False


def test_a_user_directory_cannot_shadow_a_builtin_domain(env):
    import shutil
    from scientific_dss_kag.domain import user_domains_dir
    src = user_domains_dir()
    shutil.copytree("domains/groundwater-subsidence", src / "groundwater-subsidence")
    (src / "groundwater-subsidence" / "corpus.json").write_text(json.dumps({"version": "1", "synthetic": False, "sources": [], "evidence": []}))
    assert not is_user_domain("groundwater-subsidence") and len(Retriever(domain="groundwater-subsidence").evidence) == 5


def test_builtin_domains_are_read_only(env):
    client = make_client()
    assert preview(client, "groundwater-subsidence").status_code == 403
    assert client.delete("/admin/domains/groundwater-subsidence/sources/gw-drawdown", headers=AUTH).status_code == 403
    assert client.post("/admin/domains/nope/preview", content=GOOD_PDF, headers=AUTH).status_code == 404


# ---------- PDF -> preview -> confirm ----------

def test_preview_writes_nothing_and_confirm_stores_verified_reviewed_passages(env):
    client = make_client()
    name = new_corpus(client)
    before = (env / "data/domains" / name / "corpus.json").read_text()
    body = preview(client, name).json()
    assert body["pages"] == 1 and len(body["passages"]) >= 1 and body["filename"] == "paper one.pdf"
    assert (env / "data/domains" / name / "corpus.json").read_text() == before
    done = confirm(client, name, body["preview_id"])
    assert done.status_code == 200 and done.json()["indexes_stale"] is True
    retriever = Retriever(domain=name)  # re-validates hashes, offsets and concepts
    assert retriever.evidence and all(e.review_status == "reviewed" and e.origin == "admin_pdf_upload" and e.concepts == ["Evidence"] for e in retriever.evidence)
    source = next(iter(retriever.sources.values()))
    assert source["license"] == "CC-BY-4.0" and source["origin"] == "doi:10.0/example" and source["ingest"]["method"] == "admin_pdf_upload"
    assert hashlib.sha256(source["text"].encode()).hexdigest() == retriever.evidence[0].source_hash
    assert "Groundwater withdrawals" in " ".join(e.passage for e in retriever.evidence)
    assert confirm(client, name, body["preview_id"]).status_code == 404  # a preview is single use


def test_confirmed_passages_are_retrievable_and_the_active_corpus_reloads(env):
    client = make_client()
    name = new_corpus(client)
    client.post("/admin/active-domain", json={"name": name}, headers=AUTH)
    assert client.post("/retrieve", json={"query": "preconsolidation head compaction", "mode": "hybrid", "k": 2}).json()["results"] == []
    confirm(client, name, preview(client, name).json()["preview_id"])
    out = client.post("/retrieve", json={"query": "preconsolidation head compaction", "mode": "hybrid", "k": 2}).json()
    assert out["results"] and out["synthetic"] is False
    assert client.get("/corpus").json()["sources"][0]["license"] == "CC-BY-4.0"


def test_dropping_passages_and_bad_confirm_input(env):
    client = make_client()
    name = new_corpus(client)
    pdf = make_pdf([wrap(PARAGRAPH_A * 9), [""] + wrap(PARAGRAPH_B * 9)])
    body = preview(client, name, pdf).json()
    assert len(body["passages"]) >= 3
    for extra, status in (({"drop": [99]}, 422), ({"drop": ["0"]}, 422), ({"drop": [True]}, 422), ({"drop": list(range(len(body["passages"])))}, 422),
                          ({"title": ""}, 422), ({"license": " "}, 422), ({"origin": None}, 422), ({"preview_id": "nope"}, 404)):
        assert confirm(client, name, **{"preview_id": body["preview_id"], **extra}).status_code == status, extra
    done = confirm(client, name, body["preview_id"], drop=[0]).json()
    assert done["passages"] == len(body["passages"]) - 1
    assert body["passages"][0]["text"] not in " ".join(e.passage for e in Retriever(domain=name).evidence)


def test_the_same_text_twice_is_refused_and_a_preview_belongs_to_one_corpus(env):
    client = make_client()
    name, other = new_corpus(client), new_corpus(client, "other")
    first = preview(client, name).json()
    assert confirm(client, name, first["preview_id"]).status_code == 200
    assert confirm(client, name, preview(client, name).json()["preview_id"]).status_code == 409
    assert confirm(client, other, preview(client, name).json()["preview_id"]).status_code == 404


@pytest.mark.parametrize("data, code", [
    (b"not a pdf at all", "not_a_pdf"),
    (b"%PDF-1.4\ngarbage that is not a document", "pdf_unreadable"),
    (make_pdf([[""]]), "pdf_no_text"),
    (make_pdf([["tiny"]]), "pdf_no_text"),
])
def test_bad_pdfs_are_refused_without_writing(env, data, code):
    client = make_client()
    name = new_corpus(client)
    response = preview(client, name, data)
    assert response.status_code == 422 and response.json()["detail"]["code"] == code
    assert Retriever(domain=name).evidence == []


def test_page_and_size_caps(env, monkeypatch):
    client = make_client()
    name = new_corpus(client)
    monkeypatch.setattr(admin, "MAX_PAGES", 1)
    assert preview(client, name, make_pdf([wrap(PARAGRAPH_A), wrap(PARAGRAPH_B)])).json()["detail"]["code"] == "pdf_too_long"
    monkeypatch.setattr(admin, "MAX_PAGES", 200)
    monkeypatch.setattr(admin, "MAX_CHARS", 50)
    assert preview(client, name).json()["detail"]["code"] == "pdf_too_much_text"
    monkeypatch.setattr(admin, "MAX_CHARS", 2_000_000)
    monkeypatch.setattr(admin, "MAX_PASSAGES", 1)
    assert preview(client, name, make_pdf([wrap(PARAGRAPH_A * 3), [""] + wrap(PARAGRAPH_B * 3)])).json()["detail"]["code"] == "pdf_too_many_passages"
    monkeypatch.setattr(admin, "MAX_PDF_BYTES", 100)
    assert preview(make_client(), name).status_code == 413


def test_encrypted_pdfs_are_refused(env):
    from io import BytesIO
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(BytesIO(GOOD_PDF)))
    try:
        writer.encrypt("secret", algorithm="RC4-128")
    except Exception:
        pytest.skip("this pypdf build cannot write encrypted files without the crypto extra")
    buffer = BytesIO()
    writer.write(buffer)
    client = make_client()
    name = new_corpus(client)
    assert preview(client, name, buffer.getvalue()).json()["detail"]["code"] in {"pdf_encrypted", "pdf_unreadable"}


def test_preview_expiry_and_capacity():
    now = [0.0]
    store = admin.PreviewStore(ttl=10, limit=2, clock=lambda: now[0])
    a, b = store.put("d", "f", ["p"], 1), store.put("d", "f", ["p"], 1)
    store.put("d", "f", ["p"], 1)  # evicts the oldest
    with pytest.raises(admin.AdminError):
        store.take(a, "d")
    assert store.take(b, "d")
    now[0] = 11
    with pytest.raises(admin.AdminError):
        store.take(b, "d")


def test_splitting_is_exact_bounded_and_drops_fragments():
    text = "First paragraph here.\n\n" + ("A long sentence about aquifers and head. " * 80) + "\n\nshort\n\nA last reasonably long paragraph about monitoring wells."
    passages = admin.split_passages(text)
    assert all(admin.PASSAGE_MIN <= len(p) <= admin.PASSAGE_TARGET for p in passages) and "short" not in passages
    source, evidence = admin.build_records(passages, "t", "l", "o")
    assert all(source["text"][e["start"]:e["end"]] == e["passage"] for e in evidence)
    assert "captured" in admin.split_passages("Fresh water not cap\u00ad tured by wells is redirected upward as diffuse leakage to the coast.")[0]
    assert admin.split_passages("hyphen-\nated word split across a line, long enough to keep as a passage here.")[0].startswith("hyphenated word")


def test_failed_validation_leaves_the_corpus_untouched(env, monkeypatch):
    client = make_client()
    name = new_corpus(client)
    path = env / "data/domains" / name / "corpus.json"
    before = path.read_text()
    original = admin.build_records

    def broken(*args, **kwargs):
        source, evidence = original(*args, **kwargs)
        evidence[0]["start"] += 1  # offsets no longer match the text
        return source, evidence
    monkeypatch.setattr(admin, "build_records", broken)
    assert confirm(client, name, preview(client, name).json()["preview_id"]).json()["detail"]["code"] == "corpus_invalid"
    assert path.read_text() == before and not list(path.parent.glob(".*.tmp"))


# ---------- delete, sources, active domain ----------

def test_delete_source_and_listing(env):
    client = make_client()
    name = new_corpus(client)
    confirm(client, name, preview(client, name).json()["preview_id"])
    listing = client.get(f"/admin/domains/{name}/sources", headers=AUTH).json()
    source_id = listing["sources"][0]["id"]
    assert client.delete(f"/admin/domains/{name}/sources/nope", headers=AUTH).status_code == 404
    removed = client.delete(f"/admin/domains/{name}/sources/{source_id}", headers=AUTH).json()
    assert removed["passages_removed"] == len(listing["sources"][0]["passages"])
    assert Retriever(domain=name).evidence == [] and client.get(f"/admin/domains/{name}/sources", headers=AUTH).json()["sources"] == []
    assert client.get("/admin/domains/nope/sources", headers=AUTH).status_code == 404


def test_active_domain_switch_and_summary(env):
    client = make_client()
    name = new_corpus(client)
    summary = {d["name"]: d for d in client.get("/admin/domains", headers=AUTH).json()["domains"]}
    assert summary[name]["user_created"] and not summary["groundwater-subsidence"]["user_created"] and summary["groundwater-subsidence"]["active"]
    assert client.post("/admin/active-domain", json={"name": "../etc"}, headers=AUTH).status_code == 404
    assert client.post("/admin/active-domain", json={"name": name}, headers=AUTH).status_code == 200
    assert client.get("/health").json()["domain"] == name


# ---------- indexes ----------

class FakeStore:
    def __init__(self, rows=None):
        self.rows, self.calls = rows or [], []

    def status(self, domain):
        return self.rows

    def replace_domain(self, domain, model, corpus_hash, rows):
        self.calls.append((domain, model, corpus_hash, len(rows)))
        return len(rows)


class FakeProvider:
    settings = OpenAISettings(enabled=False, api_key="")

    def embed_corpus(self, evidence):
        return [[0.1, 0.2]] * len(evidence), {"calls": 1}

    def close(self):
        pass


def test_index_status_and_pgvector_rebuild_use_the_existing_builder(env):
    store = FakeStore()
    client = local(create_app(provider=FakeProvider(), domain="groundwater-subsidence", store=store, admin_token=TOKEN))
    name = new_corpus(client)
    assert client.post(f"/admin/domains/{name}/reindex/pgvector", headers=AUTH).json()["detail"]["code"] == "nothing_to_index"
    confirm(client, name, preview(client, name).json()["preview_id"])
    state = client.get(f"/admin/domains/{name}/index", headers=AUTH).json()
    assert state["pgvector"]["state"] == "missing" and "1 batched" in state["pgvector"]["expected_model_calls"] and state["kag"]["state"] == "manual"
    built = client.post(f"/admin/domains/{name}/reindex/pgvector", headers=AUTH).json()
    assert built["rows"] == len(Retriever(domain=name).evidence) and store.calls[0][0] == name
    retriever = Retriever(domain=name)
    model = FakeProvider.settings.embedding_model
    store.rows = [{"embedding_model": model, "rows": built["rows"], "dimension": 2, "corpus_hash": retriever.corpus_hash, "built_at": "now"}]
    assert client.get(f"/admin/domains/{name}/index", headers=AUTH).json()["pgvector"]["state"] == "current"
    confirm(client, name, preview(client, name, make_pdf([wrap(PARAGRAPH_B * 2)])).json()["preview_id"])
    assert client.get(f"/admin/domains/{name}/index", headers=AUTH).json()["pgvector"]["state"] == "stale"


def test_pgvector_rebuild_without_a_store_or_with_a_provider_error(env):
    client = make_client()
    name = new_corpus(client)
    assert client.post(f"/admin/domains/{name}/reindex/pgvector", headers=AUTH).status_code == 503
    assert client.get(f"/admin/domains/{name}/index", headers=AUTH).json()["pgvector"]["state"] == "unavailable"

    class Failing(FakeProvider):
        def embed_corpus(self, evidence):
            raise ProviderError("provider_disabled", "disabled", 503)
    client = local(create_app(provider=Failing(), domain="groundwater-subsidence", store=FakeStore(), admin_token=TOKEN))
    confirm(client, name, preview(client, name).json()["preview_id"])
    assert client.post(f"/admin/domains/{name}/reindex/pgvector", headers=AUTH).json()["detail"]["code"] == "provider_disabled"


def test_kag_rebuild_only_exports_the_csv_and_lists_the_steps(env):
    client = make_client()
    name = new_corpus(client)
    confirm(client, name, preview(client, name).json()["preview_id"])
    out = client.post(f"/admin/domains/{name}/reindex/kag", headers=AUTH).json()
    assert out["state"] == "manual" and out["rows"] >= 1 and any("kag_ingest.py" in s for s in out["steps"])
    csv_text = open(out["csv_path"]).read()
    assert csv_text.startswith("idx,") and "ev-up-" in csv_text


def test_single_newline_text_is_split_into_paragraphs_by_ragged_sentence_ends():
    """pypdf emits one newline per line and none between paragraphs; the splitter must still find paragraph boundaries."""
    from scientific_dss_kag.admin import _paragraphs
    a = wrap(PARAGRAPH_A * 2)   # several full-width lines ending in a short line that closes a sentence
    b = wrap(PARAGRAPH_B * 2)
    paragraphs = _paragraphs("\n".join(a + b))
    assert len(paragraphs) == 2 and paragraphs[0].startswith(PARAGRAPH_A[:30]) and paragraphs[1].startswith(PARAGRAPH_B[:30])
    # a sentence that merely ends at a full-width line is not a break
    assert len(_paragraphs("\n".join(wrap(PARAGRAPH_A * 3, width=70)[:-1]))) == 1
    # blank lines still separate paragraphs, and very short blocks are kept whole
    assert len(_paragraphs("one line only")) == 1 and len(_paragraphs("A.\n\nB.")) == 2
