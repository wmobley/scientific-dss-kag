"""Service store: projects, members, database-backed domains and layers, questions and reviews, benchmark runs, jobs,
audit, encrypted tokens and usage counters (docs/design/2026-11-22-domain-evidence-service.md).

Two implementations share one interface: MemoryStore (tests, local single-process use) and PostgresStore (the service).
Rules every method follows:
- A project-scoped read or write takes `project_id` and filters on it. Callers get the project only from
  `domain_project(domain_id)` (a server-side lookup), never from request input.
- Domain documents are the files a file-backed domain has (domain.json, corpus.json, ...), so the Retriever loads a database
  domain exactly as it loads a directory (see repository.py).
- Nothing here logs content.
"""
import copy
import datetime
import json
import os
import re
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from importlib.resources import files

ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.@-]{1,128}")
ROLES = ("admin", "reviewer", "member")
DOMAIN_FILES = ("domain.json", "corpus.json", "catalog.json", "pathway.json", "crosswalk.json", "entities.json", "links.json", "cards.json")
LAYER_FILES = ("layer.json", "corpus.json", "entities.json", "links.json", "cards.json")  # cards.json: migration 004
DOMAIN_STATUSES = ("draft", "processing", "review", "published", "archived")
JOB_STATES = ("queued", "running", "waiting", "done", "failed", "cancelled")
QUESTION_SETS = ("sentences", "paragraphs", "human", "research")  # research: one per gold-review section (migration 003)
DECISIONS = ("accept", "edit", "reject")
EXPLORATION_STATUSES = ("new", "planned", "answering", "done")
PART_KINDS = ("part", "subpart", "followup")
PART_STATUSES = ("pending", "running", "answered", "failed", "stale")
EXPLORATION_FIELDS = ("axis", "status", "overview", "overview_cited", "promoted_question_id")
PART_FIELDS = ("label", "question", "facets", "attached", "status", "answer", "cited", "failure", "position")
EXPLORATION_ID = re.compile(r"ex-[0-9a-f]{32}")
PART_ID = re.compile(r"p-[0-9a-f]{32}")
LABEL_FIELDS = ("design", "quality")  # migration 005: model-drafted paper labels spot-checked in the Review tab
LABEL_KINDS = ("review", "settle")
SOURCE_ID = re.compile(r"[A-Za-z0-9_.:-]{1,200}")


class StoreError(ValueError):
    """A request the store refuses (unknown id, wrong project, invalid value). Message never contains content."""


class NotFound(StoreError):
    pass


def check_id(value, what="id"):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise StoreError(f"invalid {what}")
    return value


def check_username(value):
    if not isinstance(value, str) or not USERNAME_PATTERN.fullmatch(value):
        raise StoreError("invalid username")
    return value


def new_id(prefix):
    return f"{prefix}-{secrets.token_hex(6)}"


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _today():
    return _now().date()


_ADD_USAGE_SQL = ("INSERT INTO usage (day, username, project_id, kind, calls) VALUES (current_date, %s, %s, %s, %s) "
                  "ON CONFLICT (day, username, project_id, kind) DO UPDATE SET calls = usage.calls + EXCLUDED.calls RETURNING calls")
_USAGE_SQL = ("SELECT COALESCE(sum(calls), 0) AS n FROM usage WHERE day = COALESCE(%s::date, current_date) AND (%s::text IS NULL OR username = %s) "
              "AND (%s::text IS NULL OR project_id = %s) AND (%s::text IS NULL OR kind = %s)")


# Usage kinds that are not chat-model calls: searches embed the question and rerank, and never write an answer. They have
# their own daily count (kind_daily) and never use up the model-call allowance of the user or the project.
NOT_MODEL_CALLS = ("search",)


def _limit_hit(usage, username, project_id, kind, calls, user_daily, project_daily, kind_daily):
    """Which daily limit *calls* more would pass, given a usage(username=, project_id=, kind=) reader; None if none."""
    if kind in NOT_MODEL_CALLS:
        if kind_daily is not None and usage(username=username, kind=kind) + calls > kind_daily:
            return "kind"
        return None

    def model_calls(**who):
        return usage(**who) - sum(usage(**who, kind=k) for k in NOT_MODEL_CALLS)

    if model_calls(username=username) + calls > user_daily:
        return "user"
    if model_calls(project_id=project_id) + calls > project_daily:
        return "project"
    if kind_daily is not None and usage(username=username, kind=kind) + calls > kind_daily:
        return "kind"
    return None


