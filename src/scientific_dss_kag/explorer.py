"""Research-question explorer routes (docs/design/2026-12-01-research-question-explorer.md).

A member asks a broad research question; the `axis` planner breaks it into parts; the papers whose summary cards best
match each part are attached (no model call); each part is answered separately (one model call each, one request per
part so the browser runs them side by side); a part can be broken down further (its facets become sub-parts) or asked
follow-up questions; an optional overview is written from the part answers; any member can turn the breakdown into an
unreviewed research question for the review set.

Rules:
- Every route uses `member_of("member")` (published domains only for members) and reads and writes explorations by
  project, domain and exploration id together (store.py). Part questions are always read from the store, never taken
  from the request that answers them.
- Generation calls reserve usage first (kind "explore", its own daily limit) and are given back when the call fails.
- Each user may have at most EXPLORE_IN_FLIGHT model requests running at once (per service process).
- Card text and passages are never stored here: attached papers and citations are ids; answer text is the member's
  working record. Logs and audit rows never hold question or answer text.
"""
import logging
import threading
import uuid
from types import SimpleNamespace

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from .domain import use_repository
from .repository import StoreRepository

log = logging.getLogger("scientific_dss_kag.service")

MAX_PARTS = 5
MAX_FACETS = 3
MAX_FOLLOWUPS = 5
MAX_EXPLORATIONS_PER_USER = 50
ATTACH_DEFAULT, ATTACH_MAX = 5, 15
EXPLORE_IN_FLIGHT = 5
PROMOTIONS_PER_DAY = 10
PART_PASSAGES = 10
ANSWER_CHARS = 4000  # the written-answer limit (answers.MAX_SYNTHESIS_CHARS)


class ExplorationRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class PartIn(BaseModel):
    id: str | None = Field(default=None, pattern=r"p-[0-9a-f]{32}")
    label: str = Field(default="", max_length=120)
    question: str = Field(min_length=3, max_length=1000)
    facets: list[str] = Field(default_factory=list, max_length=MAX_FACETS)


class PartsRequest(BaseModel):
    parts: list[PartIn] = Field(min_length=1, max_length=MAX_PARTS)


class AttachRequest(BaseModel):
    count: int = Field(default=ATTACH_DEFAULT, ge=1, le=ATTACH_MAX)


class PartPatch(BaseModel):
    remove_paper: str = Field(min_length=1, max_length=200)


class FollowupRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


def _part_id():
    return "p-" + uuid.uuid4().hex


def _clean(text, limit):
    return " ".join(str(text or "").split())[:limit]


class _InFlight:
    """Per-user count of running model requests (one service process)."""

    def __init__(self, limit):
        self.limit, self.counts, self.lock = limit, {}, threading.Lock()

    def acquire(self, username):
        with self.lock:
            if self.counts.get(username, 0) >= self.limit:
                return False
            self.counts[username] = self.counts.get(username, 0) + 1
            return True

    def release(self, username):
        with self.lock:
            self.counts[username] = max(0, self.counts.get(username, 1) - 1)


