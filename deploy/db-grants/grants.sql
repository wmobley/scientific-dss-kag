-- Least-privilege table grants, applied by the migrate step as the owner after every migration (idempotent).
-- dss_api: answers questions, manages projects, members and uploads, queues and cancels jobs.
-- dss_worker: runs queued jobs; it never changes projects or members.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM dss_api, dss_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM dss_api, dss_worker;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO dss_api, dss_worker;

GRANT INSERT, UPDATE, DELETE ON
    projects, members, layers, layer_documents, domains, domain_documents, uploads,
    questions, question_reviews, jobs, user_tokens, usage,
    explorations, exploration_parts, label_checks, label_reviews
    TO dss_api;
GRANT INSERT ON audit TO dss_api;

GRANT INSERT, UPDATE, DELETE ON
    domain_documents, uploads, questions, benchmark_runs, evidence_embeddings, jobs, usage
    TO dss_worker;
GRANT UPDATE ON domains TO dss_worker;
GRANT INSERT ON audit TO dss_worker;

GRANT USAGE ON SEQUENCE audit_id_seq TO dss_api, dss_worker;
