"""Per-item human review of knowledge-layer links and drafted benchmark questions (the data behind /review).

Nothing here decides anything: it lists what a person must look at, with the passage text beside it, and records the decision
the person makes. Links are edited in the layer's links.json (accept -> reviewed, reset -> candidate, reject -> removed and
logged in links.rejected.json next to it). Question drafts are never modified: decisions and edits go to a sidecar
`<draft>.decisions.json`, and an explicit export writes the accepted cases to `<stem>.json`. Local file work only.
"""
import datetime
import json, math
import os
import re
import tempfile
import threading
from pathlib import Path
from .domain import KNOWLEDGE_DIR, _layer_dirs, layer_name, links_path, load_layer, resource_dir
from .entities import apply_link_review
from .retrieval import tokens, vector

BENCHMARKS_DIR = Path("experiments") / "benchmarks"
DRAFT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.draft\.json$")
REVIEWER = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MAX_TEXT = 4000
# Citation keys in a review paragraph (2026-11-20): bracket style ([SLC*20, OYC15]) and author-year style (Arnott, 2005;
# Smith et al. (2011)), resolved against the layer manifest's cited_as keys so the reviewer can check each key against the
# question's gold papers.
CITE_GROUP = re.compile(r"\[([^\[\]]{2,300})\]")
CITE_KEY = re.compile(r"[A-Za-z*\u2217+]{2,8}\d{2}[a-z]?")
AUTHOR_YEAR_KEY = re.compile(r"([A-Z][A-Za-z'\-]+?)((?:19|20)\d{2}[a-z]?)$")
MATCHED_PER_SOURCE = 3  # passages of each gold paper shown beside a paper-level question, best text match first
MATCH_FULL_LENGTH = 400  # characters; shorter passages are scaled down when matching
STOPWORDS = frozenset("a an the of in on for to and or is are was were be been by with as at from that this these those it its what which how why when does do did can could should would may might than then into about between among such there their they them we our not no also more most other some any each".split())
_lock = threading.Lock()


