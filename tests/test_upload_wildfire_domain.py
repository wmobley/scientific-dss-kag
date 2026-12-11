import argparse
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import upload_wildfire_domain as u  # noqa: E402

SCREENED = {"candidates": [
    {"openalex_id": "https://openalex.org/W1", "title": "Debris: volume after fire", "doi": "https://doi.org/10.1/x", "year": 2020,
     "screen": {"decision": "include"}},
    {"openalex_id": "https://openalex.org/W2", "title": "Soil", "doi": None, "year": None, "screen": {"decision": "include"}},
    {"openalex_id": "https://openalex.org/W3", "title": "Tax", "screen": {"decision": "exclude"}},
]}


def _args(tmp_path, apply=True):
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()
    (pdfs / "W1.pdf").write_bytes(b"%PDF-1 one")
    (pdfs / "downloads.json").write_text(json.dumps({"W1": {"ok": True, "title": "Debris: volume after fire"},
                                                     "W2": {"ok": False, "reason": "not_pdf"}}))
    return argparse.Namespace(project="idss-wildfire", domain="wildfire-recovery", pdfs=pdfs, mirror=tmp_path / "mirror",
                              create=True, apply=apply)


def test_references_take_included_papers_only():
    refs = u.references(SCREENED)
    assert refs == [{"key": "W1", "title": "Debris: volume after fire", "doi": "10.1/x", "year": 2020}, {"key": "W2", "title": "Soil"}]


def test_a_paper_in_two_rounds_is_listed_once():
    both = {"candidates": SCREENED["candidates"] + [dict(SCREENED["candidates"][0], title="Again")]}
    assert [r["key"] for r in u.references(both)] == ["W1", "W2"]


def test_main_joins_every_rounds_screened_file(tmp_path, capsys):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text(json.dumps({"candidates": SCREENED["candidates"][:1]}))
    two.write_text(json.dumps({"candidates": SCREENED["candidates"][1:]}))
    pdfs = _args(tmp_path).pdfs
    u.main(["--token-file", str(tmp_path / "unused"), "--screened", str(one), str(two), "--pdfs", str(pdfs)])
    report = json.loads(capsys.readouterr().out)
    assert report["references"] == 2 and report["pdfs_ready"] == 1 and report["mode"].startswith("dry run")


def test_only_downloaded_lists_papers_with_a_pdf(tmp_path):
    args = _args(tmp_path, apply=False)
    args.only_downloaded = True
    assert u.run(args, SCREENED, None)["references"] == 1


def test_a_list_over_the_request_limit_stops_before_sending(tmp_path):
    big = {"candidates": [{"openalex_id": f"W{i}", "title": "t" * 400, "screen": {"decision": "include"}}
                          for i in range(400)]}
    with pytest.raises(u.UploadError, match="only-downloaded"):
        u.run(_args(tmp_path, apply=False), big, None)


def test_dry_run_sends_nothing(tmp_path):
    result = u.run(_args(tmp_path, apply=False), SCREENED, service=None)
    assert result["references"] == 2 and result["pdfs_ready"] == 1 and "dry run" in result["mode"]


def test_apply_creates_sets_uploads_mirrors_and_resumes(tmp_path):
    calls, uploads, created = [], [], {}

    def handler(request):
        calls.append((request.method, request.url.path, dict(request.url.params)))
        assert request.headers["authorization"] == "Bearer tok"
        if request.url.path == "/me":
            return httpx.Response(200, json={"projects": created.get("projects", {}), "can_create_projects": True})
        if request.url.path == "/domains" and request.method == "GET":
            return httpx.Response(200, json={"domains": created.get("domains", [])})
        if request.url.path == "/projects":
            created["projects"] = {"idss-wildfire": "admin"}
            return httpx.Response(201, json={})
        if request.url.path == "/domains":
            created["domains"] = [{"id": "wildfire-recovery"}]
            return httpx.Response(201, json={})
        if request.url.path.endswith("/references"):
            assert json.loads(request.content)["review_upload"] is None
            return httpx.Response(200, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"uploads": uploads})
        assert request.headers["content-type"] == "application/pdf"
        uploads.append({"id": "up-000000000001", "reference_key": request.url.params["reference_key"]})
        return httpx.Response(201, json={"id": "up-000000000001"})

    service = u.Service("tok", client=httpx.Client(base_url=u.API, transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    args = _args(tmp_path)
    first = u.run(args, SCREENED, service)
    assert first == {"project_created": 1, "domain_created": 1, "references_set": 2, "uploaded": 1, "mirrored": 1}
    post = [c for c in calls if c[1].endswith("/uploads") and c[0] == "POST"][0]
    assert post[2] == {"filename": "Debris-volume-after-fire.pdf", "reference_key": "W1"}
    assert (tmp_path / "mirror/idss-wildfire/wildfire-recovery/up-000000000001.pdf").read_bytes() == b"%PDF-1 one"
    calls.clear()
    second = u.run(args, SCREENED, service)
    assert second["already_uploaded"] == 1 and "uploaded" not in second and "mirrored" not in second
    assert second["project_existed"] == second["domain_existed"] == 1
    assert not [c for c in calls if c[0] == "POST" and c[1] in ("/projects", "/domains")]


def test_errors_never_carry_the_body(tmp_path):
    service = u.Service("tok", client=httpx.Client(base_url=u.API, transport=httpx.MockTransport(
        lambda r: httpx.Response(403, json={"detail": {"code": "not_allowed", "message": "secret"}}))))
    with pytest.raises(u.UploadError) as info:
        u.run(_args(tmp_path), SCREENED, service)
    assert "not_allowed" in str(info.value) and "secret" not in str(info.value)


def test_token_file_must_be_private(tmp_path):
    path = tmp_path / "t"
    path.write_text("tok")
    path.chmod(0o644)
    with pytest.raises(u.UploadError):
        u.read_token(path)
    path.chmod(0o600)
    assert u.read_token(path) == "tok"
