-- Research questions (2026-11-30): one per section of a gold review paper, scored against the paragraph questions of that
-- section (docs/design/2026-11-30-review-question-decomposition.md). Widens the allowed question sets.
-- Down: delete the research rows, then restore the check with ('sentences', 'paragraphs', 'human').
DO $$
DECLARE c text;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'questions'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%question_set%'
    LOOP
        EXECUTE format('ALTER TABLE questions DROP CONSTRAINT %I', c);
    END LOOP;
END $$;
ALTER TABLE questions ADD CONSTRAINT questions_question_set_check
    CHECK (question_set IN ('sentences', 'paragraphs', 'human', 'research'));
