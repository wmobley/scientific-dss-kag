import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import download_wildfire_pdfs as d  # noqa: E402


def _screened():
    return {"candidates": [
        {"openalex_id": "https://openalex.org/W1", "pdf_url": "https://a.example/1.pdf", "screen": {"decision": "include"}},
        {"openalex_id": "https://openalex.org/W2", "pdf_url": "https://a.example/2.pdf", "screen": {"decision": "include"}},
        {"openalex_id": "https://openalex.org/W3", "pdf_url": "https://a.example/3.pdf", "screen": {"decision": "exclude"}},
        {"openalex_id": "https://openalex.org/W4", "pdf_url": "http://a.example/4.pdf", "screen": {"decision": "include"}},
        {"openalex_id": "https://openalex.org/W5", "pdf_url": None, "screen": {"decision": "include"}},
    ]}


def test_downloads_only_included_https_pdfs_and_resumes(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/2.pdf":
            return httpx.Response(200, content=b"<html>login</html>")
        return httpx.Response(200, content=b"%PDF-1.7 body")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    counts = d.run(_screened(), tmp_path, client, sleep=lambda s: None)
    assert counts == {"ok": 1, "not_pdf": 1}
    assert seen == ["/1.pdf", "/2.pdf"]  # the excluded and the plain-http papers are never fetched
    record = json.loads((tmp_path / "downloads.json").read_text())
    assert record["W1"]["ok"] and (tmp_path / "W1.pdf").read_bytes().startswith(b"%PDF-")
    assert not (tmp_path / "W2.pdf").exists()
    seen.clear()
    assert d.run(_screened(), tmp_path, client, sleep=lambda s: None) == {"already": 1, "not_pdf": 1}
    assert seen == ["/2.pdf"]
