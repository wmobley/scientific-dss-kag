"""Paper cards: one model-written summary record per source of a knowledge layer, made once at ingestion
(scripts/draft_paper_cards.py) and used by the card-first retrieval strategy to pick the papers whose passages are ranked.

Cards are derived from copyrighted paper text, so they live only in the user-local layer directory
($DSS_DATA_DIR/knowledge/<layer>/cards.json), never in the package, and carry `review_status` (candidate until a reviewer
accepts them; rejected cards are not used). The text a card contributes to retrieval is its summary, its finding labels,
its method/setting line and its keywords, in the paper's own vocabulary."""
import hashlib, json, re
from dataclasses import dataclass
from pathlib import Path
from .domain import user_layers_dir

CARD_FIELDS = ("source_id", "title", "summary", "findings", "method_setting", "keywords", "passage_ids", "origin", "review_status", "drafted",
               # descriptors (docs/design/2026-12-01-corpus-overview-and-quality-grades.md): never part of card_text
               "venue", "countries", "first_author_country", "metadata_origin", "design", "quality", "descriptors_origin")

# ---- paper descriptors (2026-12-01 corpus overview spec) ----
DESIGNS = ("controlled experiment", "observational or field study", "survey or questionnaire", "case study", "qualitative study",
           "system or tool paper", "modelling or simulation", "review", "theory or position paper", "other")
# What each design means, as given to the drafting model (scripts/draft_card_descriptors.py DESIGN_PROMPT; kept in step by
# hand, since editing the prompt text changes its hash and makes every drafted design stale). Shown to reviewers.
DESIGN_DEFINITIONS = {
    "controlled experiment": "Participants or cases assigned to conditions that are compared (lab or online user experiments, A/B tests).",
    "observational or field study": "Data observed or logged without assigning conditions (field deployments, log analyses, monitoring).",
    "survey or questionnaire": "The main data is people's answers to a survey or questionnaire.",
    "case study": "One or a few real cases (a site, a project, an organisation) examined in depth.",
    "qualitative study": "Interviews, focus groups, workshops or observation analysed qualitatively.",
    "system or tool paper": "The main contribution is a system, tool or technique, possibly with a small demonstration or evaluation.",
    "modelling or simulation": "The main contribution is a model, algorithm run, optimisation or simulation on data.",
    "review": "A narrative, systematic or mapping review of other work.",
    "theory or position paper": "A conceptual framework, argument or agenda without new data.",
    "other": "None of the above.",
}
QUALITY_ITEMS = {"aim": "Aim stated", "method_fit": "Method fits the aim", "data": "Data described", "checked": "Results checked",
                 "limitations": "Limitations stated"}
GRADES = ("yes", "partly", "no", "na")
CHECKED_FIELDS = ("design", "quality")  # model-drafted fields shown only after passing the spot-check
DOCUMENT_TYPES = {"article", "conference-paper", "review", "book-chapter", "book", "letter", "report", "preprint", "dissertation",
                  "editorial", "proceedings", "other"}  # what corpus.json `venue` mostly holds: a document type, not a venue
DESCRIPTOR_MAX_CHARS = 24000
_HEADING = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s*)?(abstract|methods?|methodology|materials|results?|evaluation|experiments?|participants|"
                      r"study (?:area|design|site)|data(?: ?sets?| collection)?|validation|user stud(?:y|ies)|procedure|limitations?|"
                      r"discussion|conclusions?|threats to validity)\b", re.I)


def cards_path(layer):
    return Path(user_layers_dir()) / layer / "cards.json"


def load_cards_document(layer):
    """The layer's whole cards.json ({"cards": [...], "descriptors_checked": {...}, ...}); an empty document when missing."""
    path = cards_path(layer)
    if not path.is_file():
        return {"layer": layer, "cards": []}
    data = json.loads(path.read_text())
    return data if isinstance(data, dict) else {"layer": layer, "cards": data}


def load_cards(layer, include_rejected=False):
    """The layer's cards as a list of dicts (empty when the file is missing)."""
    cards = load_cards_document(layer).get("cards", [])
    return [c for c in cards if include_rejected or c.get("review_status") != "rejected"]


