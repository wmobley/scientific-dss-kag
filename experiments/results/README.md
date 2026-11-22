# Answer-level results

Output of `scientific-dss answer-eval`. Each file is one run: a `header` (domain, corpus and layer hashes, per-source hashes of the
layer, benchmark hash, ontology version, generator, model, k, repetitions, configurations, total calls, limitations), a `summary`
(per configuration and per capability) and `rows`.

Rows are an allowlist of IDs and numbers only (`ROW_FIELDS` in `evaluation.py`): retrieved and cited evidence IDs, recall and
coverage ratios, status and failure code, latency, claim counts and lengths. **No prompts, passages, claim text, endpoint URLs,
ports or token usage are written here.** Raw replies and claim text go to the git-ignored `work/answer-eval/` with `--keep-raw`.

Results from local-only sources (copyrighted papers under `$DSS_DATA_DIR`) reproduce only where those PDFs are; the header's
`layer_source_hashes` says which sources were loaded. These runs are a pipeline and generator check on a small corpus, not an
ontology-effectiveness result; see the design spec of 2026-11-16.
