"""Spot-checking model-drafted paper labels in the Review tab (docs/design/2026-12-01-corpus-overview-and-quality-grades.md,
revision 3).

A reviewer draws a sample of papers whose label the model drafted (study design: 20 papers, one reviewer, since 2026-12-01;
quality: 40 papers, two reviewers). Reviewers label blind: the model's value (and the other reviewer's) stays hidden until
the required reviews are in. With two reviewers, matching reviews agree automatically and differing ones are settled by any
reviewer; with one, the review is the agreed value (an empty "can't tell" needs settling). The report compares person with person, model
with the agreed value, and the model's two runs (raw agreement with a Wilson interval, Gwet's AC1 with a bootstrap
interval). When every sampled paper has an agreed value and the model meets the pass mark, any reviewer can show the field
for the domain; the decision is stored with the drafts' model and prompt hash, so a re-draft hides the field again
(cards.check_passed). Labels and short notes only: no paper text is stored or returned beyond the card summary.
"""
import math
import random
from collections import Counter, defaultdict

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from .cards import DESIGN_DEFINITIONS, DESIGNS, collect_cards, paper_venue
from .domain import use_repository
from .repository import StoreRepository

SAMPLE_SIZE = 40
SAMPLE_SIZES = {"design": 20, "quality": 40}  # design: one reviewer, 20 papers (user, 2026-12-01); quality keeps the two-person check
REVIEWERS_REQUIRED = {"design": 1, "quality": 2}
PER_STRATUM = 2
SEED = 7
PASS_MARKS = {"design": 0.80, "quality": 0.70}
ENABLED_FIELDS = ("design",)  # quality joins in phase 1b
DESIGN_LABELS = {d: d[0].upper() + d[1:] for d in DESIGNS}


# ---- statistics ----

def wilson(k, n, z=1.96):
    """95% Wilson interval for k agreements out of n."""
    if n == 0:
        return [None, None]
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(centre - half, 3), round(centre + half, 3)]


def gwet_ac1(pairs, categories):
    """Gwet's AC1 for two raters over nominal categories; stays stable when one category dominates (plain kappa does not)."""
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    n, q = len(pairs), len(categories)
    if n == 0 or q < 2:
        return None
    pa = sum(a == b for a, b in pairs) / n
    share = Counter(x for pair in pairs for x in pair)
    pe = sum((share[c] / (2 * n)) * (1 - share[c] / (2 * n)) for c in categories) / (q - 1)
    return 1.0 if pe == 1 else (pa - pe) / (1 - pe)


def agreement(pairs, categories, seed=SEED, draws=2000):
    """{"n", "agree", "agree_95", "ac1", "ac1_95"} over the pairs where both sides have a value."""
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    k, n = sum(a == b for a, b in pairs), len(pairs)
    ac1 = gwet_ac1(pairs, categories)
    rng, boots = random.Random(seed), []
    for _ in range(draws if n else 0):
        value = gwet_ac1([pairs[rng.randrange(n)] for _ in range(n)], categories)
        if value is not None:
            boots.append(value)
    boots.sort()
    interval = [round(boots[int(0.025 * len(boots))], 3), round(boots[int(0.975 * len(boots)) - 1], 3)] if boots else [None, None]
    return {"n": n, "agree": round(k / n, 3) if n else None, "agree_95": wilson(k, n), "ac1": None if ac1 is None else round(ac1, 3), "ac1_95": interval}


def stratified_sample(papers, n=SAMPLE_SIZE, per_stratum=PER_STRATUM, seed=SEED):
    """papers: [(document, source_id, value)]. Up to `per_stratum` from every (document, value) stratum, the rest a uniform
    draw (so in proportion to stratum size); returned in shuffled order. Reproducible for a given seed."""
    rng = random.Random(seed)
    strata = defaultdict(list)
    for p in sorted(papers):
        strata[(p[0], p[2])].append(p)
    for key in sorted(strata):
        rng.shuffle(strata[key])
    chosen = [m for key in sorted(strata) for m in strata[key][:per_stratum]]
    rest = [m for key in sorted(strata) for m in strata[key][per_stratum:]]
    rng.shuffle(rest)
    chosen = (chosen + rest[:max(0, n - len(chosen))])[:n]
    rng.shuffle(chosen)
    return chosen