def descriptor_passages(passages, max_chars=DESCRIPTOR_MAX_CHARS):
    """What the descriptor drafter reads: the first 3 passages (title block, affiliations, abstract), then passages that start
    with a method / results / evaluation / data / limitations heading, then the rest in an evenly spaced order (every k-th
    passage first, then the ones between), so leftover room is spread over the whole paper instead of stopping at the cap.
    Passages that do not fit are skipped, not a reason to stop. Returns (chosen in paper order, cut): cut is True when some
    passages were left out."""
    n = len(passages)
    order = list(range(min(3, n))) + [i for i in range(3, n) if _HEADING.match(passages[i].passage)]
    taken = set(order)
    rest = [i for i in range(n) if i not in taken]
    stride = max(1, len(rest) // 8)
    order += [rest[k] for offset in range(stride) for k in range(offset, len(rest), stride)]
    chosen, used = set(), 0
    for i in order:
        size = len(" ".join(passages[i].passage.split()))
        if used + size <= max_chars:
            chosen.add(i); used += size
    return [passages[i] for i in sorted(chosen)], len(chosen) < n


def parse_design(data):
    """The design value from a model reply ({"design": ...}); None when it is not one of DESIGNS."""
    value = " ".join(str(data.get("design", "")).lower().split()) if isinstance(data, dict) else ""
    return value if value in DESIGNS else None


def parse_quality(data, shown):
    """{item: {"grade", "passages"}} from a model reply whose passages are numbered 1..len(shown); None unless every item is
    present with a valid grade. Passage numbers outside the shown list are dropped; at most 3 kept."""
    items = data.get("quality") if isinstance(data, dict) else None
    if not isinstance(items, dict):
        return None
    out = {}
    for key in QUALITY_ITEMS:
        item = items.get(key)
        grade = str(item.get("grade", "")).lower().strip() if isinstance(item, dict) else ""
        if grade not in GRADES:
            return None
        nums = [k for k in (item.get("passages") or []) if isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= len(shown)]
        out[key] = {"grade": grade, "passages": [shown[k - 1].id for k in dict.fromkeys(nums)][:3]}
    return out


def check_passed(checks, field, card):
    """True when `field` passed its spot-check for the model and prompt that drafted this card's value. A check recorded for
    another model or prompt is stale and counts as not passed, so a re-draft hides the field until it is checked again."""
    check = (checks or {}).get(field)
    origin = (card.get("descriptors_origin") or {}).get(field) or {}
    return (isinstance(check, dict) and check.get("passed") is True and bool(origin)
            and check.get("model") == origin.get("model") and check.get("prompt_sha256") == origin.get("prompt_sha256"))


def collect_cards(store, project_id, domain_id, layer_names):
    """The cards a domain sees: its own cards.json, then each visible layer's, first source_id wins, rejected cards left out.
    Each card is a copy tagged `_checked` with the spot-check results that gate its drafted fields, and `_document` with the
    document it came from ("domain" or the layer name). The checks are the document's `descriptors_checked`, overridden per
    field by the domain's own decision in the Review tab (label_checks, migration 005), so a domain can show or hide a field
    for itself; a decision for another model or prompt is stale (check_passed compares them)."""
    from .store import LABEL_FIELDS
    decided = {}
    for field in LABEL_FIELDS:
        row = store.label_check(project_id, domain_id, field)
        if row is not None:
            decided[field] = {"passed": bool(row["shown"]), "model": row["model"], "prompt_sha256": row["prompt_sha256"]}
    docs = [("domain", store.document(project_id, domain_id, "cards.json"))]
    docs += [(name, store.layer_document(name, "cards.json")) for name in sorted(layer_names) if store.layer_visible(name, project_id)]
    out, seen = [], set()
    for origin, doc in docs:
        if not isinstance(doc, dict):
            continue
        checks = {**(doc.get("descriptors_checked") if isinstance(doc.get("descriptors_checked"), dict) else {}), **decided}
        for card in doc.get("cards", []):
            sid = card.get("source_id")
            if sid and sid not in seen and card.get("review_status") != "rejected":
                seen.add(sid)
                out.append({**card, "_checked": checks, "_document": origin})
    return out


def paper_venue(card, source):
    """The venue to show: OpenAlex's (on the card), else corpus.json's when it is not a document type."""
    venue = card.get("venue") or (source or {}).get("venue")
    venue = " ".join(str(venue).split()) if venue else ""
    return venue if venue and venue.lower() not in DOCUMENT_TYPES else None


def descriptor_view(card, source, checks, known_passages=None):
    """The descriptor fields of one attached paper for the exploration view: metadata always; design and quality only when
    their check passed (left out otherwise). Quality passage ids not in `known_passages` (when given) are dropped."""
    out = {"venue": paper_venue(card, source), "countries": [c for c in card.get("countries") or [] if isinstance(c, str)],
           "first_author_country": card.get("first_author_country") or None}
    if card.get("design") in DESIGNS and check_passed(checks, "design", card):
        out["design"] = card["design"]
    quality = card.get("quality")
    if isinstance(quality, dict) and check_passed(checks, "quality", card):
        out["quality"] = {k: {"grade": v["grade"], "passages": [p for p in v.get("passages") or [] if known_passages is None or p in known_passages]}
                          for k, v in quality.items() if k in QUALITY_ITEMS and isinstance(v, dict) and v.get("grade") in GRADES}
    return out


def card_text(card):
    parts = [card.get("title") or "", card.get("summary") or ""]
    parts += [f.get("label", "") for f in card.get("findings", []) if isinstance(f, dict)]
    parts += [card.get("method_setting") or "", ", ".join(card.get("keywords") or [])]
    return " ".join(" ".join(p.split()) for p in parts if p).strip()


@dataclass(frozen=True)
class CardDoc:
    """What the embedder and the reranker see for a card: looks like a passage (id, source_hash, passage)."""
    id: str
    source_id: str
    source_hash: str
    passage: str
    review_status: str = "reviewed"


def card_docs(cards):
    out = []
    for c in cards:
        text = card_text(c)
        if text:
            out.append(CardDoc(id=f"card-{c['source_id']}", source_id=c["source_id"], source_hash=hashlib.sha256(text.encode()).hexdigest(), passage=text))
    return out


def passage_context(retriever, mode):
    """{source_id: prefix} for embedding passages with their paper's context (2026-11-20, `answer-eval --embed-context`):
    `title` = the source title; `card` = the title and the card's summary when the layer has a card for that source, the title
    alone otherwise. Covers the knowledge layers the retriever holds; domain passages get no prefix. The prefix is derived from
    local (possibly copyrighted) records and is only sent to the user's own embedding endpoint, never written."""
    if mode not in ("title", "card"):
        raise ValueError("passage context mode must be title or card")
    context = {}
    for name, unit in retriever.layers.items():
        summaries = {c["source_id"]: " ".join((c.get("summary") or "").split()) for c in load_cards(name)} if mode == "card" else {}
        for source in unit.corpus["sources"]:
            title = " ".join((source.get("title") or "").split())
            parts = [p for p in (title, summaries.get(source["id"], "")) if p]
            if parts:
                context[source["id"]] = "\n".join(parts)
    return context


NOTES_FINDINGS_PER_PAPER = 6
NOTES_MAX_PAPERS = 30
NOTES_FINDING_CHARS = 240


def finding_id(source_id, index):
    return f"{source_id}#f{index + 1}"


def findings_digest(cards, source_ids, per_paper=NOTES_FINDINGS_PER_PAPER, max_papers=NOTES_MAX_PAPERS):
    """What the notes planner reads (2026-12-01 explorer spec): for each kept paper, in the given order, its title and finding
    labels with stable ids (`<source_id>#f<n>`). Labels and ids only: no summary, no passage text. Papers without a card or
    without findings are skipped. Returns (digest, {finding_id: {"source_id", "passage_ids"}}) so a plan's ids can be checked
    and turned into passages."""
    by_source = {c["source_id"]: c for c in cards if c.get("source_id")}
    digest, index = [], {}
    for sid in list(dict.fromkeys(source_ids))[:max_papers]:
        card = by_source.get(sid)
        if not card:
            continue
        findings = []
        for i, f in enumerate(card.get("findings") or []):
            label = " ".join(str(f.get("label") or "").split())[:NOTES_FINDING_CHARS] if isinstance(f, dict) else ""
            if not label:
                continue
            fid = finding_id(sid, i)
            findings.append({"id": fid, "finding": label})
            index[fid] = {"source_id": sid, "passage_ids": [p for p in f.get("passage_ids") or [] if isinstance(p, str)]}
            if len(findings) >= per_paper:
                break
        if findings:
            digest.append({"paper": " ".join((card.get("title") or sid).split())[:200], "findings": findings})
    return digest, index
