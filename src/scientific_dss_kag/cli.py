import argparse
import json
from .domain import DEFAULT_DOMAIN, domain_name
from .evaluation import evaluate
from .retrieval import Retriever


def main():
    parser = argparse.ArgumentParser(description="Run reproducible synthetic retrieval benchmarks and LLM tooling")
    parser.add_argument("command", choices=["benchmark", "openai-smoke", "gateway", "policy-check", "catalog-verify", "vector-migrate", "vector-index", "vector-status", "compare-backends", "crosswalk-review", "infer-eval", "link-review", "guidance", "vista-discover", "answer-eval"])
    parser.add_argument("--k", type=int, choices=range(1,21), default=None, help="top-k (default: benchmark 3, guidance 10, answer-eval 8)")
    parser.add_argument("--port", type=int, default=8092, help="gateway port (always binds 127.0.0.1)")
    parser.add_argument("--domain", default=None, help="domain under domains/ (default: DSS_DOMAIN or vector-borne-disease)")
    parser.add_argument("--layer", default=None, help="link-review: review links of a knowledge layer (e.g. dss) instead of a domain")
    tapis = parser.add_argument_group("vista-discover (read-only Tapis job inspection; prints DSS_INFER_* lines to paste into .env)")
    tapis.add_argument("--job", help="the FlexServ Tapis job UUID (or --list to see your recent jobs)")
    tapis.add_argument("--log-name", default="tapisjob.out", help="job output file to search for the Vista endpoint line")
    tapis.add_argument("--write-env", metavar="PATH", help="also read the job's FlexServ token from flexserv_access_info.txt and write the three DSS_INFER_* keys to this git-ignored env file (mode 0600); the token is never printed")
    ev = parser.add_argument_group("answer-eval (answer-level benchmark; spends one model call per case x configuration x repetition)")
    ev.add_argument("--generator", choices=["vista", "openai"], default="vista", help="vista: the user-run FlexServ job; openai: the configured Tejas endpoint")
    ev.add_argument("--benchmark", default="dss-layer-answers", help="benchmark file stem under experiments/benchmarks")
    ev.add_argument("--configs", default=",".join(["lexical", "hybrid", "ontology-infer", "ontology-expand", "ontology-expand-rank", "ontology-soft-expand-rank", "ontology-soft-expand-rank-balanced"]), help="comma-separated configuration names")
    ev.add_argument("--repetitions", type=int, default=1)
    ev.add_argument("--out", default="experiments/results", help="results directory (must be inside experiments/results)")
    ev.add_argument("--diff", action="store_true", help="offline: print the top-k per configuration and whether they differ; no model call")
    ev.add_argument("--dry-run", action="store_true", help="offline: print the run plan and call count; no model call")
    ev.add_argument("--keep-raw", action="store_true", help="also write raw claim text under work/answer-eval/ (git-ignored, mode 0600)")
    ev.add_argument("--redistributable-only", action="store_true", help="send only passages whose source is marked redistributable (default: local text may go to your own Vista job)")
    ev.add_argument("--retrieval-only", action="store_true", help="measure retrieval recall per configuration without generating answers (strategy configurations still spend one chat call per case)")
    ev.add_argument("--embed-context", choices=["none", "title", "card"], default="none", help="vista embedding: embed each passage with its paper's title (title) or title and card summary (card) as a prefix, in a separate vector cache; queries are unchanged")
    ev.add_argument("--prompt-variant", choices=["default", "exhaustive", "exhaustive8"], default="default", help="generator instructions: exhaustive asks for every distinct item the evidence supports (enumeration questions); recorded in the results header")
    guide = parser.add_argument_group("guidance (read-only; which evidence-backed guidance applies)")
    guide.add_argument("--phase", choices=["Identification", "Development", "EvaluationChoice"])
    guide.add_argument("--class", dest="klass", help="an ontology class name, e.g. Alternative")
    guide.add_argument("--component", help="substring of the condition's component, e.g. 'trade-off'")
    guide.add_argument("--layers", help="comma-separated knowledge layers (default: every loaded layer plus the domain)")
    review = parser.add_argument_group("crosswalk-review (records a person's decision; run from the repository root)")
    review.add_argument("--list", action="store_true", help="show every crosswalk entry and its review state")
    review.add_argument("--fixture-id")
    review.add_argument("--status", choices=["accepted", "rejected", "unreviewed", "reviewed", "candidate"], help="crosswalk-review: accepted/rejected/unreviewed; link-review: reviewed/candidate")
    review.add_argument("--evidence-id", help="link-review: the evidence record whose link(s) you are reviewing")
    review.add_argument("--all", dest="all_links", action="store_true", help="link-review: apply the decision to every link in the file (bulk promotion after reading --list)")
    review.add_argument("--entity", help="link-review: one entity ID; omit to apply the decision to every link of the evidence record")
    review.add_argument("--reviewer", help="the reviewer's name")
    review.add_argument("--catalog-id", help="the accepted candidate's catalog_id (needed when an entry has several candidates)")
    review.add_argument("--date", help="YYYY-MM-DD (default: today, UTC)")
    parser.add_argument("--infer-backend", choices=["offline", "tejas", "vista"], default="offline",
                        help="infer-eval: which context classifier to score (tejas and vista spend one model call per gold question)")
    parser.add_argument("--root", default=".", help="repository root for policy-check")
    args = parser.parse_args()
    if args.command == "benchmark":
        print(json.dumps(evaluate(Retriever(domain=args.domain or DEFAULT_DOMAIN), args.k or 3), indent=2))
    elif args.command == "vista-discover":
        from .settings import TapisSettings
        from .tapis_jobs import TapisError, TapisJobs, check_uuid
        try:
            settings = TapisSettings.from_env()
            if not settings.configured:
                raise ValueError("set DSS_TAPIS_BASE_URL (https://public.tapis.io) and DSS_TAPIS_TOKEN (a Tapis JWT) in the environment")
            job = None if args.list else check_uuid(args.job or "")
        except ValueError as exc:
            parser.exit(1, f"vista-discover configuration error: {exc}\n")
        reader = TapisJobs(settings)
        try:
            if args.list:
                for item in reader.list_jobs():
                    print(f"{item['uuid']}  {item['status'] or '?':10s} {item['appId'] or '?'}-{item['appVersion'] or '?'}  {item['created'] or ''}  {item['name'] or ''}")
                raise SystemExit(0)
            found = reader.discover(job, args.log_name)
        except TapisError as exc:
            parser.exit(1, f"{exc.code}: {exc}\n")
        finally:
            reader.close()
        print(f"# FlexServ job {job}: status {found['status']}, app {found['app']}")
        if found["status"] not in ("RUNNING", "FINISHED"):
            parser.exit(2, "# the job is not running yet; run again once Tapis reports RUNNING\n")
        if found["port"] is None:
            print("# no Vista endpoint line found in the job log; last lines (redacted):")
            for line in found["log_tail"] or []:
                print("#   " + line)
            parser.exit(2, "# supply the port by hand, or pass --log-name for another output file\n")
        print(f"DSS_INFER_BASE_URL={found['base_url']}")
        print(f"DSS_INFER_MODEL={found['model'] or '<not found in appArgs; copy --model-name from the job>'}")
        if args.write_env:
            from .tapis_jobs import write_env
            reader = TapisJobs(settings)
            try:
                token = reader.access_token(job, found)
            except TapisError as exc:
                parser.exit(1, f"{exc.code}: {exc}\n")
            finally:
                reader.close()
            if not token or not found["model"]:
                parser.exit(2, "# no FlexServ token (flexserv_access_info.txt) or model found; nothing written\n")
            try:
                written = write_env(args.write_env, {"DSS_INFER_BASE_URL": found["base_url"], "DSS_INFER_MODEL": found["model"], "DSS_INFER_API_KEY": token})
            except ValueError as exc:
                parser.exit(1, f"write-env refused: {exc}\n")
            print(f"# wrote {', '.join(written)} to {args.write_env} (mode 0600; the token is not shown)")
        else:
            print("# DSS_INFER_API_KEY is not printed. Pass --write-env <ignored file> to read the job's token from flexserv_access_info.txt "
                  "into that file, or set it yourself from that file.")
    elif args.command == "answer-eval":
        import datetime
        import math
        import os
        import re
        from pathlib import Path
        from .evaluation import (CONFIGURATIONS, STRATEGY_CONFIGURATIONS, VISTA_CONFIGURATIONS, DEFAULT_ANSWER_K, answer_cases, assert_no_verbatim, check_gold,
                                 evaluate_answers, evaluate_retrieval, results_header, retrieval_diff, summarize)
        from .resources import read_json
        k = args.k or DEFAULT_ANSWER_K
        configs = [c.strip() for c in args.configs.split(",") if c.strip()]
        unknown = [c for c in configs if c not in CONFIGURATIONS]
        if unknown:
            parser.exit(1, f"unknown configurations {unknown}; choose from {list(CONFIGURATIONS)}\n")
        out_dir = Path(args.out).resolve()
        allowed_root = (Path.cwd() / "experiments" / "results").resolve()
        if out_dir != allowed_root and allowed_root not in out_dir.parents:
            parser.exit(1, "--out must be experiments/results or a directory inside it\n")
        try:
            retriever = Retriever(domain=args.domain or DEFAULT_DOMAIN)
            cases = answer_cases(read_json(f"benchmarks/{args.benchmark}.json")["cases"])
            check_gold(retriever, cases)
        except (ValueError, FileNotFoundError) as exc:
            parser.exit(1, f"answer-eval: {exc}\n")
        embedder = None
        if any(c in VISTA_CONFIGURATIONS for c in configs):
            # Real embeddings from the user's endpoint: a client of its own, sized for the pool (EMBED_BATCH passages per call) plus
            # one query call per case and configuration; vectors are cached under $DSS_DATA_DIR/vectors after the first run.
            from .inference import EMBED_BATCH, MAX_ATTEMPT_BUDGET, InferenceClient, VistaEmbeddings
            from .settings import InferenceSettings
            try:
                embed_settings = InferenceSettings.from_env()
                if not embed_settings.embeddings_configured:
                    raise ValueError("vista configurations need DSS_INFER_BASE_URL, DSS_INFER_API_KEY and DSS_INFER_EMBEDDING_MODEL")
                pool = sum(1 for e in retriever.evidence_for(retriever.resolve_layers(["dss", "domain"])) if e.review_status == "reviewed")
                # facets embed up to MAX_FACETS extra queries per case (cached per query text afterwards)
                facet_queries = len(cases) * 4 if any(CONFIGURATIONS[c].get("strategy") == "facets" for c in configs if c in CONFIGURATIONS) else 0
                budget = max(1, min(MAX_ATTEMPT_BUDGET, math.ceil(pool / EMBED_BATCH) + len(cases) * len(configs) + facet_queries + 5))
                from .cards import passage_context
                context = passage_context(retriever, args.embed_context) if args.embed_context != "none" else None
                if context is not None:
                    budget = max(1, min(MAX_ATTEMPT_BUDGET, budget + math.ceil(pool / EMBED_BATCH)))  # the context cache is embedded once
                embedder = VistaEmbeddings(InferenceClient(embed_settings, attempt_budget=budget), context=context,
                                           context_name=args.embed_context if context is not None else None)
            except ValueError as exc:
                parser.exit(1, f"inference configuration error: {exc}\n")
        strategies = None
        strategy_configs = [c for c in configs if c in STRATEGY_CONFIGURATIONS]
        if strategy_configs:
            # Model-backed retrieval strategies: one chat call per case and strategy configuration, on a client of their own.
            from .inference import MAX_ATTEMPT_BUDGET, InferenceClient
            from .settings import InferenceSettings
            from .strategies import RetrievalStrategies
            try:
                strategy_settings = InferenceSettings.from_env()
                if not strategy_settings.configured:
                    raise ValueError("strategy configurations need DSS_INFER_BASE_URL, DSS_INFER_MODEL and DSS_INFER_API_KEY")
                # cards (two rerank calls) and hypothetical (one chat, one rerank) spend two calls per case; facets one chat plus up to five reranks; the others one
                calls_per_case = sum(6 if CONFIGURATIONS[c].get("strategy") == "facets" else 2 if CONFIGURATIONS[c].get("strategy") in ("cards", "hypothetical") else 1 for c in strategy_configs)
                planned_strategy_calls = len(cases) * calls_per_case * max(1, args.repetitions) + 5
                if planned_strategy_calls > MAX_ATTEMPT_BUDGET:
                    print(f"warning: strategy calls planned ({planned_strategy_calls}) exceed the client's attempt budget ({MAX_ATTEMPT_BUDGET}); split the run", flush=True)
                budget = max(1, min(MAX_ATTEMPT_BUDGET, planned_strategy_calls))
                strategy_client = InferenceClient(strategy_settings, attempt_budget=budget)
                from .cards import card_docs, load_cards
                cards = [doc for layer in retriever.layers for doc in card_docs(load_cards(layer))] if any(c.startswith("cards") for c in strategy_configs) else []
                strategies = RetrievalStrategies(retriever, strategy_client.chat, embedder, rerank=strategy_client.rerank if strategy_settings.rerank_model else None, cards=cards,
                                                 facets_cache=Path("work") / "question-facets.json")  # git-ignored; question typings, no passage text
            except ValueError as exc:
                parser.exit(1, f"inference configuration error: {exc}\n")
        if args.diff:
            print(json.dumps(retrieval_diff(retriever, cases, configs, k, embedder, strategies), indent=2))
            raise SystemExit(0)
        planned = len(cases) * len(configs) * args.repetitions
        plan = {"domain": retriever.domain, "benchmark": args.benchmark, "cases": len(cases), "configurations": configs, "repetitions": args.repetitions,
                "k": k, "generator": "none (retrieval only)" if args.retrieval_only else args.generator, "planned_calls": planned, "out": str(out_dir), "redistributable_only": args.redistributable_only}
        if args.dry_run:
            print(json.dumps({**plan, "dry_run": True, "note": "no model call was made"}, indent=2))
            raise SystemExit(0)
        if args.retrieval_only:
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            out_dir.mkdir(parents=True, exist_ok=True)

            def on_retrieval_row(row):
                print(f"  {row['configuration']:34s} {row['case_id']:30s} recall={row['retrieval_recall']} top3={row['top3_recall']} strategy={row['strategy'] or '-'}", flush=True)
            result = evaluate_retrieval(retriever, cases, configs, k, embedder, strategies, on_row=on_retrieval_row, benchmark=args.benchmark)
            result["header"]["embed_context"] = args.embed_context
            final = out_dir / f"{retriever.domain}-retrieval-{args.benchmark}-{stamp}.json"
            final.write_text(json.dumps(result, indent=1) + "\n")
            print(json.dumps({"results": str(final), "summary": result["summary"]["by_configuration"]}, indent=2))
            raise SystemExit(0)
        context_filter = None
        if args.redistributable_only:
            context_filter = lambda r: r["layer"] == "domain" or r["source"].get("redistributable") is True  # noqa: E731
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir.mkdir(parents=True, exist_ok=True)
        if args.generator == "vista":
            from .answers import VistaAnswerer
            from .context_inference import ClassifierError
            from .inference import MAX_ATTEMPT_BUDGET, InferenceClient
            from .settings import InferenceSettings
            try:
                settings = InferenceSettings.from_env()
                if not settings.configured:
                    raise ValueError("set DSS_INFER_BASE_URL, DSS_INFER_MODEL and DSS_INFER_API_KEY (or flex_serve_token); try `scientific-dss vista-discover`")
                client = InferenceClient(settings, attempt_budget=max(1, min(MAX_ATTEMPT_BUDGET, math.ceil(planned * 1.1))))
            except ValueError as exc:
                parser.exit(1, f"inference configuration error: {exc}\n")
            model = settings.model
            generate = VistaAnswerer(client.chat, model, ClassifierError, variant=args.prompt_variant).answer
            closer = client.close
            operation = None
        else:
            from .answers import failed_answer
            from .openai_provider import OpenAIProvider, ProviderError
            from .settings import OpenAISettings
            provider = OpenAIProvider(OpenAISettings.from_env())
            model = provider.settings.response_model

            def generate(query, retrieval):
                try:
                    return provider.answer(query, retrieval)
                except ProviderError as exc:
                    return failed_answer(exc.code, retrieval, "openai", model)
            closer = provider.close
            operation = provider.operation
        slug = re.sub(r"[^A-Za-z0-9.-]+", "_", model)
        stem = f"{retriever.domain}-{args.generator}-{slug}-{stamp}"
        rows_path = out_dir / f"{stem}.rows.jsonl"
        rows_file = open(rows_path, "a", encoding="utf-8")
        done_rows, done_raw = [], []
        raw_file = raw_path = None
        if args.keep_raw:  # claim text is written as each answer completes (git-ignored, mode 0600), not only at the end
            raw_dir = Path("work") / "answer-eval"
            raw_dir.mkdir(parents=True, exist_ok=True)
            raw_path = raw_dir / f"{stem}.raw.jsonl"
            raw_file = os.fdopen(os.open(raw_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8")

        def on_raw(item):
            done_raw.append(item)
            if raw_file is not None:
                raw_file.write(json.dumps(item) + "\n")
                raw_file.flush()

        def on_row(row):
            done_rows.append(row)
            rows_file.write(json.dumps(row) + "\n")
            rows_file.flush()
            print(f"  {row['configuration']:22s} {row['case_id']:24s} rep {row['repetition']} status={row['status']:9s} failure={row['failure']} latency={row['latency_s']}s", flush=True)
        print(json.dumps(plan), flush=True)
        try:
            if operation is not None:
                with operation():
                    result = evaluate_answers(retriever, cases, generate, configs, args.repetitions, k, on_row=on_row, on_raw=on_raw, context_filter=context_filter,
                                              generator_label=args.generator, model=model, embedder=embedder, benchmark=args.benchmark, strategies=strategies)
            else:
                result = evaluate_answers(retriever, cases, generate, configs, args.repetitions, k, on_row=on_row, on_raw=on_raw, context_filter=context_filter,
                                          generator_label=args.generator, model=model, embedder=embedder, benchmark=args.benchmark, strategies=strategies)
        except Exception as exc:  # whatever ran is already in the rows file; with rows, write a partial results file the judge can read
            rows_file.close()
            if raw_file is not None:
                raw_file.close()
            if not done_rows:
                parser.exit(1, f"answer-eval stopped: {exc.__class__.__name__}; no answers were completed\n")
            result = {"header": results_header(retriever, cases, configs, k, args.repetitions, args.generator, model, done_rows, args.benchmark),
                      "summary": summarize(done_rows, configs), "rows": done_rows, "raw": done_raw}
            result["header"]["partial"] = {"completed": len(done_rows), "planned": planned, "stopped_by": exc.__class__.__name__}
            print(f"answer-eval stopped: {exc.__class__.__name__} after {len(done_rows)} of {planned} answers; writing a partial results file", flush=True)
        finally:
            closer()
        rows_file.close()
        if raw_file is not None and not raw_file.closed:
            raw_file.close()
        passages = [e.passage for e in retriever.evidence_for(["domain", *retriever.layers])]
        try:
            assert_no_verbatim(result["raw"], passages)
            verbatim = "none"
        except ValueError as exc:
            verbatim = str(exc)
        result["header"]["raw_verbatim_check"] = verbatim
        result["header"]["held_out"] = read_json(f"benchmarks/{args.benchmark}.json").get("held_out", [])  # questions kept out of the set, with reasons
        result["header"]["prompt_variant"] = args.prompt_variant
        result["header"]["embed_context"] = args.embed_context
        final = out_dir / f"{stem}.json"
        final.write_text(json.dumps({"header": result["header"], "summary": result["summary"], "rows": result["rows"]}, indent=1) + "\n")
        rows_path.unlink()
        if raw_path is not None:
            print(f"raw claim text: {raw_path} (git-ignored)")
        print(json.dumps({"results": str(final), "summary": result["summary"]["by_configuration"]}, indent=2))
    elif args.command == "guidance":
        from .guidance import guidance
        try:
            retriever = Retriever(domain=args.domain or DEFAULT_DOMAIN)
            layers = [v.strip() for v in args.layers.split(",")] if args.layers else None
            print(json.dumps(guidance(retriever, args.phase, args.klass, args.component, args.k or 10, layers), indent=2))
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
    elif args.command == "infer-eval":
        from .context_inference import ClassifierError, ModelClassifier, classify_offline
        from .evaluation import evaluate_inference
        from .resources import read_json
        from .retrieval import CONCEPTS
        cases = read_json("benchmarks/context-inference-gold.json")["cases"]
        if args.infer_backend == "offline":
            print(json.dumps(evaluate_inference(cases, classify_offline, "offline-terms"), indent=2))
        elif args.infer_backend == "vista":
            from .inference import InferenceClient
            from .settings import InferenceSettings
            try:
                settings = InferenceSettings.from_env()
                if not settings.configured:
                    raise ValueError("set DSS_INFER_BASE_URL, DSS_INFER_MODEL and DSS_INFER_API_KEY")
            except ValueError as exc:
                parser.exit(1, f"inference configuration error: {exc}\n")
            client = InferenceClient(settings)
            try:
                classifier = ModelClassifier("llm:vista:" + settings.model, client.complete, CONCEPTS)
                print(json.dumps(evaluate_inference(cases, classifier.classify, "vista:" + settings.model), indent=2))
            finally:
                client.close()
        else:
            from .openai_provider import OpenAIProvider, ProviderError
            from .settings import OpenAISettings
            provider = OpenAIProvider(OpenAISettings.from_env())

            def complete(messages):
                try:
                    return provider.chat_text(messages)
                except ProviderError:
                    raise ClassifierError("The Tejas call failed.") from None
            try:
                with provider.operation():
                    classifier = ModelClassifier("llm:tejas", complete, CONCEPTS)
                    print(json.dumps(evaluate_inference(cases, classifier.classify, "tejas:" + provider.settings.response_model), indent=2))
            except ProviderError as exc:
                parser.exit(1, f"{exc.code}: {exc}\n")
            finally:
                provider.close()
    elif args.command == "policy-check":
        from .policy import check_policy
        result = check_policy(args.root)
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["ok"] else 1)
    elif args.command == "catalog-verify":
        import httpx
        from .connectors import CatalogClient
        from .crosswalk import aligned, validate_crosswalk
        from .domain import load
        from .settings import catalog_url_from_env
        try:
            url, domain = catalog_url_from_env(), domain_name(args.domain)
        except ValueError as exc:
            parser.exit(1, f"catalog-verify configuration error: {exc}\n")
        client = CatalogClient(url)  # anonymous, GET-only
        try:
            index = {kind: client.list_all(kind)["normalized"] for kind in ("standardvariables", "models")}
        except (httpx.HTTPError, ValueError) as exc:
            parser.exit(1, f"catalog read failed: {type(exc).__name__}\n")
        finally:
            client.close()
        crosswalk = load(domain, "crosswalk.json")
        report = validate_crosswalk(crosswalk, index, load(domain, "catalog.json"))
        print(json.dumps({"domain": domain, "catalog_host": url.split("/")[2],
                          "live_counts": {k: len(v) for k, v in index.items()},
                          "validation": report, "aligned_after_human_review": aligned(crosswalk),
                          "note": "A passing check proves IDs, labels and SVO links exist in the live catalog, not scientific applicability."}, indent=2))
        raise SystemExit(0 if report["ok"] else 1)
    elif args.command in ("vector-migrate", "vector-index", "vector-status", "compare-backends"):
        from dotenv import load_dotenv
        from .vector_store import VectorSettings, VectorStore, build_index
        load_dotenv(".env.openspg", override=False)  # local, git-ignored secrets (POSTGRES_PASSWORD)
        try:
            store = VectorStore(VectorSettings.from_env())
            domain = domain_name(args.domain)
            if args.command == "vector-migrate":
                print(json.dumps({"applied": store.migrate()}))
            elif args.command == "vector-status":
                print(json.dumps({"domain": domain, "indexes": store.status(domain)}, indent=2))
            else:  # these spend model calls: one batched call for the index, len(cases) + 1 for the comparison
                from .openai_provider import OpenAIProvider, ProviderError
                from .settings import OpenAISettings
                provider = OpenAIProvider(OpenAISettings.from_env())
                retriever = Retriever(domain=domain)
                try:
                    with provider.operation():
                        if args.command == "vector-index":
                            print(json.dumps(build_index(provider, store, retriever), indent=2))
                        else:
                            from .evaluation import compare_backends
                            print(json.dumps(compare_backends(retriever, provider, store, args.k or 3), indent=2))
                except ProviderError as exc:
                    parser.exit(1, f"{exc.code}: {exc}\n")
                finally:
                    provider.close()
        except ValueError as exc:
            parser.exit(1, f"vector store configuration error: {exc}\n")
        except Exception as exc:  # database errors must not print connection details
            if exc.__class__.__module__.startswith("psycopg") or exc.__class__.__name__ == "StaleIndex":
                parser.exit(1, f"vector store error: {exc.__class__.__name__}: {str(exc).splitlines()[0][:160] if exc.__class__.__name__ == 'StaleIndex' else 'is it running and migrated? (docs/setup.md)'}\n")
            raise
    elif args.command == "link-review":
        import datetime
        from pathlib import Path
        from .domain import links_path, load, load_layer, load_optional
        from .entities import apply_link_review
        try:
            if args.layer:
                path = links_path(layer=args.layer)
                layer = load_layer(args.layer)
                corpus = {e["id"]: e for e in layer["corpus"]["evidence"]}
                labels = {e["id"]: e["label"] for e in layer["entities"]}
            else:
                domain = domain_name(args.domain)
                path = links_path(domain=domain)
                corpus = {e["id"]: e for e in load(domain, "corpus.json")["evidence"]}
                labels = {e["id"]: e["label"] for key in ("models", "variables") for e in load(domain, "catalog.json")[key]}
                labels.update({e["id"]: e["label"] for e in (load_optional(domain, "entities.json") or {}).get("entities", [])})
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        if not path.is_file():
            parser.exit(1, f"{path} not found; built-in records are edited relative to the repository root, user records under DSS_DATA_DIR\n")
        doc = json.loads(path.read_text())
        if args.list or not args.status:
            by_evidence = {}
            for link in doc["links"]:
                by_evidence.setdefault(link["evidence_id"], []).append(link)
            for evidence_id, links in by_evidence.items():
                print(f"{evidence_id}: {corpus[evidence_id]['passage'][:160]}")
                for link in links:
                    who = f" by {link['reviewer']} {link['date']}" if link.get("reviewer") else ""
                    print(f"    {link['status']:9s} {link['entity']}  ({labels.get(link['entity'], '?')}){who}")
            raise SystemExit(0)
        if args.status not in ("reviewed", "candidate") or not (args.evidence_id or args.all_links):
            parser.exit(1, "--evidence-id (or --all) and --status reviewed|candidate are required to record a decision\n")
        date = args.date or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        try:
            if args.all_links:
                updated = doc
                for evidence_id in sorted({l["evidence_id"] for l in doc["links"]}):
                    updated = apply_link_review(updated, evidence_id, args.status, args.reviewer, date)
            else:
                updated = apply_link_review(doc, args.evidence_id, args.status, args.reviewer, date, args.entity)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n")
        what = "every link in the file" if args.all_links else (args.evidence_id + (f" -> {args.entity}" if args.entity else " (every link)"))
        print(f"Recorded {args.status} for {what} in {path}.")
    elif args.command == "crosswalk-review":
        import datetime
        from pathlib import Path
        from .crosswalk import apply_review
        try:
            domain = domain_name(args.domain)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        path = Path("domains") / domain / "crosswalk.json"
        if not path.is_file():
            parser.exit(1, f"{path} not found; run this from the repository root\n")
        crosswalk = json.loads(path.read_text())
        if args.list or not args.status:
            for entry in crosswalk["entries"]:
                print(f"{entry['review']['status']:11s} {entry['kind']:8s} {entry['fixture_id']}  <- " + " | ".join(
                    f"{c['label']} ({'SVO' if c['svo_uri'] else 'no SVO'}, {c['confidence']})" for c in entry["candidates"]))
            raise SystemExit(0)
        if not args.fixture_id:
            parser.exit(1, "--fixture-id is required with --status\n")
        try:
            updated = apply_review(crosswalk, args.fixture_id, args.status, args.reviewer, args.date or datetime.datetime.now(datetime.timezone.utc).date().isoformat(), args.catalog_id)
        except ValueError as exc:
            parser.exit(1, f"{exc}\n")
        path.write_text(json.dumps(updated, indent=1, ensure_ascii=False) + "\n")
        print(f"Recorded {args.status} for {args.fixture_id} in {path}. Re-check with: scientific-dss catalog-verify --domain {domain}")
    elif args.command == "gateway":
        import uvicorn
        from .gateway import create_gateway_app
        from .settings import GatewaySettings
        try:
            settings = GatewaySettings.from_env()
        except ValueError as exc:
            parser.exit(1, f"gateway configuration error: {exc}\n")
        uvicorn.run(create_gateway_app(settings), host="127.0.0.1", port=args.port, log_level="warning")
    else:
        from .models import RetrievalRequest
        from .openai_provider import OpenAIProvider, ProviderError
        from .settings import OpenAISettings
        provider = OpenAIProvider(OpenAISettings.from_env())
        try:
            with provider.operation():
                request = RetrievalRequest(query="What limitations affect MaxEnt habitat suitability interpretation?", mode="ontology", context=["ScientificMethod"], backend="openai", k=2)
                retrieval = Retriever().retrieve(request, provider)
                answer = provider.answer(request.query, retrieval)
                print(json.dumps({"provider": provider.status(), "answer": answer,
                                  "retrieval_method": retrieval["method"], "embedding_usage": retrieval["embedding_usage"]}, indent=2))
        except ProviderError as exc:
            parser.exit(1, f"{exc.code}: {exc}\n")
        finally:
            provider.close()


if __name__ == "__main__":
    main()
