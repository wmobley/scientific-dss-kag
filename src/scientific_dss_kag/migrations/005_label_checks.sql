-- Spot-checking model-drafted paper labels in the Review tab (docs/design/2026-12-01-corpus-overview-and-quality-grades.md,
-- revision 3). One check per domain and field: the drawn sample, the model and prompt hash of the drafts it checks, whether
-- the field is shown, and a snapshot of the report when that was decided. Reviews hold only labels from fixed lists and short
-- notes, never paper text. Rows go with their domain (ON DELETE CASCADE).
-- Down: DROP TABLE label_reviews; DROP TABLE label_checks;

CREATE TABLE IF NOT EXISTS label_checks (
    project_id     text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id      text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    field          text        NOT NULL CHECK (field IN ('design', 'quality')),
    sample         jsonb       NOT NULL DEFAULT '[]'::jsonb,
    seed           integer     NOT NULL DEFAULT 7,
    model          text,
    prompt_sha256  text,
    shown          boolean     NOT NULL DEFAULT false,
    report         jsonb,
    updated_by     text        NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, field)
);

CREATE TABLE IF NOT EXISTS label_reviews (
    project_id   text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id    text        NOT NULL,
    field        text        NOT NULL,
    source_id    text        NOT NULL,
    kind         text        NOT NULL CHECK (kind IN ('review', 'settle')),
    reviewer     text        NOT NULL,
    value        text,
    note         text        CHECK (char_length(note) <= 1000),
    decided_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (domain_id, field, source_id, kind, reviewer),
    FOREIGN KEY (domain_id, field) REFERENCES label_checks(domain_id, field) ON DELETE CASCADE
);
