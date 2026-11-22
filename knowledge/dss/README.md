# `dss`: the generalized DSS knowledge layer

Knowledge about how to build and run a decision-support system for any problem, shared by every decision domain:

- **presentation**: figures, interfaces, uncertainty display, adaptive guidance;
- **methodology**: decision-analytic methods such as multi-objective optimization, MCDA, scenario analysis, elicitation;
- **process**: iterative design, stakeholder engagement, usability evaluation.

It uses the same files as a domain minus pathway, catalog and crosswalk: `layer.json`, `corpus.json`, `entities.json`,
`links.json`. Authoring inputs live beside them: `manifest.json` (sources, licenses, PDF paths and sha256), `tags.json`
(per-passage concept tags and keep decisions) and `authored-links.json` (links for every source, including local-only ones).
`scripts/build_knowledge_layer.py` turns a manifest plus local PDFs into a layer part; passage IDs depend only on the PDF text. IDs carry layer prefixes: sources `dk-`,
evidence `ev-dk-`, entities `urn:dss:`. One owner per entity: a concept such as multi-objective optimization is one
entity that several sources link to.

Two copies merge at load time: this built-in copy (committed; **public-domain or otherwise redistributable text only**)
and a user-local copy at `$DSS_DATA_DIR/knowledge/dss/` with the same files (copyrighted papers; never committed).
Source, evidence and entity IDs must be disjoint between the two.

Retrieval searches the domain alone unless a request names the layer (`"layers": ["dss", "domain"]`). `GET /guidance`
reads this layer to answer "which evidence-backed guidance applies in this pathway phase, for these classes?".

See `docs/design/2026-11-16-dss-knowledge-layer-and-vista-answers.md` and `docs/ontology.md`.
