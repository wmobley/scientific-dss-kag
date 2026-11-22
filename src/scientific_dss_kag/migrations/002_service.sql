-- Domain evidence service (docs/design/2026-11-22-domain-evidence-service.md).
-- Every row that holds or paraphrases project text carries project_id; store.py requires it on every query, and the
-- project is always looked up server-side from the domain, never taken from a client.

CREATE TABLE IF NOT EXISTS projects (
    id          text        PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{0,59}$'),
    title       text        NOT NULL,
    created_by  text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS members (
    project_id  text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    username    text        NOT NULL,
    role        text        NOT NULL CHECK (role IN ('admin', 'reviewer', 'member')),
    added_by    text        NOT NULL,
    added_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, username)
);
CREATE INDEX IF NOT EXISTS members_by_user ON members (username);

-- Knowledge layers: shared (built-in, redistributable text, project_id NULL) or owned by one project.
CREATE TABLE IF NOT EXISTS layers (
    name        text        PRIMARY KEY CHECK (name ~ '^[a-z0-9][a-z0-9-]{0,59}$'),
    project_id  text        REFERENCES projects(id) ON DELETE CASCADE,
    shared      boolean     NOT NULL DEFAULT false,
    CHECK (shared = (project_id IS NULL))
);
CREATE TABLE IF NOT EXISTS layer_documents (
    layer       text        NOT NULL REFERENCES layers(name) ON DELETE CASCADE,
    filename    text        NOT NULL CHECK (filename IN ('layer.json', 'corpus.json', 'entities.json', 'links.json')),
    content     jsonb       NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (layer, filename)
);

CREATE TABLE IF NOT EXISTS domains (
    id              text        PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{0,59}$'),
    project_id      text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title           text        NOT NULL,
    status          text        NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'processing', 'review', 'published', 'archived')),
    corpus_version  integer     NOT NULL DEFAULT 0,
    created_by      text        NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    published_at    timestamptz
);
CREATE INDEX IF NOT EXISTS domains_by_project ON domains (project_id);

-- The files a file-backed domain has (domain.json, corpus.json, ...), one JSON document each, so the Retriever loads a
-- database domain exactly as it loads a directory. Passage text lives in corpus.json documents only.
CREATE TABLE IF NOT EXISTS domain_documents (
    project_id  text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id   text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    filename    text        NOT NULL CHECK (filename IN ('domain.json', 'corpus.json', 'catalog.json', 'pathway.json', 'crosswalk.json', 'entities.json', 'links.json', 'cards.json')),
    content     jsonb       NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, filename)
);

-- Uploaded papers: content hash and extraction quality; the PDF bytes stay on the project's volume path, never in a row.
CREATE TABLE IF NOT EXISTS uploads (
    project_id      text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id       text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    id              text        NOT NULL,
    sha256          char(64)    NOT NULL,
    filename        text        NOT NULL,
    bytes           integer     NOT NULL CHECK (bytes > 0),
    pages           integer,
    reference_key   text,
    match           jsonb,
    extraction      jsonb,
    uploaded_by     text        NOT NULL,
    uploaded_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, id),
    UNIQUE (domain_id, sha256)
);

-- Benchmark questions and their two-person review.
CREATE TABLE IF NOT EXISTS questions (
    project_id  text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id   text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    id          text        NOT NULL,
    question_set text       NOT NULL CHECK (question_set IN ('sentences', 'paragraphs', 'human')),
    origin      text        NOT NULL CHECK (origin IN ('drafted', 'human')),
    case_json   jsonb       NOT NULL,
    check_json  jsonb,
    marks_json  jsonb,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, id)
);
CREATE TABLE IF NOT EXISTS question_reviews (
    project_id  text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id   text        NOT NULL,
    question_id text        NOT NULL,
    reviewer    text        NOT NULL,
    decision    text        NOT NULL CHECK (decision IN ('accept', 'edit', 'reject')),
    edited_case jsonb,
    note        text,
    decided_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, question_id, reviewer),
    FOREIGN KEY (domain_id, question_id) REFERENCES questions(domain_id, id) ON DELETE CASCADE
);

-- Benchmark runs, stamped with everything that produced them.
CREATE TABLE IF NOT EXISTS benchmark_runs (
    project_id      text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id       text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    id              text        NOT NULL,
    corpus_version  integer     NOT NULL,
    header          jsonb       NOT NULL,
    summary         jsonb       NOT NULL,
    rows            jsonb       NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, id)
);

-- Pipeline jobs run by the ingestion worker, and an audit trail of every action that spends or changes something.
CREATE TABLE IF NOT EXISTS jobs (
    project_id   text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id    text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    id           text        PRIMARY KEY,
    kind         text        NOT NULL,
    params       jsonb       NOT NULL DEFAULT '{}'::jsonb,
    state        text        NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'waiting', 'done', 'failed', 'cancelled')),
    step         text,
    progress     jsonb       NOT NULL DEFAULT '{}'::jsonb,
    error        text,
    requested_by text        NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_queued ON jobs (state, created_at);

CREATE TABLE IF NOT EXISTS audit (
    id          bigserial   PRIMARY KEY,
    project_id  text,
    username    text        NOT NULL,
    action      text        NOT NULL,
    detail      jsonb       NOT NULL DEFAULT '{}'::jsonb,
    at          timestamptz NOT NULL DEFAULT now()
);

-- Encrypted Tapis refresh tokens for jobs run on a user's behalf (Subside pattern). The key is a pod secret, never here.
CREATE TABLE IF NOT EXISTS user_tokens (
    username    text        PRIMARY KEY,
    ciphertext  bytea       NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- Daily model-call counters for the per-user and per-project caps.
CREATE TABLE IF NOT EXISTS usage (
    day         date        NOT NULL,
    username    text        NOT NULL,
    project_id  text        NOT NULL,
    kind        text        NOT NULL,
    calls       integer     NOT NULL DEFAULT 0,
    PRIMARY KEY (day, username, project_id, kind)
);
