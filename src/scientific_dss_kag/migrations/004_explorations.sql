-- Research-question explorer (docs/design/2026-12-01-research-question-explorer.md): saved explorations, one row per part
-- so parts answered side by side never overwrite each other. Notes and passages are referenced by id, never copied; answer
-- text is the member's working record. Rows go with their domain (ON DELETE CASCADE).
-- Also lets shared layers hold their paper summary cards (cards.json), which every domain searching the layer uses.
-- Down: DROP TABLE exploration_parts; DROP TABLE explorations; restore the layer_documents filename check without cards.json.

CREATE TABLE IF NOT EXISTS explorations (
    id                    text        PRIMARY KEY,
    project_id            text        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    domain_id             text        NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
    created_by            text        NOT NULL,
    question              text        NOT NULL CHECK (char_length(question) <= 1000),
    axis                  text,
    status                text        NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'planned', 'answering', 'done')),
    overview              text,
    overview_cited        jsonb,
    promoted_question_id  text,
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS explorations_scope ON explorations (project_id, domain_id);
CREATE INDEX IF NOT EXISTS explorations_creator ON explorations (created_by);

CREATE TABLE IF NOT EXISTS exploration_parts (
    exploration_id  text        NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    id              text        NOT NULL,
    parent_id       text,
    kind            text        NOT NULL CHECK (kind IN ('part', 'subpart', 'followup')),
    position        integer     NOT NULL DEFAULT 0,
    label           text        NOT NULL DEFAULT '',
    question        text        NOT NULL CHECK (char_length(question) <= 1000),
    facets          jsonb       NOT NULL DEFAULT '[]'::jsonb,
    attached        jsonb       NOT NULL DEFAULT '[]'::jsonb,
    status          text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'answered', 'failed', 'stale')),
    answer          text,
    cited           jsonb       NOT NULL DEFAULT '[]'::jsonb,
    failure         text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exploration_id, id)
);

DO $$
DECLARE c text;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'layer_documents'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%filename%'
    LOOP
        EXECUTE format('ALTER TABLE layer_documents DROP CONSTRAINT %I', c);
    END LOOP;
END $$;
ALTER TABLE layer_documents ADD CONSTRAINT layer_documents_filename_check
    CHECK (filename IN ('layer.json', 'corpus.json', 'entities.json', 'links.json', 'cards.json'));