class ReviewError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code, self.status = code, status


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def _write_json(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _reviewer(value):
    if not isinstance(value, str) or not REVIEWER.match(value.strip()):
        raise ReviewError("reviewer_required", "Enter a reviewer handle (letters, digits, - and _; never a personal name).")
    return value.strip()


def _layer(name):
    try:
        return layer_name(name), None
    except ValueError as exc:
        raise ReviewError("layer_not_found", str(exc), 404) from None


# ---------- links ----------

def link_items(layer):
    """Every linked passage of a layer with its links, grouped by passage and ordered by evidence ID."""
    name, _ = _layer(layer)
    try:
        data = load_layer(name)
    except ValueError as exc:
        raise ReviewError("layer_not_found", str(exc), 404) from None
    path = links_path(layer=name)
    if not path.is_file():
        raise ReviewError("links_not_found", f"{path} not found; run from the repository root.", 404)
    links = json.loads(path.read_text())["links"]
    evidence = {e["id"]: e for e in data["corpus"]["evidence"]}
    sources = {s["id"]: s for s in data["corpus"]["sources"]}
    entities = {e["id"]: e for e in data["entities"]}
    items = {}
    for link in links:
        ev = evidence.get(link["evidence_id"])
        if ev is None:
            continue
        source = sources.get(ev["source_id"], {})
        item = items.setdefault(ev["id"], {"evidence_id": ev["id"], "source_id": ev["source_id"], "source_title": source.get("title", ""),
                                           "passage": ev["passage"], "links": []})
        entity = entities.get(link["entity"], {})
        item["links"].append({"entity": link["entity"], "label": entity.get("label", link["entity"]), "class": entity.get("class", "?"),
                              "aliases": entity.get("aliases", []), "status": link["status"], "reviewer": link.get("reviewer"), "date": link.get("date")})
    ordered = [items[k] for k in sorted(items)]
    counts = {"reviewed": 0, "candidate": 0}
    for item in ordered:
        for link in item["links"]:
            counts[link["status"]] = counts.get(link["status"], 0) + 1
    rejected = _rejections_path(path)
    return {"layer": name, "counts": counts, "rejected": len(json.loads(rejected.read_text())["rejected"]) if rejected.is_file() else 0, "items": ordered}


def _rejections_path(path):
    return path.with_name("links.rejected.json")


def decide_link(layer, evidence_id, entity, decision, reviewer):
    name, _ = _layer(layer)
    if decision not in ("accept", "reject", "reset"):
        raise ReviewError("bad_decision", "decision must be accept, reject or reset.")
    if not isinstance(evidence_id, str) or not isinstance(entity, str):
        raise ReviewError("bad_request", "evidence_id and entity are required.")
    reviewer = _reviewer(reviewer) if decision != "reset" else None
    path = links_path(layer=name)
    with _lock:
        doc = json.loads(path.read_text())
        match = [l for l in doc["links"] if l["evidence_id"] == evidence_id and l["entity"] == entity]
        if not match:
            raise ReviewError("link_not_found", "No such link.", 404)
        if decision == "reject":
            doc["links"] = [l for l in doc["links"] if l not in match]
            log_path = _rejections_path(path)
            log = json.loads(log_path.read_text()) if log_path.is_file() else {
                "note": "Links a person rejected in the review UI. They are removed from links.json; re-add one by hand to restore it.", "rejected": []}
            log["rejected"].append({"evidence_id": evidence_id, "entity": entity, "reviewer": reviewer, "date": _today()})
            _write_json(log_path, log)
            updated = doc
        else:
            updated = apply_link_review(doc, evidence_id, "reviewed" if decision == "accept" else "candidate", reviewer, _today(), entity)
        _write_json(path, updated)
    return {"evidence_id": evidence_id, "entity": entity, "decision": decision}


# ---------- drafted questions ----------

def _draft_path(file):
    if not isinstance(file, str) or not DRAFT_NAME.match(file):
        raise ReviewError("bad_file", "Name one of the *.draft.json files listed by the review page.")
    path = BENCHMARKS_DIR / file
    if not path.is_file():
        raise ReviewError("file_not_found", "No such draft file.", 404)
    return path


def _decisions_path(path):
    return path.with_name(path.name[:-len(".draft.json")] + ".decisions.json")


def _read_decisions(path):
    sidecar = _decisions_path(path)
    return json.loads(sidecar.read_text()).get("decisions", {}) if sidecar.is_file() else {}


def question_files():
    if not BENCHMARKS_DIR.is_dir():
        return []
    out = []
    for path in sorted(BENCHMARKS_DIR.glob("*.draft.json")):
        if not DRAFT_NAME.match(path.name):
            continue
        try:
            doc = json.loads(path.read_text())
        except ValueError:
            continue
        decisions = _read_decisions(path)
        accepted = sum(1 for d in decisions.values() if d.get("decision") == "accept")
        out.append({"file": path.name, "cases": len(doc.get("cases", [])), "decided": len(decisions), "accepted": accepted,
                    "review": doc.get("review"), "note": (doc.get("note") or "")[:200]})
    return out


def _matched_passages(query, evidence, source_ids, per_source=MATCHED_PER_SOURCE):
    """For a question with paper-level gold: the passages of each expected paper that best match the question text (no model
    call), so the reviewer can see what the paper says without opening it. Score = coverage of the question's terms weighted
    by how rare each term is within that paper, plus the offline hashed-vector cosine; passages shorter than
    MATCH_FULL_LENGTH characters are scaled down so headings and fragments do not outrank paragraphs."""
    query_terms = set(tokens(query)) - STOPWORDS or set(tokens(query))  # a question made only of stopwords still gets matches
    qv = vector(query)
    out = []
    for sid in source_ids:
        rows = [e for e in evidence.values() if e.get("source_id") == sid and e.get("review_status") == "reviewed"]
        if not rows or not query_terms:
            continue
        passage_terms = {e["id"]: set(tokens(e["passage"])) for e in rows}
        df = {t: sum(1 for ts in passage_terms.values() if t in ts) for t in query_terms}
        idf = {t: math.log((len(rows) + 1) / (df[t] + 1)) + 1 for t in query_terms}
        total = sum(idf.values())
        scored = []
        for e in rows:
            coverage = sum(idf[t] for t in query_terms if t in passage_terms[e["id"]]) / total
            cosine = sum(a * b for a, b in zip(qv, vector(e["passage"])))
            length_factor = min(1.0, len(e["passage"]) / MATCH_FULL_LENGTH)
            scored.append(((coverage + 0.5 * cosine) * length_factor, e["id"]))
        scored.sort(key=lambda x: (-x[0], x[1]))
        out += [eid for _, eid in scored[:per_source]]
    return out


def _citation_index(layer):
    """cited_as key -> {"source_id", "title"} from the layer's manifest.json files (empty when there is none). The built-in
    directory is read even when it is not a complete layer: a layer whose text is user-local (edss) keeps its manifest there."""
    index = {}
    directories = [d for _, d in _layer_dirs(layer_name(layer))]
    builtin = resource_dir(KNOWLEDGE_DIR).joinpath(layer)
    if builtin not in directories:
        directories.insert(0, builtin)
    for directory in directories:
        path = directory / "manifest.json"
        if not path.is_file():
            continue
        for source in json.loads(path.read_text(encoding="utf-8")).get("sources", []):
            key = (source.get("cited_as") or "").strip("[]").replace("\u2217", "*")
            if key and source.get("key"):
                index[key] = {"source_id": f"dk-{source['key']}", "title": source.get("title", "")}
    return index


def citation_marks(text, index, gold):
    """Spans of `text` that cite a paper: [{start, end, key, source_id (None when the paper is not held), title, gold}],
    sorted and non-overlapping. Bracket keys are all marked; author-year citations are found only for held papers."""
    marks = []
    for group in CITE_GROUP.finditer(text):
        for match in CITE_KEY.finditer(group.group(1)):
            key = match.group(0).replace("\u2217", "*")
            hit = index.get(key)
            start = group.start(1) + match.start()
            marks.append({"start": start, "end": start + len(match.group(0)), "key": key, "source_id": hit["source_id"] if hit else None,
                          "title": hit["title"] if hit else "", "gold": bool(hit and hit["source_id"] in gold)})
    for key, hit in index.items():
        parts = AUTHOR_YEAR_KEY.match(key)
        if not parts:
            continue
        surname, year = parts.groups()
        pattern = rf"\b{re.escape(surname)}\b(?: et al\.| and [A-Z][\w'\-]+| & [A-Z][\w'\-]+)?,?\s\(?{re.escape(year)}(?![0-9a-z])"
        for match in re.finditer(pattern, text):
            marks.append({"start": match.start(), "end": match.end(), "key": key, "source_id": hit["source_id"], "title": hit["title"],
                          "gold": hit["source_id"] in gold})
    marks.sort(key=lambda m: (m["start"], -m["end"]))
    kept = []
    for mark in marks:
        if not kept or mark["start"] >= kept[-1]["end"]:
            kept.append(mark)
    return kept


def _draft_layer(doc):
    """The knowledge layer a draft's cases search (the first non-domain layer named by a case), dss when none is named."""
    for case in doc.get("cases", []):
        for layer in case.get("layers", []):
            if layer != "domain":
                return layer
    return "dss"


def question_items(file, layer=None):
    path = _draft_path(file)
    doc = json.loads(path.read_text())
    name, _ = _layer(layer or _draft_layer(doc))
    data = load_layer(name)
    evidence = {e["id"]: e for e in data["corpus"]["evidence"]}
    sources = {s["id"]: s for s in data["corpus"]["sources"]}
    decisions = _read_decisions(path)
    citations = _citation_index(name)
    key_of = {hit["source_id"]: key for key, hit in citations.items()}
    provenance = doc.get("provenance") or {}
    review_id = doc.get("review")
    review_title = sources.get(review_id, {}).get("title", review_id or "")
    cases = []
    for case in doc.get("cases", []):
        prov = provenance.get(case["id"], {})
        roles = [(prov["passage"], "drafted from")] if prov.get("passage") else []
        for key, role in (("expected_ids", "expected evidence"), ("supporting_ids", "supporting"), ("limiting_ids", "limiting")):
            roles += [(i, role) for i in case.get(key, []) if i not in {r[0] for r in roles}]
        expected_sources = case.get("expected_sources", [])
        verification = prov.get("verification") or {}
        if expected_sources:
            for sid in expected_sources:  # passages the model check found supporting come first
                roles += [(i, "supports the answer (model check)") for i in verification.get(sid, {}).get("supporting_passages", []) if i not in {r[0] for r in roles}]
            roles += [(i, "best match in a gold paper") for i in _matched_passages(case["query"], evidence, expected_sources) if i not in {r[0] for r in roles}]
        verdicts = [verification.get(sid, {}).get("verdict") for sid in expected_sources]
        flag = "no gold paper supported" if verdicts and all(v == "not_supported" for v in verdicts) else None
        passages = []
        for i, role in roles:
            e = evidence.get(i, {})
            source = sources.get(e.get("source_id"), {})
            item = {"id": i, "role": role, "source_id": e.get("source_id"), "source_title": source.get("title", ""),
                    "source_kind": source.get("kind", ""), "text": e.get("passage", "")}
            if role == "drafted from" and item["text"]:
                item["citations"] = citation_marks(item["text"], citations, set(expected_sources))
            passages.append(item)
        cases.append({
            "id": case["id"], "query": case["query"], "rubric": case.get("rubric", ""), "capability": case.get("capability"),
            "expected_sources": [{"id": s, "title": sources.get(s, {}).get("title", s), "cited_as": key_of.get(s), "verdict": verification.get(s, {}).get("verdict"),
                                  "reason": verification.get(s, {}).get("reason", "")} for s in expected_sources],
            "flag": flag,
            "cited_not_held": prov.get("cited_not_held", []), "answerable_without_citations": prov.get("answerable_without_citations"),
            "passages": passages, "decision": decisions.get(case["id"]),
        })
    exported = path.with_name(path.name[:-len(".draft.json")] + ".json")
    return {"file": path.name, "note": doc.get("note"), "drafting_model": doc.get("drafting_model"), "failures": len(doc.get("failures", [])),
            "verification": doc.get("verification"),
            "review": review_id, "review_title": review_title, "layer": name,
            "exported": exported.name if exported.is_file() else None, "cases": cases}


def decide_question(file, case_id, decision, reviewer, query=None, rubric=None, reason=None):
    """accept / reject / reset as before; `hold` keeps a question out of the exported set (listed under `held_out` with its
    reason) without rejecting it, e.g. when the gold check found no held passage that supports its gold papers."""
    path = _draft_path(file)
    if decision not in ("accept", "reject", "hold", "reset"):
        raise ReviewError("bad_decision", "decision must be accept, reject, hold or reset.")
    doc = json.loads(path.read_text())
    original = next((c for c in doc.get("cases", []) if c["id"] == case_id), None)
    if original is None:
        raise ReviewError("case_not_found", "No such question in the draft.", 404)
    for label, value in (("query", query), ("rubric", rubric), ("reason", reason)):
        if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT):
            raise ReviewError("bad_text", f"{label} must be non-empty text of at most {MAX_TEXT} characters.")
    sidecar = _decisions_path(path)
    with _lock:
        stored = json.loads(sidecar.read_text()) if sidecar.is_file() else {"note": f"Human decisions on {path.name}. The draft itself is never edited.", "decisions": {}}
        if decision == "reset":
            stored["decisions"].pop(case_id, None)
        else:
            entry = {"decision": decision, "reviewer": _reviewer(reviewer), "date": _today()}
            if query is not None and query.strip() != original["query"]:
                entry["query"] = query.strip()
            if rubric is not None and rubric.strip() != original.get("rubric", ""):
                entry["rubric"] = rubric.strip()
            if decision == "hold" and reason is not None:
                entry["reason"] = reason.strip()
            stored["decisions"][case_id] = entry
        _write_json(sidecar, stored)
    return {"id": case_id, "decision": decision}