def register_explorer_routes(app, *, store, member_of, get_models, cache, limits, search):
    """Add the explorer routes. `search(retriever, models, body)` is service_api._search (plain search with the
    vectors-not-ready guard)."""
    from .cards import card_docs, descriptor_view
    from .decomposition import Decomposer, DecompositionError
    from .service_api import VectorsNotReady
    from .strategies import rank_papers_by_cards

    in_flight = _InFlight(EXPLORE_IN_FLIGHT)
    member = member_of("member")

    # ---- helpers ----
    def _retriever(scope):
        with use_repository(StoreRepository(store, scope["project_id"])):
            return cache.get(scope["project_id"], scope["domain_id"])

    def _cards(scope, retriever):
        """The paper summary cards for the domain and the layers it searches (domain cards.json, then each visible layer's).
        Each card is a copy tagged `_checked` with the spot-check results of the document it came from, so a paper's
        descriptors and the checks that gate them always come from the same document."""
        out, seen = [], set()
        docs = [store.document(scope["project_id"], scope["domain_id"], "cards.json")]
        docs += [store.layer_document(name, "cards.json") for name in sorted(retriever.layers) if store.layer_visible(name, scope["project_id"])]
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            checks = doc.get("descriptors_checked") if isinstance(doc.get("descriptors_checked"), dict) else {}
            for card in doc.get("cards", []):
                sid = card.get("source_id")
                if sid and sid not in seen and card.get("review_status") != "rejected":
                    seen.add(sid)
                    out.append({**card, "_checked": checks})
        return out

    def _exploration(scope, exploration_id):
        record = store.exploration(scope["project_id"], scope["domain_id"], exploration_id)
        if record is None:
            raise HTTPException(404, {"code": "not_found", "message": "Not found."})
        return record

    def _part(scope, exploration_id, part_id):
        for p in store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id):
            if p["id"] == part_id:
                return p
        raise HTTPException(404, {"code": "not_found", "message": "Not found."})

    def _reserve(scope, calls):
        hit = store.reserve_usage(scope["principal"].username, scope["project_id"], "explore", calls, user_daily=limits.user_daily,
                                  project_daily=limits.project_daily, kind_daily=limits.explore_user_daily)
        if hit is not None:
            raise HTTPException(429, {"code": "daily_limit", "message": "The daily exploring limit is reached; try again tomorrow."})

    def _refund(scope, calls):
        store.add_usage(scope["principal"].username, scope["project_id"], "explore", -calls)

    def _start(scope):
        if not in_flight.acquire(scope["principal"].username):
            raise HTTPException(429, {"code": "busy", "message": "Several requests are already running; wait for one to finish."})

    def _audit(scope, action, detail):
        store.audit(scope["project_id"], scope["principal"].username, action, {"domain": scope["domain_id"], **detail})

    def _decomposer(scope, models, retriever):
        def part_search(query):
            with use_repository(StoreRepository(store, scope["project_id"])):  # the search reads the domain's documents (cards)
                return search(retriever, models, SimpleNamespace(query=query, mode="plain", k=PART_PASSAGES))
        return Decomposer(part_search, models.answer_chat, models.answer_model, models.transport_error, label="tejas", plan_variant="axis")

    def _result(retriever, evidence_id):
        """A search-result-shaped record for an evidence id (for the overview's citations); None when it is gone."""
        e = retriever._by_id.get(evidence_id)
        if e is None:
            return None
        return {"evidence": {"id": e.id, "source_id": e.source_id, "passage": e.passage}, "source": retriever._all_sources.get(e.source_id) or {},
                "layer": None, "score": None}

    def _view(scope, record, retriever=None):
        """The exploration with its parts; attached papers carry their card (title, year, summary, findings) read live."""
        parts = store.exploration_parts(scope["project_id"], scope["domain_id"], record["id"])
        cards, sources, citations = {}, {}, {}
        cited_ids = {e for p in parts for e in p["cited"]} | set(record.get("overview_cited") or [])
        if any(p["attached"] for p in parts) or cited_ids:
            retriever = retriever or _retriever(scope)
            if any(p["attached"] for p in parts):
                cards = {c["source_id"]: c for c in _cards(scope, retriever)}
            sources = retriever._all_sources
            for eid in sorted(cited_ids):  # paper metadata only, for the References list; passages are fetched separately
                e = retriever._by_id.get(eid)
                source = sources.get(e.source_id, {}) if e else {}
                citations[eid] = {"id": eid, "source_id": e.source_id if e else None, "title": source.get("title"), "year": source.get("year")}
        out_parts = []
        for p in parts:
            attached = []
            for a in p["attached"]:
                card, source = cards.get(a["source_id"], {}), sources.get(a["source_id"], {})
                attached.append({"source_id": a["source_id"], "cited": a.get("cited"), "title": source.get("title") or card.get("title"),
                                 "year": source.get("year"), "summary": card.get("summary"),
                                 "findings": [f.get("label") for f in card.get("findings", []) if isinstance(f, dict)][:6],
                                 **descriptor_view(card, source, card.get("_checked"), retriever._by_id)})
            out_parts.append({**{k: p[k] for k in ("id", "parent_id", "kind", "position", "label", "question", "facets", "status", "answer", "cited", "failure")},
                              "attached": attached})
        return {**{k: record[k] for k in ("id", "question", "axis", "status", "overview", "overview_cited", "promoted_question_id", "created_by", "created_at")},
                "can_delete": record["created_by"] == scope["principal"].username or scope["role"] == "admin", "parts": out_parts, "citations": citations}

    def _attach(scope, retriever, models, part, count):
        cards = _cards(scope, retriever)
        if not cards:
            return []
        # No embedding step: the re-scorer reads every card directly (the first MAX_CARDS_RERANKED of them, which covers
        # both deployed layers: 117 and 48 cards), about 15 s on the search pod. Embedding the cards there runs on a CPU
        # (270 s for 16 cards on 2026-12-01), timed out on every request and was never cached, which made attaching take
        # four minutes. With cards fully re-scored, an embedding pass would only choose which cards are re-scored.
        picked = rank_papers_by_cards(part["question"], card_docs(cards), None, models.rerank, count)
        if picked["failure"]:
            raise RuntimeError(picked["error"] or "rerank failed")  # reported as search_unavailable, not as a silent arbitrary order
        return [{"source_id": sid, "cited": None} for sid in picked["kept"]]

    # ---- routes ----
    @app.get("/domains/{domain_id}/explorations")
    def list_explorations(scope=Depends(member)):
        rows = store.domain_explorations(scope["project_id"], scope["domain_id"])
        return {"explorations": [{k: r[k] for k in ("id", "question", "axis", "status", "created_by", "created_at", "promoted_question_id")} for r in rows]}

    @app.post("/domains/{domain_id}/explorations", status_code=201)
    def create_exploration(body: ExplorationRequest, scope=Depends(member)):
        user = scope["principal"].username
        if store.count_explorations(scope["project_id"], scope["domain_id"], user) >= MAX_EXPLORATIONS_PER_USER:
            raise HTTPException(429, {"code": "quota", "message": "You have reached the number of saved explorations; delete some first."})
        record = store.create_exploration(scope["project_id"], scope["domain_id"], user, body.question)
        _audit(scope, "explore.create", {"exploration": record["id"]})
        return _view(scope, record)

    @app.get("/domains/{domain_id}/explorations/{exploration_id}")
    def get_exploration(exploration_id: str, scope=Depends(member)):
        return _view(scope, _exploration(scope, exploration_id))

    @app.delete("/domains/{domain_id}/explorations/{exploration_id}")
    def delete_exploration(exploration_id: str, scope=Depends(member)):
        record = _exploration(scope, exploration_id)
        if record["created_by"] != scope["principal"].username and scope["role"] != "admin":
            raise HTTPException(403, {"code": "not_allowed", "message": "Only its creator or a project admin can delete an exploration."})
        store.delete_exploration(scope["project_id"], scope["domain_id"], exploration_id)
        _audit(scope, "explore.delete", {"exploration": exploration_id})
        return {"deleted": exploration_id}

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/plan")
    def plan(exploration_id: str, scope=Depends(member)):
        record = _exploration(scope, exploration_id)
        _start(scope)
        try:
            _reserve(scope, 1)
            models = get_models()
            try:
                axis, parts = _decomposer(scope, models, None).plan(record["question"])
            except DecompositionError as exc:  # before transport_error, which may be a broad class
                _refund(scope, 1)
                raise HTTPException(502, {"code": "plan_failed", "message": "The question could not be broken down; try again or rephrase it.",
                                          "failure": exc.code}) from None
            except models.transport_error:
                _refund(scope, 1)
                raise HTTPException(503, {"code": "models_unavailable", "message": "The answer model is not reachable; try again shortly."}) from None
        finally:
            in_flight.release(scope["principal"].username)
        old = store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id)
        store.delete_parts(scope["project_id"], scope["domain_id"], exploration_id, [p["id"] for p in old])
        for i, part in enumerate(parts[:MAX_PARTS]):
            store.put_part(scope["project_id"], scope["domain_id"], exploration_id,
                           {"id": _part_id(), "kind": "part", "position": i, "label": part["label"], "question": part["question"], "facets": part["facets"][:MAX_FACETS]})
        store.update_exploration(scope["project_id"], scope["domain_id"], exploration_id, axis=axis, status="planned", overview=None, overview_cited=None)
        _audit(scope, "explore.plan", {"exploration": exploration_id, "parts": len(parts)})
        return _view(scope, _exploration(scope, exploration_id))

    @app.put("/domains/{domain_id}/explorations/{exploration_id}/parts")
    def save_parts(exploration_id: str, body: PartsRequest, scope=Depends(member)):
        """Replace the top-level breakdown. A kept part whose question changed loses its answer, attachments and sub-parts."""
        _exploration(scope, exploration_id)
        existing = store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id)
        top = {p["id"]: p for p in existing if p["kind"] == "part"}
        keep = set()
        for i, incoming in enumerate(body.parts):
            question, label = _clean(incoming.question, 1000), _clean(incoming.label, 120)
            facets = [_clean(f, 300) for f in incoming.facets if len(_clean(f, 300)) >= 3][:MAX_FACETS]
            old = top.get(incoming.id) if incoming.id else None
            if old is not None:
                keep.add(old["id"])
                changed = old["question"] != question or old["facets"] != facets
                row = {**old, "position": i, "label": label or question[:40], "question": question, "facets": facets}
                if changed:
                    row.update(status="stale" if old["status"] in ("answered", "failed") else "pending", attached=[], answer=None, cited=[], failure=None)
                    children = [p["id"] for p in existing if p["parent_id"] == old["id"]]
                    store.delete_parts(scope["project_id"], scope["domain_id"], exploration_id, children)
                store.put_part(scope["project_id"], scope["domain_id"], exploration_id, row)
            else:
                store.put_part(scope["project_id"], scope["domain_id"], exploration_id,
                               {"id": _part_id(), "kind": "part", "position": i, "label": label or question[:40], "question": question, "facets": facets})
        gone = [p["id"] for p in existing if (p["kind"] == "part" and p["id"] not in keep) or (p["parent_id"] and p["parent_id"] not in keep and p["parent_id"] in top)]
        store.delete_parts(scope["project_id"], scope["domain_id"], exploration_id, gone)
        _audit(scope, "explore.parts", {"exploration": exploration_id, "parts": len(body.parts)})
        return _view(scope, _exploration(scope, exploration_id))

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/parts/{part_id}/notes")
    def attach_notes(exploration_id: str, part_id: str, body: AttachRequest, scope=Depends(member)):
        _exploration(scope, exploration_id)
        part = _part(scope, exploration_id, part_id)
        retriever, models = _retriever(scope), get_models()
        try:
            attached = _attach(scope, retriever, models, part, body.count)
        except Exception as exc:  # the search models failed: no generation call was made
            log.warning("attaching notes failed: %s", type(exc).__name__)
            raise HTTPException(503, {"code": "search_unavailable", "message": "The search models are not reachable; try again shortly."}) from None
        store.update_part(scope["project_id"], scope["domain_id"], exploration_id, part_id, attached=attached)
        return _view(scope, _exploration(scope, exploration_id), retriever)

    @app.patch("/domains/{domain_id}/explorations/{exploration_id}/parts/{part_id}")
    def patch_part(exploration_id: str, part_id: str, body: PartPatch, scope=Depends(member)):
        _exploration(scope, exploration_id)
        part = _part(scope, exploration_id, part_id)
        store.update_part(scope["project_id"], scope["domain_id"], exploration_id, part_id,
                          attached=[a for a in part["attached"] if a["source_id"] != body.remove_paper])
        return _view(scope, _exploration(scope, exploration_id))

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/parts/{part_id}/answer")
    def answer_part(exploration_id: str, part_id: str, scope=Depends(member)):
        _exploration(scope, exploration_id)
        part = _part(scope, exploration_id, part_id)
        _start(scope)
        try:
            if not store.update_part(scope["project_id"], scope["domain_id"], exploration_id, part_id, unless_status="running", status="running"):
                raise HTTPException(409, {"code": "running", "message": "This part is already being answered."})
            try:
                _reserve(scope, 1)
            except HTTPException:
                store.update_part(scope["project_id"], scope["domain_id"], exploration_id, part_id, status=part["status"])
                raise
            done = _run_part(scope, exploration_id, part)
        finally:
            in_flight.release(scope["principal"].username)
        store.update_exploration(scope["project_id"], scope["domain_id"], exploration_id, status="answering")
        _audit(scope, "explore.answer", {"exploration": exploration_id, "part": part_id, "status": done["status"]})
        return _view(scope, _exploration(scope, exploration_id))

    def _run_part(scope, exploration_id, part):
        """Answer one stored part (one reserved call) and write the result to its row; refunds the call when no model call
        was made or the call failed at the endpoint."""
        models = get_models()
        retriever = _retriever(scope)
        pid = part["id"]
        try:
            _, done = _decomposer(scope, models, retriever).answer_part({"label": part["label"], "question": part["question"], "facets": part["facets"]})
        except VectorsNotReady:
            _refund(scope, 1)
            store.update_part(scope["project_id"], scope["domain_id"], exploration_id, pid, status="failed", failure="index_not_ready")
            raise HTTPException(503, {"code": "index_not_ready", "message": "This domain's search index is not ready yet."}) from None
        except Exception as exc:  # the search models failed before the answer call
            _refund(scope, 1)
            log.warning("part search failed: %s", type(exc).__name__)
            store.update_part(scope["project_id"], scope["domain_id"], exploration_id, pid, status="failed", failure="search_unavailable")
            raise HTTPException(503, {"code": "search_unavailable", "message": "The search models are not reachable; try again shortly."}) from None
        if done.get("failure") == "endpoint_error":
            _refund(scope, 1)
        cited = list(dict.fromkeys(done["cited"]))
        cited_sources = {retriever._by_id[e].source_id for e in cited if e in retriever._by_id}
        attached = [{"source_id": a["source_id"], "cited": a["source_id"] in cited_sources} for a in part.get("attached") or []]
        status = "answered" if done["status"] == "answered" and done["text"] else "failed"
        store.update_part(scope["project_id"], scope["domain_id"], exploration_id, pid, status=status, answer=(done["text"] or None) and done["text"][:ANSWER_CHARS],
                          cited=cited, failure=None if status == "answered" else (done.get("failure") or done["status"]), attached=attached)
        return {**done, "status": status}

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/parts/{part_id}/expand")
    def expand_part(exploration_id: str, part_id: str, scope=Depends(member)):
        """The part's facets become sub-parts (one level); each is then answered by its own answer request."""
        _exploration(scope, exploration_id)
        part = _part(scope, exploration_id, part_id)
        if part["kind"] != "part":
            raise HTTPException(422, {"code": "too_deep", "message": "Only a top-level part can be broken down further."})
        existing = store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id)
        if any(p["parent_id"] == part_id and p["kind"] == "subpart" for p in existing):
            return _view(scope, _exploration(scope, exploration_id))  # already broken down
        if not part["facets"]:
            raise HTTPException(422, {"code": "no_facets", "message": "This part has no narrower questions to break into."})
        for i, facet in enumerate(part["facets"][:MAX_FACETS]):
            store.put_part(scope["project_id"], scope["domain_id"], exploration_id,
                           {"id": _part_id(), "parent_id": part_id, "kind": "subpart", "position": part["position"] * 100 + i + 1,
                            "label": facet[:40], "question": facet, "facets": []})
        _audit(scope, "explore.expand", {"exploration": exploration_id, "part": part_id})
        return _view(scope, _exploration(scope, exploration_id))

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/parts/{part_id}/followups")
    def followup(exploration_id: str, part_id: str, body: FollowupRequest, scope=Depends(member)):
        _exploration(scope, exploration_id)
        parent = _part(scope, exploration_id, part_id)
        if parent["kind"] == "followup":
            raise HTTPException(422, {"code": "too_deep", "message": "Ask follow-ups on a part, not on a follow-up."})
        existing = store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id)
        if sum(1 for p in existing if p["parent_id"] == part_id and p["kind"] == "followup") >= MAX_FOLLOWUPS:
            raise HTTPException(429, {"code": "quota", "message": f"A part takes at most {MAX_FOLLOWUPS} follow-up questions."})
        question = _clean(body.question, 1000)
        row = {"id": _part_id(), "parent_id": part_id, "kind": "followup", "position": parent["position"] * 100 + 50 + len(existing),
               "label": question[:40], "question": question, "facets": [], "status": "running"}
        _start(scope)
        try:
            _reserve(scope, 1)
            store.put_part(scope["project_id"], scope["domain_id"], exploration_id, row)
            done = _run_part(scope, exploration_id, row)
        finally:
            in_flight.release(scope["principal"].username)
        _audit(scope, "explore.followup", {"exploration": exploration_id, "part": part_id, "status": done["status"]})
        return _view(scope, _exploration(scope, exploration_id))

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/overview")
    def overview(exploration_id: str, scope=Depends(member)):
        record = _exploration(scope, exploration_id)
        parts = [p for p in store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id) if p["kind"] == "part"]
        answered = [{"label": p["label"], "question": p["question"], "text": p["answer"], "cited": p["cited"], "status": p["status"]}
                    for p in parts if p["status"] == "answered" and p["answer"]]
        if not answered:
            raise HTTPException(422, {"code": "nothing_answered", "message": "Answer at least one part first."})
        retriever = _retriever(scope)
        results = {e: r for p in answered for e in p["cited"] if (r := _result(retriever, e)) is not None}
        _start(scope)
        try:
            _reserve(scope, 1)
            composed = _decomposer(scope, get_models(), retriever).compose(record["question"], answered, results)
        finally:
            in_flight.release(scope["principal"].username)
        if composed["status"] != "answered" or not composed.get("text"):
            if composed.get("failure") == "compose_endpoint_error":
                _refund(scope, 1)
            raise HTTPException(502, {"code": "overview_failed", "message": "The overview could not be written; the part answers are unchanged.",
                                      "failure": composed.get("failure")})
        store.update_exploration(scope["project_id"], scope["domain_id"], exploration_id, overview=composed["text"][:ANSWER_CHARS * 2],
                                 overview_cited=[c["evidence"]["id"] for c in composed["citations"]])
        _audit(scope, "explore.overview", {"exploration": exploration_id})
        return _view(scope, _exploration(scope, exploration_id), retriever)

    @app.post("/domains/{domain_id}/explorations/{exploration_id}/promote")
    def promote(exploration_id: str, scope=Depends(member)):
        """Copy the breakdown (question text only, never answers or notes) into the review set as an unreviewed research
        question with one sub-question per part. Repeat calls return the same question."""
        record = _exploration(scope, exploration_id)
        if record["promoted_question_id"]:
            return {"question_id": record["promoted_question_id"], "created": False}
        parts = [p for p in store.exploration_parts(scope["project_id"], scope["domain_id"], exploration_id) if p["kind"] == "part"][:MAX_PARTS]
        if not parts:
            raise HTTPException(422, {"code": "no_parts", "message": "Break the question down first."})
        wanted = _clean(record["question"], 1000).lower()
        for q in store.domain_questions(scope["project_id"], scope["domain_id"], "research"):
            if _clean((q["case"] or {}).get("query"), 1000).lower() == wanted:
                raise HTTPException(409, {"code": "exists", "message": "The review set already has this research question.", "question_id": q["id"]})
        user = scope["principal"].username
        hit = store.reserve_usage(user, scope["project_id"], "promote", 1, user_daily=limits.user_daily, project_daily=limits.project_daily,
                                  kind_daily=PROMOTIONS_PER_DAY)
        if hit is not None:
            raise HTTPException(429, {"code": "daily_limit", "message": "The daily limit for new research questions is reached."})
        root_id = "ex-" + exploration_id[3:15]
        children = [f"{root_id}.{i + 1}" for i in range(len(parts))]
        base = {"rubric": "", "expected_sources": [], "context": ["Evidence"], "capability": "synthesis", "layers": ["domain"], "exclude_sources": [],
                "review": None, "linked_questions": {}, "proposed_by": user, "source_exploration": exploration_id}
        store.put_question(scope["project_id"], scope["domain_id"], root_id, "research", "human",
                           {**base, "id": root_id, "query": record["question"], "section": record["axis"] or "", "parent": None, "kind": None, "children": children})
        for child_id, p in zip(children, parts):
            store.put_question(scope["project_id"], scope["domain_id"], child_id, "research", "human",
                               {**base, "id": child_id, "query": p["question"], "section": record["axis"] or "", "parent": root_id, "kind": p["label"],
                                "facets": p["facets"], "children": []})
        store.update_exploration(scope["project_id"], scope["domain_id"], exploration_id, promoted_question_id=root_id)
        _audit(scope, "explore.promote", {"exploration": exploration_id, "question": root_id, "parts": len(parts)})
        return {"question_id": root_id, "created": True}

    return app