class BaseStore:
    """Validation shared by both implementations; subclasses implement the _-prefixed primitives."""

    # ---- projects and members ----
    def create_project(self, project_id, title, created_by):
        check_id(project_id, "project id"); check_username(created_by)
        self._create_project(project_id, str(title)[:200], created_by)
        self._set_member(project_id, created_by, "admin", created_by)
        self.audit(project_id, created_by, "project.create", {})
        return self.project(project_id)

    def set_member(self, project_id, username, role, added_by):
        check_id(project_id, "project id"); check_username(username); check_username(added_by)
        if role not in ROLES:
            raise StoreError("invalid role")
        self._require_project(project_id)
        self._set_member(project_id, username, role, added_by)
        self.audit(project_id, added_by, "member.set", {"username": username, "role": role})

    def remove_member(self, project_id, username, removed_by):
        check_id(project_id, "project id"); check_username(username)
        if self.role(project_id, username) == "admin" and sum(1 for m in self.members(project_id) if m["role"] == "admin") == 1:
            raise StoreError("a project keeps at least one admin")
        self._remove_member(project_id, username)
        self.audit(project_id, removed_by, "member.remove", {"username": username})

    # ---- domains ----
    def create_domain(self, project_id, domain_id, title, created_by):
        check_id(project_id, "project id"); check_id(domain_id, "domain id"); check_username(created_by)
        self._require_project(project_id)
        self._create_domain(project_id, domain_id, str(title)[:200], created_by)
        self.audit(project_id, created_by, "domain.create", {"domain": domain_id})
        return self.domain(project_id, domain_id)

    def put_document(self, project_id, domain_id, filename, content):
        if filename not in DOMAIN_FILES:
            raise StoreError("invalid domain document")
        self._require_domain(project_id, domain_id)
        self._put_document(project_id, domain_id, filename, json.loads(json.dumps(content)))

    def set_domain_status(self, project_id, domain_id, status, username):
        if status not in DOMAIN_STATUSES:
            raise StoreError("invalid status")
        self._require_domain(project_id, domain_id)
        self._set_domain_status(project_id, domain_id, status)
        self.audit(project_id, username, "domain.status", {"domain": domain_id, "status": status})

    # ---- layers ----
    def create_layer(self, name, project_id=None):
        check_id(name, "layer name")
        if project_id is not None:
            self._require_project(check_id(project_id, "project id"))
        self._create_layer(name, project_id)

    def put_layer_document(self, name, filename, content):
        if filename not in LAYER_FILES:
            raise StoreError("invalid layer document")
        if self.layer(name) is None:
            raise NotFound("unknown layer")
        self._put_layer_document(name, filename, json.loads(json.dumps(content)))

    def layer_visible(self, name, project_id):
        """A shared layer is visible to every project; a project layer only to its own."""
        layer = self.layer(name)
        return layer is not None and (layer["shared"] or layer["project_id"] == project_id)

    # ---- questions and reviews ----
    def put_question(self, project_id, domain_id, question_id, question_set, origin, case, check=None, marks=None):
        if question_set not in QUESTION_SETS or origin not in ("drafted", "human"):
            raise StoreError("invalid question set or origin")
        if not isinstance(question_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", question_id):
            raise StoreError("invalid question id")
        self._require_domain(project_id, domain_id)
        self._put_question(project_id, domain_id, question_id, question_set, origin, json.loads(json.dumps(case)), check, marks)

    def record_review(self, project_id, domain_id, question_id, reviewer, decision, edited_case=None, note=None):
        check_username(reviewer)
        if decision not in DECISIONS:
            raise StoreError("invalid decision")
        if decision == "edit" and not isinstance(edited_case, dict):
            raise StoreError("an edit needs the edited question")
        if self.question(project_id, domain_id, question_id) is None:
            raise NotFound("unknown question")
        self._record_review(project_id, domain_id, question_id, reviewer, decision, edited_case, (note or "")[:1000])
        self.audit(project_id, reviewer, "question.review", {"domain": domain_id, "question": question_id, "decision": decision})

    # ---- label spot-checks (migration 005; docs/design/2026-12-01-corpus-overview-and-quality-grades.md, revision 3) ----
    # One check per domain and field (the sample, the drafts' model and prompt hash, shown or not, a report snapshot) and its
    # reviews. Labels only, never paper text.
    def label_check(self, project_id, domain_id, field):
        self._require_domain(project_id, domain_id)
        if field not in LABEL_FIELDS:
            raise StoreError("invalid label field")
        return self._label_check(project_id, domain_id, field)

    def put_label_check(self, project_id, domain_id, field, updated_by, *, sample, seed, model, prompt_sha256, shown=False, report=None, clear_reviews=False):
        """Create or replace the domain's check for `field`. clear_reviews drops its reviews (a newly drawn sample)."""
        self._require_domain(project_id, domain_id); check_username(updated_by)
        if field not in LABEL_FIELDS:
            raise StoreError("invalid label field")
        if not isinstance(sample, list) or not all(isinstance(x, str) and SOURCE_ID.fullmatch(x) for x in sample) or len(sample) > 200:
            raise StoreError("invalid label sample")
        record = {"project_id": project_id, "domain_id": domain_id, "field": field, "sample": list(sample), "seed": int(seed), "model": model,
                  "prompt_sha256": prompt_sha256, "shown": bool(shown), "report": json.loads(json.dumps(report)) if report is not None else None,
                  "updated_by": updated_by}
        self._put_label_check(record, clear_reviews)

    def record_label(self, project_id, domain_id, field, source_id, kind, reviewer, value, note=None):
        """A reviewer's label for one sampled paper (kind review), or the settled value (kind settle; replaces any earlier one)."""
        check_username(reviewer)
        if kind not in LABEL_KINDS or not isinstance(source_id, str) or not SOURCE_ID.fullmatch(source_id):
            raise StoreError("invalid label review")
        if value is not None and (not isinstance(value, str) or len(value) > 200):
            raise StoreError("invalid label value")
        if self.label_check(project_id, domain_id, field) is None:
            raise NotFound("no label check")
        self._record_label(project_id, domain_id, field, source_id, kind, reviewer, value, (note or "")[:1000] or None)

    def label_reviews(self, project_id, domain_id, field):
        self._require_domain(project_id, domain_id)
        return self._label_reviews(project_id, domain_id, field)

    # ---- explorations (migration 004; docs/design/2026-12-01-research-question-explorer.md) ----
    # Every read and write takes project, domain and exploration id together; ids are random (uuid4), and a mismatch is
    # NotFound, so an id from another project or domain finds nothing.
    def create_exploration(self, project_id, domain_id, created_by, question):
        self._require_domain(project_id, domain_id); check_username(created_by)
        question = " ".join(str(question or "").split())
        if not 3 <= len(question) <= 1000:
            raise StoreError("invalid question")
        record = {"id": "ex-" + uuid.uuid4().hex, "project_id": project_id, "domain_id": domain_id, "created_by": created_by, "question": question,
                  "axis": None, "status": "new", "overview": None, "overview_cited": None, "promoted_question_id": None}
        self._create_exploration(record)
        return self.exploration(project_id, domain_id, record["id"])

    def _require_exploration(self, project_id, domain_id, exploration_id):
        if not isinstance(exploration_id, str) or not EXPLORATION_ID.fullmatch(exploration_id) or self.exploration(project_id, domain_id, exploration_id) is None:
            raise NotFound("unknown exploration")

    def update_exploration(self, project_id, domain_id, exploration_id, **fields_):
        self._require_exploration(project_id, domain_id, exploration_id)
        changes = {k: v for k, v in fields_.items() if k in EXPLORATION_FIELDS}
        if "status" in changes and changes["status"] not in EXPLORATION_STATUSES:
            raise StoreError("invalid exploration status")
        self._update_exploration(project_id, domain_id, exploration_id, json.loads(json.dumps(changes)))

    def put_part(self, project_id, domain_id, exploration_id, part):
        """Insert or replace one part row."""
        self._require_exploration(project_id, domain_id, exploration_id)
        if not isinstance(part.get("id"), str) or not PART_ID.fullmatch(part["id"]) or part.get("kind") not in PART_KINDS:
            raise StoreError("invalid part")
        if part.get("parent_id") is not None and not PART_ID.fullmatch(str(part["parent_id"])):
            raise StoreError("invalid part")
        row = {"id": part["id"], "parent_id": part.get("parent_id"), "kind": part["kind"], "position": int(part.get("position", 0)),
               "label": str(part.get("label") or "")[:120], "question": str(part.get("question") or "")[:1000], "facets": list(part.get("facets") or [])[:3],
               "attached": list(part.get("attached") or []), "status": part.get("status", "pending"), "answer": part.get("answer"),
               "cited": list(part.get("cited") or []), "failure": part.get("failure")}
        if row["status"] not in PART_STATUSES or len(row["question"]) < 3:
            raise StoreError("invalid part")
        self._put_part(exploration_id, json.loads(json.dumps(row)))

    def update_part(self, project_id, domain_id, exploration_id, part_id, unless_status=None, **fields_):
        """Apply the changes; with unless_status, only if the part is not in that state (False otherwise), so two requests
        cannot both start answering the same part."""
        self._require_exploration(project_id, domain_id, exploration_id)
        changes = {k: v for k, v in fields_.items() if k in PART_FIELDS}
        if "status" in changes and changes["status"] not in PART_STATUSES:
            raise StoreError("invalid part status")
        return self._update_part(exploration_id, part_id, json.loads(json.dumps(changes)), unless_status)

    def delete_parts(self, project_id, domain_id, exploration_id, part_ids):
        self._require_exploration(project_id, domain_id, exploration_id)
        self._delete_parts(exploration_id, [p for p in part_ids if isinstance(p, str)])

    def delete_exploration(self, project_id, domain_id, exploration_id):
        self._require_exploration(project_id, domain_id, exploration_id)
        self._delete_exploration(project_id, domain_id, exploration_id)

    # ---- jobs ----
    def create_job(self, project_id, domain_id, kind, params, requested_by):
        self._require_domain(project_id, domain_id); check_username(requested_by)
        if not re.fullmatch(r"[a-z_]{1,40}", kind or ""):
            raise StoreError("invalid job kind")
        job_id = new_id("job")
        self._create_job(project_id, domain_id, job_id, kind, json.loads(json.dumps(params or {})), requested_by)
        self.audit(project_id, requested_by, "job.create", {"domain": domain_id, "job": job_id, "kind": kind})
        return self.job(project_id, job_id)

    def update_job(self, job_id, state=None, step=None, progress=None, error=None, expected_state=None):
        """Apply the changes; with expected_state, only if the job is still in that state (returns False otherwise), so a
        cancel made meanwhile is never overwritten."""
        if state is not None and state not in JOB_STATES:
            raise StoreError("invalid job state")
        if expected_state is not None and expected_state not in JOB_STATES:
            raise StoreError("invalid job state")
        return self._update_job(job_id, state, step, progress, (error or None) and str(error)[:500], expected_state)


class MemoryStore(BaseStore):
    """In-process store for tests and local single-process runs. Thread-safe; not persistent."""

    def __init__(self):
        self._lock = threading.RLock()
        self.projects, self._members, self.domains, self.documents = {}, {}, {}, {}
        self.layers, self.layer_docs, self.uploads = {}, {}, {}
        self.questions, self.reviews, self.runs, self.jobs = {}, {}, {}, {}
        self.audit_rows, self.tokens, self.usage_rows = [], {}, {}
        self._layer_versions = {}
        self.explorations, self.parts = {}, {}
        self.label_checks, self.label_rows = {}, {}

    # primitives
    def _create_project(self, project_id, title, created_by):
        with self._lock:
            if project_id in self.projects:
                raise StoreError("project exists")
            self.projects[project_id] = {"id": project_id, "title": title, "created_by": created_by, "created_at": _now().isoformat()}

    def _require_project(self, project_id):
        if project_id not in self.projects:
            raise NotFound("unknown project")

    def _set_member(self, project_id, username, role, added_by):
        with self._lock:
            self._members[(project_id, username)] = {"project_id": project_id, "username": username, "role": role, "added_by": added_by}

    def _remove_member(self, project_id, username):
        with self._lock:
            if self._members.pop((project_id, username), None) is None:
                raise NotFound("not a member")

    def project(self, project_id):
        p = self.projects.get(project_id)
        return copy.deepcopy(p) if p else None

    def members(self, project_id):
        return [dict(m) for (p, _), m in sorted(self._members.items()) if p == project_id]

    def role(self, project_id, username):
        m = self._members.get((project_id, username))
        return m["role"] if m else None

    def memberships(self, username):
        return {p: m["role"] for (p, u), m in self._members.items() if u == username}

    def _create_domain(self, project_id, domain_id, title, created_by):
        with self._lock:
            if domain_id in self.domains:
                raise StoreError("domain exists")
            self.domains[domain_id] = {"id": domain_id, "project_id": project_id, "title": title, "status": "draft", "corpus_version": 0,
                                       "created_by": created_by, "created_at": _now().isoformat(), "published_at": None}

    def domain_project(self, domain_id):
        d = self.domains.get(domain_id) if isinstance(domain_id, str) else None
        return d["project_id"] if d else None

    def _require_domain(self, project_id, domain_id):
        d = self.domains.get(domain_id) if isinstance(domain_id, str) else None
        if d is None or d["project_id"] != project_id:
            raise NotFound("unknown domain")

    def domain(self, project_id, domain_id):
        d = self.domains.get(domain_id)
        return copy.deepcopy(d) if d and d["project_id"] == project_id else None

    def project_domains(self, project_id):
        return [copy.deepcopy(d) for d in sorted(self.domains.values(), key=lambda d: d["id"]) if d["project_id"] == project_id]

    def domain_ids(self):
        """Every domain id, across projects (for housekeeping such as creating vector-cache folders; no content)."""
        return sorted(self.domains)

    def _put_document(self, project_id, domain_id, filename, content):
        with self._lock:
            self.documents[(domain_id, filename)] = content
            if filename == "corpus.json":
                self.domains[domain_id]["corpus_version"] += 1

    def document(self, project_id, domain_id, filename):
        if self.domain(project_id, domain_id) is None:
            raise NotFound("unknown domain")
        doc = self.documents.get((domain_id, filename))
        return copy.deepcopy(doc) if doc is not None else None

    def _set_domain_status(self, project_id, domain_id, status):
        with self._lock:
            self.domains[domain_id]["status"] = status
            if status == "published":
                self.domains[domain_id]["published_at"] = _now().isoformat()

    def _create_layer(self, name, project_id):
        with self._lock:
            if name in self.layers:
                raise StoreError("layer exists")
            self.layers[name] = {"name": name, "project_id": project_id, "shared": project_id is None}

    def layer(self, name):
        layer = self.layers.get(name)
        return dict(layer) if layer else None

    def layer_names(self, project_id):
        return sorted(n for n, l in self.layers.items() if l["shared"] or l["project_id"] == project_id)

    def _put_layer_document(self, name, filename, content):
        with self._lock:
            self.layer_docs[(name, filename)] = content
            self._layer_versions[name] = self._layer_versions.get(name, 0) + 1

    def layer_document(self, name, filename):
        doc = self.layer_docs.get((name, filename))
        return copy.deepcopy(doc) if doc is not None else None

    def layer_version(self, name):
        return self._layer_versions.get(name, 0)

    def put_upload(self, project_id, domain_id, record):
        self._require_domain(project_id, domain_id)
        with self._lock:
            if any(u["sha256"] == record["sha256"] for (d, _), u in self.uploads.items() if d == domain_id):
                raise StoreError("this file was already uploaded")
            self.uploads[(domain_id, record["id"])] = {**record, "project_id": project_id, "domain_id": domain_id}

    def update_upload(self, project_id, domain_id, upload_id, **fields_):
        self._require_domain(project_id, domain_id)
        with self._lock:
            row = self.uploads.get((domain_id, upload_id))
            if row is None:
                raise NotFound("unknown upload")
            row.update({k: v for k, v in fields_.items() if k in ("pages", "reference_key", "match", "extraction")})

    def domain_uploads(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return [copy.deepcopy(u) for (d, _), u in sorted(self.uploads.items()) if d == domain_id]

    def _put_question(self, project_id, domain_id, question_id, question_set, origin, case, check, marks):
        with self._lock:
            self.questions[(domain_id, question_id)] = {"project_id": project_id, "domain_id": domain_id, "id": question_id, "question_set": question_set,
                                                         "origin": origin, "case": case, "check": check, "marks": marks}

    def question(self, project_id, domain_id, question_id):
        q = self.questions.get((domain_id, question_id))
        return copy.deepcopy(q) if q and q["project_id"] == project_id else None

    def domain_questions(self, project_id, domain_id, question_set=None):
        self._require_domain(project_id, domain_id)
        return [copy.deepcopy(q) for (d, _), q in sorted(self.questions.items()) if d == domain_id and (question_set is None or q["question_set"] == question_set)]

    def set_question_check(self, project_id, domain_id, question_id, check=None, marks=None):
        with self._lock:
            q = self.questions.get((domain_id, question_id))
            if q is None or q["project_id"] != project_id:
                raise NotFound("unknown question")
            if check is not None:
                q["check"] = check
            if marks is not None:
                q["marks"] = marks

    def _record_review(self, project_id, domain_id, question_id, reviewer, decision, edited_case, note):
        with self._lock:
            self.reviews[(domain_id, question_id, reviewer)] = {"project_id": project_id, "domain_id": domain_id, "question_id": question_id, "reviewer": reviewer,
                                                                 "decision": decision, "edited_case": edited_case, "note": note, "decided_at": _now().isoformat()}

    def question_reviews(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return [dict(r) for (d, _, _), r in sorted(self.reviews.items()) if d == domain_id]

    def record_benchmark_run(self, project_id, domain_id, header, summary, rows):
        self._require_domain(project_id, domain_id)
        run_id = new_id("run")
        with self._lock:
            self.runs[(domain_id, run_id)] = {"project_id": project_id, "domain_id": domain_id, "id": run_id, "corpus_version": self.domains[domain_id]["corpus_version"],
                                              "header": header, "summary": summary, "rows": rows, "created_at": _now().isoformat()}
        return run_id

    def benchmark_runs(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return sorted((copy.deepcopy(r) for (d, _), r in self.runs.items() if d == domain_id), key=lambda r: r["created_at"])

    def _create_job(self, project_id, domain_id, job_id, kind, params, requested_by):
        with self._lock:
            self.jobs[job_id] = {"project_id": project_id, "domain_id": domain_id, "id": job_id, "kind": kind, "params": params, "state": "queued", "step": None,
                                 "progress": {}, "error": None, "requested_by": requested_by, "created_at": _now().isoformat(), "updated_at": _now().isoformat()}

    def job(self, project_id, job_id):
        j = self.jobs.get(job_id)
        return copy.deepcopy(j) if j and j["project_id"] == project_id else None

    def domain_jobs(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return [copy.deepcopy(j) for j in sorted(self.jobs.values(), key=lambda j: j["created_at"]) if j["domain_id"] == domain_id]

    def claim_job(self, kinds=None, job_id=None):
        """The oldest queued job (optionally of the given kinds, or only `job_id`), marked running; None if there is none."""
        with self._lock:
            for j in sorted(self.jobs.values(), key=lambda j: j["created_at"]):
                if j["state"] == "queued" and (kinds is None or j["kind"] in kinds) and (job_id is None or j["id"] == job_id):
                    j["state"], j["updated_at"] = "running", _now().isoformat()
                    return copy.deepcopy(j)
        return None

    def _update_job(self, job_id, state, step, progress, error, expected_state=None):
        with self._lock:
            j = self.jobs.get(job_id)
            if j is None:
                raise NotFound("unknown job")
            if expected_state is not None and j["state"] != expected_state:
                return False
            if state is not None: j["state"] = state
            if step is not None: j["step"] = step
            if progress is not None: j["progress"] = {**j["progress"], **progress}
            if error is not None: j["error"] = error
            j["updated_at"] = _now().isoformat()
            return True

    def _create_exploration(self, record):
        with self._lock:
            now = _now().isoformat()
            self.explorations[record["id"]] = {**record, "created_at": now, "updated_at": now}

    def exploration(self, project_id, domain_id, exploration_id):
        e = self.explorations.get(exploration_id) if isinstance(exploration_id, str) else None
        return copy.deepcopy(e) if e and e["project_id"] == project_id and e["domain_id"] == domain_id else None

    def domain_explorations(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return [copy.deepcopy(e) for e in sorted(self.explorations.values(), key=lambda e: e["created_at"], reverse=True)
                if e["project_id"] == project_id and e["domain_id"] == domain_id]

    def count_explorations(self, project_id, domain_id, username):
        return sum(1 for e in self.explorations.values() if e["project_id"] == project_id and e["domain_id"] == domain_id and e["created_by"] == username)

    def _update_exploration(self, project_id, domain_id, exploration_id, changes):
        with self._lock:
            self.explorations[exploration_id].update(changes, updated_at=_now().isoformat())

    def _delete_exploration(self, project_id, domain_id, exploration_id):
        with self._lock:
            self.explorations.pop(exploration_id, None)
            for key in [k for k in self.parts if k[0] == exploration_id]:
                del self.parts[key]

    def _put_part(self, exploration_id, row):
        with self._lock:
            now = _now().isoformat()
            old = self.parts.get((exploration_id, row["id"]))
            self.parts[(exploration_id, row["id"])] = {**row, "created_at": old["created_at"] if old else now, "updated_at": now}

    def _label_check(self, project_id, domain_id, field):
        row = self.label_checks.get((domain_id, field))
        return copy.deepcopy(row) if row and row["project_id"] == project_id else None

    def _put_label_check(self, record, clear_reviews):
        with self._lock:
            key = (record["domain_id"], record["field"])
            self.label_checks[key] = {**record, "updated_at": _now().isoformat()}
            if clear_reviews:
                for k in [k for k in self.label_rows if k[:2] == key]:
                    del self.label_rows[k]

    def _record_label(self, project_id, domain_id, field, source_id, kind, reviewer, value, note):
        with self._lock:
            if kind == "settle":
                for k in [k for k in self.label_rows if k[:4] == (domain_id, field, source_id, "settle")]:
                    del self.label_rows[k]
            self.label_rows[(domain_id, field, source_id, kind, reviewer)] = {
                "project_id": project_id, "domain_id": domain_id, "field": field, "source_id": source_id, "kind": kind, "reviewer": reviewer,
                "value": value, "note": note, "decided_at": _now().isoformat()}

    def _label_reviews(self, project_id, domain_id, field):
        return sorted((dict(r) for k, r in self.label_rows.items() if k[:2] == (domain_id, field) and r["project_id"] == project_id),
                      key=lambda r: (r["source_id"], r["decided_at"], r["reviewer"]))

    def exploration_parts(self, project_id, domain_id, exploration_id):
        self._require_exploration(project_id, domain_id, exploration_id)
        rows = [copy.deepcopy(r) for (e, _), r in self.parts.items() if e == exploration_id]
        return sorted(rows, key=lambda r: (r["position"], r["created_at"], r["id"]))

    def _update_part(self, exploration_id, part_id, changes, unless_status):
        with self._lock:
            row = self.parts.get((exploration_id, part_id))
            if row is None:
                raise NotFound("unknown part")
            if unless_status is not None and row["status"] == unless_status:
                return False
            row.update(changes, updated_at=_now().isoformat())
            return True

    def _delete_parts(self, exploration_id, part_ids):
        with self._lock:
            for pid in part_ids:
                self.parts.pop((exploration_id, pid), None)

    def audit(self, project_id, username, action, detail):
        with self._lock:
            self.audit_rows.append({"project_id": project_id, "username": username, "action": action, "detail": detail, "at": _now().isoformat()})

    def put_user_token(self, username, ciphertext):
        self.tokens[check_username(username)] = bytes(ciphertext)

    def user_token(self, username):
        return self.tokens.get(username)

    def delete_user_token(self, username):
        self.tokens.pop(username, None)

    def add_usage(self, username, project_id, kind, calls=1):
        with self._lock:
            key = (_today(), username, project_id, kind)
            self.usage_rows[key] = self.usage_rows.get(key, 0) + calls
            return self.usage_rows[key]

    def reserve_usage(self, username, project_id, kind, calls, *, user_daily, project_daily, kind_daily=None):
        """Check today's limits and record *calls* in one step. Returns None when reserved, else the limit hit:
        "user", "project" or "kind" (nothing is recorded then)."""
        with self._lock:
            reason = _limit_hit(self.usage, username, project_id, kind, calls, user_daily, project_daily, kind_daily)
            if reason is None:
                self.add_usage(username, project_id, kind, calls)
            return reason

    def usage(self, username=None, project_id=None, kind=None, day=None):
        day = day or _today()
        return sum(v for (d, u, p, k), v in self.usage_rows.items() if d == day and (username is None or u == username)
                   and (project_id is None or p == project_id) and (kind is None or k == kind))


# ---------------------------------------------------------------------------------------------------------------------
# PostgreSQL

SERVICE_DB_HOST = re.compile(r"(127\.0\.0\.1|localhost|::1|[a-z][a-z0-9-]{0,62}|[a-z0-9-]+\.pods\.[a-z0-9-]+\.tapis\.io)")


@dataclass(frozen=True)
class DatabaseSettings:
    """The service database. Loopback, a compose service name, or a Tapis pod host only; TLS required off loopback."""
    host: str = "127.0.0.1"
    port: int = 5439
    user: str = "scientific_dss"
    database: str = "scientific_dss"
    password: str = field(default="", repr=False)
    sslmode: str = "prefer"

    def __post_init__(self):
        if not SERVICE_DB_HOST.fullmatch(self.host or ""):
            raise ValueError("DSS_DB_HOST must be loopback, a compose service name or a Tapis pod host")
        if not 1 <= self.port <= 65535 or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", self.user) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", self.database):
            raise ValueError("Invalid database settings")
        if not self.password:
            raise ValueError("DSS_DB_PASSWORD is required")
        if self.sslmode not in ("disable", "prefer", "require", "verify-full"):
            raise ValueError("invalid DSS_DB_SSLMODE")
        if self.host.endswith(".tapis.io") and self.sslmode not in ("require", "verify-full"):
            raise ValueError("a Tapis pod database needs DSS_DB_SSLMODE=require or verify-full")

    @classmethod
    def from_env(cls):
        env = os.environ
        return cls(host=env.get("DSS_DB_HOST", cls.host), port=int(env.get("DSS_DB_PORT", cls.port)), user=env.get("DSS_DB_USER", cls.user),
                   database=env.get("DSS_DB_NAME", cls.database), password=env.get("DSS_DB_PASSWORD", "") or env.get("POSTGRES_PASSWORD", ""),
                   sslmode=env.get("DSS_DB_SSLMODE", cls.sslmode))


def migrate(connect):
    """Apply the bundled .sql migrations in name order, once each (same ledger as vector_store.VectorStore.migrate)."""
    applied = []
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
        done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        for resource in sorted(files("scientific_dss_kag").joinpath("migrations").iterdir(), key=lambda r: r.name):
            if resource.name.endswith(".sql") and resource.name not in done:
                conn.execute(resource.read_text())
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (resource.name,))
                applied.append(resource.name)
    return applied


class PostgresStore(BaseStore):
    def __init__(self, settings):
        import psycopg  # imported lazily so the memory store needs no database driver at import time
        self._psycopg = psycopg
        self.settings = settings

    def connect(self):
        s = self.settings
        return self._psycopg.connect(host=s.host, port=s.port, user=s.user, dbname=s.database, password=s.password, sslmode=s.sslmode, connect_timeout=5)

    def migrate(self):
        return migrate(self.connect)

    def _q(self, sql, params=(), one=False):
        with self.connect() as conn:
            cur = conn.execute(sql, params)
            if cur.description is None:
                return None
            cols = [c.name for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        return (rows[0] if rows else None) if one else rows

    @staticmethod
    def _j(value):
        return None if value is None else json.dumps(value)

    def _create_project(self, project_id, title, created_by):
        try:
            self._q("INSERT INTO projects (id, title, created_by) VALUES (%s, %s, %s)", (project_id, title, created_by))
        except self._psycopg.errors.UniqueViolation:
            raise StoreError("project exists") from None

    def _require_project(self, project_id):
        if self._q("SELECT 1 AS x FROM projects WHERE id = %s", (project_id,), one=True) is None:
            raise NotFound("unknown project")

    def _set_member(self, project_id, username, role, added_by):
        self._q("INSERT INTO members (project_id, username, role, added_by) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (project_id, username) DO UPDATE SET role = EXCLUDED.role, added_by = EXCLUDED.added_by", (project_id, username, role, added_by))

    def _remove_member(self, project_id, username):
        with self.connect() as conn:
            if conn.execute("DELETE FROM members WHERE project_id = %s AND username = %s", (project_id, username)).rowcount == 0:
                raise NotFound("not a member")

    def project(self, project_id):
        return self._q("SELECT id, title, created_by, created_at::text FROM projects WHERE id = %s", (project_id,), one=True)

    def members(self, project_id):
        return self._q("SELECT project_id, username, role, added_by FROM members WHERE project_id = %s ORDER BY username", (project_id,))

    def role(self, project_id, username):
        row = self._q("SELECT role FROM members WHERE project_id = %s AND username = %s", (project_id, username), one=True)
        return row["role"] if row else None

    def memberships(self, username):
        return {r["project_id"]: r["role"] for r in self._q("SELECT project_id, role FROM members WHERE username = %s", (username,))}

    def _create_domain(self, project_id, domain_id, title, created_by):
        try:
            self._q("INSERT INTO domains (id, project_id, title, created_by) VALUES (%s, %s, %s, %s)", (domain_id, project_id, title, created_by))
        except self._psycopg.errors.UniqueViolation:
            raise StoreError("domain exists") from None

    def domain_project(self, domain_id):
        if not isinstance(domain_id, str) or not ID_PATTERN.fullmatch(domain_id):
            return None
        row = self._q("SELECT project_id FROM domains WHERE id = %s", (domain_id,), one=True)
        return row["project_id"] if row else None

    def _require_domain(self, project_id, domain_id):
        if self.domain_project(domain_id) != project_id or project_id is None:
            raise NotFound("unknown domain")

    _DOMAIN_COLS = "id, project_id, title, status, corpus_version, created_by, created_at::text, published_at::text"

    def domain(self, project_id, domain_id):
        return self._q(f"SELECT {self._DOMAIN_COLS} FROM domains WHERE id = %s AND project_id = %s", (domain_id, project_id), one=True)

    def project_domains(self, project_id):
        return self._q(f"SELECT {self._DOMAIN_COLS} FROM domains WHERE project_id = %s ORDER BY id", (project_id,))

    def domain_ids(self):
        return [r["id"] for r in self._q("SELECT id FROM domains ORDER BY id")]

    def _put_document(self, project_id, domain_id, filename, content):
        with self.connect() as conn:
            conn.execute("INSERT INTO domain_documents (project_id, domain_id, filename, content) VALUES (%s, %s, %s, %s::jsonb) "
                         "ON CONFLICT (domain_id, filename) DO UPDATE SET content = EXCLUDED.content, updated_at = now()",
                         (project_id, domain_id, filename, self._j(content)))
            if filename == "corpus.json":
                conn.execute("UPDATE domains SET corpus_version = corpus_version + 1 WHERE id = %s AND project_id = %s", (domain_id, project_id))

    def document(self, project_id, domain_id, filename):
        self._require_domain(project_id, domain_id)
        row = self._q("SELECT content FROM domain_documents WHERE domain_id = %s AND project_id = %s AND filename = %s", (domain_id, project_id, filename), one=True)
        return row["content"] if row else None

    def _set_domain_status(self, project_id, domain_id, status):
        self._q("UPDATE domains SET status = %s, published_at = CASE WHEN %s = 'published' THEN now() ELSE published_at END WHERE id = %s AND project_id = %s",
                (status, status, domain_id, project_id))

    def _create_layer(self, name, project_id):
        try:
            self._q("INSERT INTO layers (name, project_id, shared) VALUES (%s, %s, %s)", (name, project_id, project_id is None))
        except self._psycopg.errors.UniqueViolation:
            raise StoreError("layer exists") from None

    def layer(self, name):
        return self._q("SELECT name, project_id, shared FROM layers WHERE name = %s", (name,), one=True)

    def layer_names(self, project_id):
        return [r["name"] for r in self._q("SELECT name FROM layers WHERE shared OR project_id = %s ORDER BY name", (project_id,))]

    def _put_layer_document(self, name, filename, content):
        self._q("INSERT INTO layer_documents (layer, filename, content) VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (layer, filename) DO UPDATE SET content = EXCLUDED.content, updated_at = now()", (name, filename, self._j(content)))

    def layer_document(self, name, filename):
        row = self._q("SELECT content FROM layer_documents WHERE layer = %s AND filename = %s", (name, filename), one=True)
        return row["content"] if row else None

    def layer_version(self, name):
        row = self._q("SELECT max(updated_at)::text AS v FROM layer_documents WHERE layer = %s", (name,), one=True)
        return row["v"] if row else None

    def put_upload(self, project_id, domain_id, record):
        self._require_domain(project_id, domain_id)
        try:
            self._q("INSERT INTO uploads (project_id, domain_id, id, sha256, filename, bytes, pages, reference_key, match, extraction, uploaded_by) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)",
                    (project_id, domain_id, record["id"], record["sha256"], record["filename"], record["bytes"], record.get("pages"), record.get("reference_key"),
                     self._j(record.get("match")), self._j(record.get("extraction")), record["uploaded_by"]))
        except self._psycopg.errors.UniqueViolation:
            raise StoreError("this file was already uploaded") from None

    def update_upload(self, project_id, domain_id, upload_id, **fields_):
        self._require_domain(project_id, domain_id)
        allowed = {k: v for k, v in fields_.items() if k in ("pages", "reference_key", "match", "extraction")}
        for key, value in allowed.items():
            cast = "::jsonb" if key in ("match", "extraction") else ""
            self._q(f"UPDATE uploads SET {key} = %s{cast} WHERE domain_id = %s AND project_id = %s AND id = %s",
                    (self._j(value) if cast else value, domain_id, project_id, upload_id))

    def domain_uploads(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return self._q("SELECT id, sha256, filename, bytes, pages, reference_key, match, extraction, uploaded_by, uploaded_at::text FROM uploads "
                       "WHERE domain_id = %s AND project_id = %s ORDER BY id", (domain_id, project_id))

    def _put_question(self, project_id, domain_id, question_id, question_set, origin, case, check, marks):
        self._q("INSERT INTO questions (project_id, domain_id, id, question_set, origin, case_json, check_json, marks_json) "
                "VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb) ON CONFLICT (domain_id, id) DO UPDATE SET question_set = EXCLUDED.question_set, "
                "origin = EXCLUDED.origin, case_json = EXCLUDED.case_json, check_json = EXCLUDED.check_json, marks_json = EXCLUDED.marks_json",
                (project_id, domain_id, question_id, question_set, origin, self._j(case), self._j(check), self._j(marks)))

    @staticmethod
    def _question_row(r):
        return {"project_id": r["project_id"], "domain_id": r["domain_id"], "id": r["id"], "question_set": r["question_set"], "origin": r["origin"],
                "case": r["case_json"], "check": r["check_json"], "marks": r["marks_json"]}

    def question(self, project_id, domain_id, question_id):
        r = self._q("SELECT * FROM questions WHERE domain_id = %s AND project_id = %s AND id = %s", (domain_id, project_id, question_id), one=True)
        return self._question_row(r) if r else None

    def domain_questions(self, project_id, domain_id, question_set=None):
        self._require_domain(project_id, domain_id)
        rows = self._q("SELECT * FROM questions WHERE domain_id = %s AND project_id = %s AND (%s::text IS NULL OR question_set = %s) ORDER BY id",
                       (domain_id, project_id, question_set, question_set))
        return [self._question_row(r) for r in rows]

    def set_question_check(self, project_id, domain_id, question_id, check=None, marks=None):
        if self.question(project_id, domain_id, question_id) is None:
            raise NotFound("unknown question")
        if check is not None:
            self._q("UPDATE questions SET check_json = %s::jsonb WHERE domain_id = %s AND project_id = %s AND id = %s", (self._j(check), domain_id, project_id, question_id))
        if marks is not None:
            self._q("UPDATE questions SET marks_json = %s::jsonb WHERE domain_id = %s AND project_id = %s AND id = %s", (self._j(marks), domain_id, project_id, question_id))

    def _record_review(self, project_id, domain_id, question_id, reviewer, decision, edited_case, note):
        self._q("INSERT INTO question_reviews (project_id, domain_id, question_id, reviewer, decision, edited_case, note) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s) "
                "ON CONFLICT (domain_id, question_id, reviewer) DO UPDATE SET decision = EXCLUDED.decision, edited_case = EXCLUDED.edited_case, note = EXCLUDED.note, decided_at = now()",
                (project_id, domain_id, question_id, reviewer, decision, self._j(edited_case), note))

    def question_reviews(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return self._q("SELECT project_id, domain_id, question_id, reviewer, decision, edited_case, note, decided_at::text FROM question_reviews "
                       "WHERE domain_id = %s AND project_id = %s ORDER BY question_id, reviewer", (domain_id, project_id))

    def record_benchmark_run(self, project_id, domain_id, header, summary, rows):
        self._require_domain(project_id, domain_id)
        run_id = new_id("run")
        self._q("INSERT INTO benchmark_runs (project_id, domain_id, id, corpus_version, header, summary, rows) "
                "SELECT %s, %s, %s, corpus_version, %s::jsonb, %s::jsonb, %s::jsonb FROM domains WHERE id = %s AND project_id = %s",
                (project_id, domain_id, run_id, self._j(header), self._j(summary), self._j(rows), domain_id, project_id))
        return run_id

    def benchmark_runs(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return self._q("SELECT project_id, domain_id, id, corpus_version, header, summary, rows, created_at::text FROM benchmark_runs "
                       "WHERE domain_id = %s AND project_id = %s ORDER BY created_at", (domain_id, project_id))

    def _create_job(self, project_id, domain_id, job_id, kind, params, requested_by):
        self._q("INSERT INTO jobs (project_id, domain_id, id, kind, params, requested_by) VALUES (%s, %s, %s, %s, %s::jsonb, %s)",
                (project_id, domain_id, job_id, kind, self._j(params), requested_by))

    _JOB_COLS = "project_id, domain_id, id, kind, params, state, step, progress, error, requested_by, created_at::text, updated_at::text"

    def job(self, project_id, job_id):
        return self._q(f"SELECT {self._JOB_COLS} FROM jobs WHERE id = %s AND project_id = %s", (job_id, project_id), one=True)

    def domain_jobs(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return self._q(f"SELECT {self._JOB_COLS} FROM jobs WHERE domain_id = %s AND project_id = %s ORDER BY created_at", (domain_id, project_id))

    def claim_job(self, kinds=None, job_id=None):
        with self.connect() as conn:
            row = conn.execute("UPDATE jobs SET state = 'running', updated_at = now() WHERE id = (SELECT id FROM jobs WHERE state = 'queued' "
                               "AND (%s::text[] IS NULL OR kind = ANY(%s)) AND (%s::text IS NULL OR id = %s) "
                               "ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING id, project_id",
                               (kinds, kinds, job_id, job_id)).fetchone()
        return self.job(row[1], row[0]) if row else None

    def _update_job(self, job_id, state, step, progress, error, expected_state=None):
        with self.connect() as conn:
            cur = conn.execute("UPDATE jobs SET state = COALESCE(%s, state), step = COALESCE(%s, step), progress = progress || COALESCE(%s::jsonb, '{}'::jsonb), "
                               "error = COALESCE(%s, error), updated_at = now() WHERE id = %s AND (%s::text IS NULL OR state = %s)",
                               (state, step, self._j(progress), error, job_id, expected_state, expected_state))
            return cur.rowcount == 1

    _EXPLORATION_COLS = ("id, project_id, domain_id, created_by, question, axis, status, overview, overview_cited, promoted_question_id, "
                         "created_at::text, updated_at::text")
    _PART_COLS = "id, parent_id, kind, position, label, question, facets, attached, status, answer, cited, failure, created_at::text, updated_at::text"

    def _create_exploration(self, r):
        self._q("INSERT INTO explorations (id, project_id, domain_id, created_by, question) VALUES (%s, %s, %s, %s, %s)",
                (r["id"], r["project_id"], r["domain_id"], r["created_by"], r["question"]))

    def exploration(self, project_id, domain_id, exploration_id):
        if not isinstance(exploration_id, str) or not EXPLORATION_ID.fullmatch(exploration_id):
            return None
        return self._q(f"SELECT {self._EXPLORATION_COLS} FROM explorations WHERE id = %s AND project_id = %s AND domain_id = %s",
                       (exploration_id, project_id, domain_id), one=True)

    def domain_explorations(self, project_id, domain_id):
        self._require_domain(project_id, domain_id)
        return self._q(f"SELECT {self._EXPLORATION_COLS} FROM explorations WHERE project_id = %s AND domain_id = %s ORDER BY created_at DESC",
                       (project_id, domain_id))

    def count_explorations(self, project_id, domain_id, username):
        row = self._q("SELECT count(*) AS n FROM explorations WHERE project_id = %s AND domain_id = %s AND created_by = %s",
                      (project_id, domain_id, username), one=True)
        return int(row["n"])

    def _update_exploration(self, project_id, domain_id, exploration_id, changes):
        for key, value in changes.items():  # keys come from EXPLORATION_FIELDS only
            cast = "::jsonb" if key == "overview_cited" else ""
            self._q(f"UPDATE explorations SET {key} = %s{cast}, updated_at = now() WHERE id = %s AND project_id = %s AND domain_id = %s",
                    (self._j(value) if cast else value, exploration_id, project_id, domain_id))

    def _delete_exploration(self, project_id, domain_id, exploration_id):
        self._q("DELETE FROM explorations WHERE id = %s AND project_id = %s AND domain_id = %s", (exploration_id, project_id, domain_id))

    def _put_part(self, exploration_id, r):
        self._q("INSERT INTO exploration_parts (exploration_id, id, parent_id, kind, position, label, question, facets, attached, status, answer, cited, failure) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb, %s) ON CONFLICT (exploration_id, id) DO UPDATE SET "
                "parent_id = EXCLUDED.parent_id, kind = EXCLUDED.kind, position = EXCLUDED.position, label = EXCLUDED.label, question = EXCLUDED.question, "
                "facets = EXCLUDED.facets, attached = EXCLUDED.attached, status = EXCLUDED.status, answer = EXCLUDED.answer, cited = EXCLUDED.cited, "
                "failure = EXCLUDED.failure, updated_at = now()",
                (exploration_id, r["id"], r["parent_id"], r["kind"], r["position"], r["label"], r["question"], self._j(r["facets"]), self._j(r["attached"]),
                 r["status"], r["answer"], self._j(r["cited"]), r["failure"]))

    _LABEL_CHECK_COLS = "project_id, domain_id, field, sample, seed, model, prompt_sha256, shown, report, updated_by, updated_at::text"

    def _label_check(self, project_id, domain_id, field):
        return self._q(f"SELECT {self._LABEL_CHECK_COLS} FROM label_checks WHERE domain_id = %s AND project_id = %s AND field = %s",
                       (domain_id, project_id, field), one=True)

    def _put_label_check(self, r, clear_reviews):
        with self.connect() as conn:
            conn.execute("INSERT INTO label_checks (project_id, domain_id, field, sample, seed, model, prompt_sha256, shown, report, updated_by) "
                         "VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s::jsonb, %s) ON CONFLICT (domain_id, field) DO UPDATE SET "
                         "sample = EXCLUDED.sample, seed = EXCLUDED.seed, model = EXCLUDED.model, prompt_sha256 = EXCLUDED.prompt_sha256, "
                         "shown = EXCLUDED.shown, report = EXCLUDED.report, updated_by = EXCLUDED.updated_by, updated_at = now()",
                         (r["project_id"], r["domain_id"], r["field"], self._j(r["sample"]), r["seed"], r["model"], r["prompt_sha256"], r["shown"],
                          self._j(r["report"]), r["updated_by"]))
            if clear_reviews:
                conn.execute("DELETE FROM label_reviews WHERE domain_id = %s AND field = %s", (r["domain_id"], r["field"]))

    def _record_label(self, project_id, domain_id, field, source_id, kind, reviewer, value, note):
        with self.connect() as conn:
            if kind == "settle":
                conn.execute("DELETE FROM label_reviews WHERE domain_id = %s AND field = %s AND source_id = %s AND kind = 'settle'", (domain_id, field, source_id))
            conn.execute("INSERT INTO label_reviews (project_id, domain_id, field, source_id, kind, reviewer, value, note) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                         "ON CONFLICT (domain_id, field, source_id, kind, reviewer) DO UPDATE SET value = EXCLUDED.value, note = EXCLUDED.note, decided_at = now()",
                         (project_id, domain_id, field, source_id, kind, reviewer, value, note))

    def _label_reviews(self, project_id, domain_id, field):
        return self._q("SELECT project_id, domain_id, field, source_id, kind, reviewer, value, note, decided_at::text FROM label_reviews "
                       "WHERE domain_id = %s AND project_id = %s AND field = %s ORDER BY source_id, decided_at, reviewer", (domain_id, project_id, field))

    def exploration_parts(self, project_id, domain_id, exploration_id):
        self._require_exploration(project_id, domain_id, exploration_id)
        return self._q(f"SELECT {self._PART_COLS} FROM exploration_parts WHERE exploration_id = %s ORDER BY position, created_at, id", (exploration_id,))

    def _update_part(self, exploration_id, part_id, changes, unless_status):
        if not changes:
            return self._q("SELECT 1 AS x FROM exploration_parts WHERE exploration_id = %s AND id = %s", (exploration_id, part_id), one=True) is not None
        jsonb = {"facets", "attached", "cited"}
        sets = ", ".join(f"{k} = %s{'::jsonb' if k in jsonb else ''}" for k in changes)  # keys come from PART_FIELDS only
        values = [self._j(v) if k in jsonb else v for k, v in changes.items()]
        with self.connect() as conn:
            cur = conn.execute(f"UPDATE exploration_parts SET {sets}, updated_at = now() WHERE exploration_id = %s AND id = %s "
                               "AND (%s::text IS NULL OR status <> %s)", (*values, exploration_id, part_id, unless_status, unless_status))
            if cur.rowcount == 1:
                return True
            exists = conn.execute("SELECT 1 FROM exploration_parts WHERE exploration_id = %s AND id = %s", (exploration_id, part_id)).fetchone()
        if exists is None:
            raise NotFound("unknown part")
        return False

    def _delete_parts(self, exploration_id, part_ids):
        if part_ids:
            self._q("DELETE FROM exploration_parts WHERE exploration_id = %s AND id = ANY(%s)", (exploration_id, part_ids))

    def audit(self, project_id, username, action, detail):
        self._q("INSERT INTO audit (project_id, username, action, detail) VALUES (%s, %s, %s, %s::jsonb)", (project_id, username, action, self._j(detail)))

    def put_user_token(self, username, ciphertext):
        self._q("INSERT INTO user_tokens (username, ciphertext) VALUES (%s, %s) ON CONFLICT (username) DO UPDATE SET ciphertext = EXCLUDED.ciphertext, updated_at = now()",
                (check_username(username), bytes(ciphertext)))

    def user_token(self, username):
        row = self._q("SELECT ciphertext FROM user_tokens WHERE username = %s", (username,), one=True)
        return bytes(row["ciphertext"]) if row else None

    def delete_user_token(self, username):
        self._q("DELETE FROM user_tokens WHERE username = %s", (username,))

    def add_usage(self, username, project_id, kind, calls=1):
        row = self._q(_ADD_USAGE_SQL, (username, project_id, kind, calls), one=True)
        return row["calls"]

    def reserve_usage(self, username, project_id, kind, calls, *, user_daily, project_daily, kind_daily=None):
        """As MemoryStore.reserve_usage. Transaction-scoped advisory locks on the user and the project (always in that
        order, so two requests cannot deadlock) make the check and the insert one step across pods and threads."""
        with self.connect() as conn:  # one transaction: committed on exit, rolled back on error
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("dss-usage:user:" + username,))
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("dss-usage:project:" + project_id,))

            def usage(username=None, project_id=None, kind=None):
                return int(conn.execute(_USAGE_SQL, (None, username, username, project_id, project_id, kind, kind)).fetchone()[0])

            reason = _limit_hit(usage, username, project_id, kind, calls, user_daily, project_daily, kind_daily)
            if reason is None:
                conn.execute(_ADD_USAGE_SQL, (username, project_id, kind, calls))
            return reason

    def usage(self, username=None, project_id=None, kind=None, day=None):
        row = self._q(_USAGE_SQL, (day, username, username, project_id, project_id, kind, kind), one=True)
        return int(row["n"])


def store_from_env():
    """PostgresStore when DSS_DB_HOST or DSS_DB_PASSWORD is set, else a MemoryStore (local, not persistent)."""
    if os.environ.get("DSS_DB_HOST") or os.environ.get("DSS_DB_PASSWORD"):
        return PostgresStore(DatabaseSettings.from_env())
    return MemoryStore()