def export_questions(file):
    """Write the accepted cases (edits applied) to <stem>.json. The draft and decisions files stay as they are."""
    path = _draft_path(file)
    doc = json.loads(path.read_text())
    decisions = _read_decisions(path)
    accepted, held = [], []
    for case in doc.get("cases", []):
        d = decisions.get(case["id"])
        if d and d["decision"] == "accept":
            accepted.append({**case, "query": d.get("query", case["query"]), "rubric": d.get("rubric", case.get("rubric", ""))})
        elif d and d["decision"] == "hold":
            held.append({"id": case["id"], "reason": d.get("reason", ""), "reviewer": d["reviewer"], "date": d["date"]})
    if not accepted:
        raise ReviewError("nothing_accepted", "Accept at least one question before exporting.")
    out = path.with_name(path.name[:-len(".draft.json")] + ".json")
    reviewers = sorted({decisions[c["id"]]["reviewer"] for c in accepted})
    with _lock:
        _write_json(out, {"note": f"Accepted one by one from {path.name} in the review UI by {', '.join(reviewers)}; edits are applied.",
                          "review": doc.get("review"), "held_out": held, "cases": accepted})
    return {"exported": out.name, "accepted": len(accepted), "rejected": sum(d["decision"] == "reject" for d in decisions.values()),
            "held": len(held), "undecided": len(doc.get("cases", [])) - len(decisions)}