# ---- the check's state ----

def drafts_origin(cards, field):
    """(model, prompt_sha256) most cards' drafts of `field` come from; (None, None) when nothing is drafted."""
    origins = Counter((o.get("model"), o.get("prompt_sha256")) for c in cards
                      if c.get(field) is not None and (o := (c.get("descriptors_origin") or {}).get(field)))
    return origins.most_common(1)[0][0] if origins else (None, None)


def paper_state(rows, source_id, required=2):
    """(the first `required` reviews by different reviewers, settled value or None) for one paper."""
    reviews, seen = [], set()
    for r in rows:
        if r["source_id"] == source_id and r["kind"] == "review" and r["reviewer"] not in seen:
            seen.add(r["reviewer"]); reviews.append(r)
    settled = next((r["value"] for r in rows if r["source_id"] == source_id and r["kind"] == "settle"), None)
    return reviews[:required], settled


def agreed_value(reviews, settled, required=2):
    """With one reviewer: a revision (settled value) if made, else the review. With two: matching reviews, else the settled
    value."""
    if required == 1:
        return settled if settled is not None else (reviews[0]["value"] if reviews else None)
    if required == 2 and len(reviews) == 2 and reviews[0]["value"] is not None and reviews[0]["value"] == reviews[1]["value"]:
        return reviews[0]["value"]
    return settled


def build_report(field, sample, cards_by_id, rows):
    cats, required = list(DESIGNS), REVIEWERS_REQUIRED[field]
    person, model_agreed, model_blind, model_rerun, agreed_count, reviewed, revised = [], [], [], [], 0, 0, 0
    for sid in sample:
        card = cards_by_id.get(sid, {})
        reviews, settled = paper_state(rows, sid, required)
        agreed = agreed_value(reviews, settled, required)
        if len(reviews) == required:
            reviewed += 1
            if required == 2:
                person.append((reviews[0]["value"], reviews[1]["value"]))
            else:
                model_blind.append((card.get(field), reviews[0]["value"]))
                revised += settled is not None and reviews[0]["value"] is not None and settled != reviews[0]["value"]  # filling a "can't tell" is not a revision
        agreed_count += agreed is not None
        model_agreed.append((card.get(field), agreed))
        model_rerun.append((card.get(field), (card.get("descriptors_rerun") or {}).get(field)))
    mc = agreement(model_agreed, cats)
    complete = bool(sample) and agreed_count == len(sample)
    return {"papers": len(sample), "reviewed": reviewed, "agreed": agreed_count, "complete": complete, "pass_mark": PASS_MARKS[field],
            "reviewers_required": required, "passed": complete and mc["agree"] is not None and mc["agree"] >= PASS_MARKS[field],
            "revised": revised,
            "person_vs_person": agreement(person, cats) if required == 2 else None,
            "model_vs_blind": agreement(model_blind, cats) if required == 1 else None, "model_vs_agreed": mc, "model_vs_rerun": agreement(model_rerun, cats)}


# ---- routes ----

class SampleRequest(BaseModel):
    replace: bool = False


class LabelRequest(BaseModel):
    value: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class ShowRequest(BaseModel):
    show: bool


