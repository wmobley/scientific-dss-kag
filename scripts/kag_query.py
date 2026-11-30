#!/usr/bin/env python3
"""Ask KAG's solver one question (use the KAG virtualenv's python, from the KAG project directory):

    cd work/kag/project/GwSubsidence && ../../.venv/bin/python ../../../../scripts/kag_query.py "question" [trace.json]

Prints JSON: the answer, the trace's top-level keys and every evidence ID (ev-...) that appears anywhere in
the trace. With a second argument it also writes {"answer", "reference"} (what the adapter reads) to that file.
"""
import asyncio
import json
import os
import re
import sys

EVIDENCE_ID = re.compile(r"\bev-[a-z0-9-]+\b")


def ids_in(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            ids_in(key, found)
            ids_in(value, found)
    elif isinstance(node, (list, tuple)):
        for item in node:
            ids_in(item, found)
    elif isinstance(node, str):
        found.update(EVIDENCE_ID.findall(node))
    return found


async def ask(query):
    from kag.common.conf import KAG_CONFIG
    from kag.common.registry import import_modules_from_path
    from kag.interface import SolverPipelineABC
    from kag.solver.reporter.trace_log_reporter import TraceLogReporter

    # Our answer prompts (English only; selected by the project's biz_scene "dss"), then any the project defines.
    import_modules_from_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "kag_prompts"))
    if os.path.isdir("./prompt"):
        import_modules_from_path("./prompt")
    reporter = TraceLogReporter()
    pipeline = SolverPipelineABC.from_config(KAG_CONFIG.all_config["kag_solver_pipeline"])
    answer = await pipeline.ainvoke(query, reporter=reporter)
    info, _status = reporter.generate_report_data()
    return answer, info.to_dict(), cited_chunks(reporter)


def cited_chunks(reporter):
    """The exact chunk:N_M -> chunk mapping the answer prompt was given. KAG's own trace drops it, but the
    reporter still holds it: each entry's document_id is the chunk ID (our evidence ID) and content is its text."""
    for data in reporter.report_stream_data.values():
        if data.get("segment") == "generator_reference_all":
            return [{"id": ref.get("id"), "document_id": ref.get("document_id"), "content": ref.get("content")}
                    for ref in data.get("content") or [] if isinstance(ref, dict)]
    return None


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    answer, trace, chunks = asyncio.run(ask(sys.argv[1]))
    if len(sys.argv) == 3:
        with open(sys.argv[2], "w") as handle:
            json.dump({"answer": answer if isinstance(answer, str) else str(answer), "reference": trace.get("reference"), "answer_chunks": chunks}, handle, default=str)
    print(json.dumps({"query": sys.argv[1], "answer": answer if isinstance(answer, str) else str(answer),
                      "trace_keys": sorted(trace) if isinstance(trace, dict) else None,
                      "evidence_ids_in_trace": sorted(ids_in(trace, set()))}, indent=1))
