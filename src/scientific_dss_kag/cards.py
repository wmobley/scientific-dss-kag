"""Paper cards: one model-written summary record per source of a knowledge layer, made once at ingestion
(scripts/draft_paper_cards.py) and used by the card-first retrieval strategy to pick the papers whose passages are ranked.

Cards are derived from copyrighted paper text, so they live only in the user-local layer directory
($DSS_DATA_DIR/knowledge/<layer>/cards.json), never in the package, and carry `review_status` (candidate until a reviewer
accepts them; rejected cards are not used). The text a card contributes to retrieval is its summary, its finding labels,
its method/setting line and its keywords, in the paper's own vocabulary."""
import hashlib, json
from dataclasses import dataclass
from pathlib import Path
from .domain import user_layers_dir

CARD_FIELDS = ("source_id", "title", "summary", "findings", "method_setting", "keywords", "passage_ids", "origin", "review_status", "drafted")


def cards_path(layer):
    return Path(user_layers_dir()) / layer / "cards.json"


def load_cards(layer, include_rejected=False):
    """The layer's cards as a list of dicts (empty when the file is missing)."""
    path = cards_path(layer)
    if not path.is_file():
        return []
    data = json.loads(path.read_text())
    cards = data.get("cards", []) if isinstance(data, dict) else data
    return [c for c in cards if include_rejected or c.get("review_status") != "rejected"]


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