def register_label_routes(app, *, store, member_of, cache):
    reviewer = member_of("reviewer")

    def _field(field):
        if field not in ENABLED_FIELDS:
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        return field

    def _context(scope):
        with use_repository(StoreRepository(store, scope["project_id"])):
            retriever = cache.get(scope["project_id"], scope["domain_id"])
        cards = collect_cards(store, scope["project_id"], scope["domain_id"], retriever.layers)
        return retriever, cards

    def _check(scope, field):
        return store.label_check(scope["project_id"], scope["domain_id"], field)

    def _audit(scope, action, detail):
        store.audit(scope["project_id"], scope["principal"].username, action, {"domain": scope["domain_id"], **detail})

    def _view(scope, field):
        retriever, cards = _context(scope)
        by_id = {c["source_id"]: c for c in cards}
        model, prompt = drafts_origin(cards, field)
        check = _check(scope, field)
        drafted = sum(1 for c in cards if c.get(field) is not None)
        out = {"field": field, "allowed": list(DESIGNS), "labels": DESIGN_LABELS, "drafted": drafted, "sample": None, "papers": [],
               "report": None, "shown": False, "stale": False, "can_show": False, "pass_mark": PASS_MARKS[field],
               "reviewers_required": REVIEWERS_REQUIRED[field], "sample_size": SAMPLE_SIZES[field], "definitions": DESIGN_DEFINITIONS}
        if check is None:
            return out
        rows = store.label_reviews(scope["project_id"], scope["domain_id"], field)
        me = scope["principal"].username
        stale = (check["model"], check["prompt_sha256"]) != (model, prompt)
        report = build_report(field, check["sample"], by_id, rows)
        papers = []
        for sid in check["sample"]:
            card, source = by_id.get(sid, {}), retriever._all_sources.get(sid) or {}
            required = REVIEWERS_REQUIRED[field]
            reviews, settled = paper_state(rows, sid, required)
            mine = next((r for r in rows if r["source_id"] == sid and r["kind"] == "review" and r["reviewer"] == me), None)
            revealed = len(reviews) == required
            entry = {"source_id": sid, "title": source.get("title") or card.get("title"), "year": source.get("year"), "venue": paper_venue(card, source),
                     "doi": source.get("doi"), "summary": card.get("summary"), "my_value": mine["value"] if mine else None,
                     "my_note": mine["note"] if mine else None, "reviewed_by_me": mine is not None, "reviews": len(reviews), "revealed": revealed,
                     "can_review": mine is not None or len(reviews) < required}
            if revealed:  # every required reviewer has submitted: nothing left to bias
                matched = agreed_value(reviews, None, required)
                agreed = agreed_value(reviews, settled, required)
                settle_note = next((r["note"] for r in rows if r["source_id"] == sid and r["kind"] == "settle"), None)
                entry.update({"model": card.get(field), "review_values": [{"reviewer": r["reviewer"], "value": r["value"], "note": r["note"]} for r in reviews],
                              "agreed": agreed, "settled": settled, "settle_note": settle_note,
                              "revised": required == 1 and settled is not None and reviews[0]["value"] is not None and settled != reviews[0]["value"],
                              "model_matches": agreed is not None and card.get(field) == agreed,
                              # one reviewer: the label can be revised after seeing the model's, with a reason; two: only a
                              # disagreement (or an empty value) is settled
                              "can_settle": required == 1 or matched is None,
                              "needs_settle": agreed is None})
            papers.append(entry)
        out.update({"sample": {"size": len(check["sample"]), "seed": check["seed"], "drawn_by": check["updated_by"], "model": check["model"]},
                    "papers": papers, "report": report, "shown": bool(check["shown"]) and not stale, "stale": stale,
                    "can_show": report["passed"] and not stale})
        return out

    @app.get("/domains/{domain_id}/labels/{field}")
    def get_labels(field: str, scope=Depends(reviewer)):
        return _view(scope, _field(field))

    @app.post("/domains/{domain_id}/labels/{field}/sample")
    def draw_sample(field: str, body: SampleRequest, scope=Depends(reviewer)):
        field = _field(field)
        _, cards = _context(scope)
        model, prompt = drafts_origin(cards, field)
        if model is None:
            raise HTTPException(409, {"code": "nothing_drafted", "message": "No paper in this domain has a drafted label to check yet."})
        check = _check(scope, field)
        if check is not None and not body.replace and (check["model"], check["prompt_sha256"]) == (model, prompt):
            raise HTTPException(409, {"code": "sample_exists", "message": "A sample is already drawn; replacing it clears its reviews."})
        candidates = [(c["_document"], c["source_id"], c[field]) for c in cards
                      if c.get(field) in DESIGNS and ((c.get("descriptors_origin") or {}).get(field) or {}).get("prompt_sha256") == prompt
                      and ((c.get("descriptors_origin") or {}).get(field) or {}).get("model") == model]
        sample = [p[1] for p in stratified_sample(candidates, n=SAMPLE_SIZES[field])]
        store.put_label_check(scope["project_id"], scope["domain_id"], field, scope["principal"].username, sample=sample, seed=SEED, model=model,
                              prompt_sha256=prompt, shown=False, report=None, clear_reviews=True)
        _audit(scope, "labels.sample", {"field": field, "papers": len(sample)})
        return _view(scope, field)

    def _sampled(scope, field, source_id):
        check = _check(scope, field)
        if check is None or source_id not in check["sample"]:
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        return check

    @app.put("/domains/{domain_id}/labels/{field}/papers/{source_id}")
    def review_paper(field: str, source_id: str, body: LabelRequest, scope=Depends(reviewer)):
        field = _field(field)
        _sampled(scope, field, source_id)
        if body.value is not None and body.value not in DESIGNS:
            raise HTTPException(422, {"code": "invalid_value", "message": "Choose one of the listed values."})
        me = scope["principal"].username
        rows = store.label_reviews(scope["project_id"], scope["domain_id"], field)
        required = REVIEWERS_REQUIRED[field]
        reviews, _ = paper_state(rows, source_id, required)
        if len(reviews) >= required and me not in {r["reviewer"] for r in reviews}:
            raise HTTPException(409, {"code": "already_reviewed", "message": "This paper has already been reviewed."})
        store.record_label(scope["project_id"], scope["domain_id"], field, source_id, "review", me, body.value, body.note)
        _audit(scope, "labels.review", {"field": field, "paper": source_id})
        return _view(scope, field)

    @app.put("/domains/{domain_id}/labels/{field}/papers/{source_id}/settle")
    def settle_paper(field: str, source_id: str, body: LabelRequest, scope=Depends(reviewer)):
        field = _field(field)
        _sampled(scope, field, source_id)
        if body.value not in DESIGNS:
            raise HTTPException(422, {"code": "invalid_value", "message": "Choose one of the listed values."})
        required = REVIEWERS_REQUIRED[field]
        reviews, _ = paper_state(store.label_reviews(scope["project_id"], scope["domain_id"], field), source_id, required)
        if len(reviews) < required:
            raise HTTPException(409, {"code": "not_reviewed", "message": "The paper needs its review(s) before settling."})
        if required == 2 and agreed_value(reviews, None, required) is not None:
            raise HTTPException(409, {"code": "already_agreed", "message": "The paper already has an agreed label."})
        if required == 1 and not (body.note or "").strip():  # a revision after seeing the model's label needs a reason
            raise HTTPException(422, {"code": "note_required", "message": "Say briefly why the label changes."})
        store.record_label(scope["project_id"], scope["domain_id"], field, source_id, "settle", scope["principal"].username, body.value, body.note)
        _audit(scope, "labels.settle", {"field": field, "paper": source_id})
        return _view(scope, field)

    @app.post("/domains/{domain_id}/labels/{field}/show")
    def show_field(field: str, body: ShowRequest, scope=Depends(reviewer)):
        field = _field(field)
        view = _view(scope, field)
        check = _check(scope, field)
        if check is None:
            raise HTTPException(409, {"code": "no_sample", "message": "Draw a sample and review it first."})
        if body.show and not view["can_show"]:
            raise HTTPException(409, {"code": "not_passed", "message": "The check is not complete and passing for the current drafts."})
        store.put_label_check(scope["project_id"], scope["domain_id"], field, scope["principal"].username, sample=check["sample"], seed=check["seed"],
                              model=check["model"], prompt_sha256=check["prompt_sha256"], shown=body.show, report=view["report"])
        _audit(scope, "labels.show" if body.show else "labels.hide", {"field": field})
        return _view(scope, field)
