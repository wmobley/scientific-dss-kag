import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import find_repository_copies as f  # noqa: E402


def paper(key, decision="include", pdf=None):
    return {"openalex_id": f"https://openalex.org/{key}", "title": key, "pdf_url": pdf, "screen": {"decision": decision}}


def test_missing_takes_failed_and_linkless_papers_and_leaves_pending_ones(tmp_path):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text(json.dumps({"candidates": [paper("W1", pdf="https://p/1.pdf"), paper("W2", pdf="https://p/2.pdf"),
                                              paper("W3", decision="exclude")]}))
    two.write_text(json.dumps({"candidates": [paper("W1"), paper("W4"), paper("W5", pdf="https://p/5.pdf")]}))
    downloads = {"W1": {"ok": False, "reason": "http_403"}, "W2": {"ok": True}}
    assert [short for short in (f.short_id(p["openalex_id"]) for p in f.missing([one, two], downloads))] == ["W1", "W4"]


def test_alternatives_put_repositories_first_and_skip_the_tried_and_closed_links():
    work = {"locations": [
        {"is_oa": True, "pdf_url": "https://publisher/x.pdf", "source": {"type": "journal"}},
        {"is_oa": True, "pdf_url": "https://tried/x.pdf", "source": {"type": "repository"}},
        {"is_oa": False, "pdf_url": "https://closed/x.pdf", "source": {"type": "repository"}},
        {"is_oa": True, "pdf_url": "https://pmc/x.pdf", "source": {"type": "repository"}},
        {"is_oa": True, "pdf_url": "http://insecure/x.pdf", "source": {"type": "repository"}},
        {"is_oa": True, "pdf_url": None, "source": None},
    ]}
    assert f.alternatives(work, "https://tried/x.pdf") == ["https://pmc/x.pdf", "https://publisher/x.pdf"]


def test_run_tries_links_in_order_records_the_winner_and_merge_copies_it(tmp_path, monkeypatch):
    pdfs = tmp_path
    (pdfs / "downloads.json").write_text(json.dumps({"W1": {"ok": False, "reason": "http_403", "url": "https://a"}}))
    works = {"W1": {"locations": [{"is_oa": True, "pdf_url": "https://repo/1", "source": {"type": "repository"}},
                                  {"is_oa": True, "pdf_url": "https://other/1", "source": {"type": "journal"}}]},
             "W2": {"locations": []}}

    def fake_download(client, url, dest):
        if url == "https://repo/1":
            return {"ok": False, "reason": "not_pdf", "url": url}
        dest.write_bytes(b"%PDF-1")
        return {"ok": True, "url": url, "bytes": 6}

    monkeypatch.setattr(f, "download_pdf", fake_download)
    papers = [paper("W1", pdf="https://a"), paper("W2")]
    counts = f.run(papers, pdfs, None, {"W1": {"ok": False, "url": "https://a"}}, sleep=lambda s: None,
                   lookup=lambda client, keys: works)
    assert counts == {"ok": 1, "no_other_copy": 1}
    rec = json.loads((pdfs / "repository-downloads.json").read_text())["W1"]
    assert rec["ok"] and rec["url"] == "https://other/1" and [t["ok"] for t in rec["tried"]] == [False, True]
    assert f.merge(pdfs) == 1
    assert json.loads((pdfs / "downloads.json").read_text())["W1"]["source"] == "repository_retry"
    assert f.merge(pdfs) == 0
