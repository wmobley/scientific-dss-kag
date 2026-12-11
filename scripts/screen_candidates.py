#!/usr/bin/env python
"""Screen the wildfire-recovery seeds on title and abstract with Tejas (spec: docs/design/2026-12-10-wildfire-recovery-
literature-domain.md, section 3).

Reads data/candidates/wildfire-recovery/seeds.json. Papers about the Marshall Fire are excluded before screening and
never sent. The rest go to Tejas ten per call; for each the model answers include or exclude with a one-line reason.

Include if the paper studies, compares or applies an analysis, model, survey design or dataset that could inform a
recovery decision on its theme. Exclude if it is only about fire behavior or ecology, has no recovery decision, or is
about the Marshall Fire.

A reply that cannot be parsed is asked once more; a paper still without a decision is recorded as "unscreened", which
never counts as include. Calls are spaced at least 60/--per-minute seconds apart (default 20 a minute).

Writes data/candidates/wildfire-recovery/screened.json and spot-check.csv (20 includes and 20 excludes drawn with a
fixed seed, for the user to mark). All local under /data/.

A query may carry a `theme` (for example the information need it was drafted for); papers are then screened against
that theme instead of the query text. `--dir` and `--queries` point a later round at its own folder and query file.

Usage: scripts/screen_candidates.py [--env-file PATH] [--model NAME] [--per-minute 20] [--limit N] [--dir PATH]
    [--queries PATH]
"""
import argparse
import csv
import datetime
import json
import os
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CANDIDATES = ROOT / "data" / "candidates" / "wildfire-recovery"
QUERIES = ROOT / "experiments" / "wildfire" / "queries.json"
BATCH = 10
ABSTRACT_CHARS = 1200
SPOT = 20
SEED = 20261210
MODEL = "Meta-Llama-3.3-70B-Instruct"

SYSTEM = (
    "You screen research papers for a library that helps communities recover after wildfires. "
    "For each paper decide include or exclude.\n"
    "Include only if BOTH hold: (1) the paper is about recovering from a wildfire or another natural disaster "
    "(flood, hurricane, earthquake and so on); and (2) it studies, compares or applies an analysis, model, survey "
    "design or dataset that could inform a recovery decision on the paper's theme (for example debris volume "
    "estimation, insurance gap analysis, rebuild-rate modeling, smoke exposure assessment, housing-loss analysis, "
    "drinking-water testing after fire).\n"
    "Exclude if it is only about fire behavior, fire spread or ecology with no recovery decision; if it is about the "
    "theme in general with no disaster (for example property tax history, housing law, or business IT 'disaster "
    "recovery'); if it only describes or commemorates an event; or if it is about the 2021 Marshall Fire in "
    "Colorado.\n"
    "Reply with only a JSON array, one object per paper, in the order given: "
    '[{"id": "<paper id>", "decision": "include" or "exclude", "reason": "<one short sentence>"}]'
)


def load_env_file(path):
    """Set OPENAI_BASE_URL and OPENAI_API_KEY from a .env file, nothing else, never printing them."""
    for line in Path(path).read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() in ("OPENAI_BASE_URL", "OPENAI_API_KEY") and value.strip():
            os.environ[key.strip()] = value.strip().strip('"').strip("'")


def themes(spec):
    return {q["id"]: q.get("theme") or q["query"] for q in spec["queries"]}


def paper_block(item, theme_text):
    abstract = (item.get("abstract") or "")[:ABSTRACT_CHARS]
    return (f"id: {item['openalex_id']}\ntheme: {theme_text}\ntitle: {item.get('title') or ''}\n"
            f"abstract: {abstract}")


def prompt(batch, theme_of):
    blocks = [paper_block(item, theme_of(item)) for item in batch]
    return "Papers:\n\n" + "\n\n---\n\n".join(blocks)


def parse(reply, ids):
    """{id: (decision, reason)} for the ids the reply decided; anything else is left out."""
    text = re.sub(r"^```(?:json)?|```$", "", reply.strip(), flags=re.M).strip()
    start, end = text.find("["), text.rfind("]")
    try:
        rows = json.loads(text[start:end + 1]) if 0 <= start < end else []
    except json.JSONDecodeError:
        rows = []
    if not isinstance(rows, list) or not rows:
        # One malformed entry should cost one paper, not the batch: read each {...} on its own.
        rows = []
        for chunk in re.findall(r"\{[^{}]*\}?", text):
            chunk = chunk if chunk.endswith("}") else chunk.rstrip(" ]\n\"") + '"}'
            try:
                rows.append(json.loads(chunk))
            except json.JSONDecodeError:
                continue
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        pid, decision = str(row.get("id", "")).strip(), str(row.get("decision", "")).strip().lower()
        if pid in ids and decision in ("include", "exclude"):
            out[pid] = (decision, str(row.get("reason", "")).strip()[:300])
    return out


class Pace:
    def __init__(self, per_minute, clock=time.monotonic, sleep=time.sleep):
        self.interval, self.clock, self.sleep, self.last = 60.0 / per_minute, clock, sleep, None

    def wait(self):
        now = self.clock()
        if self.last is not None and now < self.last + self.interval:
            self.sleep(self.last + self.interval - now)
            now = self.last + self.interval
        self.last = now


def screen(items, chat, theme_of, pace, max_tokens=900):
    """Decide every item; returns ({id: (decision, reason)}, calls made, tokens reported)."""
    decided, calls, tokens = {}, 0, 0
    for i in range(0, len(items), BATCH):
        batch = items[i:i + BATCH]
        pending = {b["openalex_id"] for b in batch}
        for _attempt in range(2):
            todo = [b for b in batch if b["openalex_id"] in pending]
            pace.wait()
            calls += 1
            try:
                reply = chat([{"role": "system", "content": SYSTEM},
                              {"role": "user", "content": prompt(todo, theme_of)}], max_tokens=max_tokens)
            except Exception as exc:  # noqa: BLE001 - the error class only; never the request
                print(f"  call failed: {type(exc).__name__}: {exc}", flush=True)
                continue
            tokens += int((reply.usage or {}).get("total_tokens") or 0)
            got = parse(reply.content, pending)
            decided.update(got)
            pending -= set(got)
            if not pending:
                break
        print(f"  {min(i + BATCH, len(items))}/{len(items)} screened, {calls} calls", flush=True)
    return decided, calls, tokens


def spot_check(items, rng):
    rows = []
    for decision in ("include", "exclude"):
        pool = [it for it in items if it["screen"]["decision"] == decision]
        for it in rng.sample(pool, min(SPOT, len(pool))):
            rows.append({"openalex_id": it["openalex_id"], "model_decision": decision,
                         "model_reason": it["screen"]["reason"], "title": it["title"], "year": it["year"],
                         "doi": it.get("doi") or "", "your_decision": ""})
    rng.shuffle(rows)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env-file", default=str(ROOT / ".env"))
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--per-minute", type=float, default=20.0)
    parser.add_argument("--limit", type=int, default=None, help="screen only the first N (a dry check)")
    parser.add_argument("--dir", type=Path, default=CANDIDATES, help="folder with seeds.json (default: %(default)s)")
    parser.add_argument("--queries", type=Path, default=QUERIES, help="query file (default: %(default)s)")
    args = parser.parse_args(argv)
    folder = args.dir

    from scientific_dss_kag.settings import OpenAISettings
    from scientific_dss_kag.tejas_chat import TejasChat

    seeds = json.loads((folder / "seeds.json").read_text())
    theme_text = themes(json.loads(args.queries.read_text()))
    items = seeds["candidates"]

    def theme_of(item):
        return "; ".join(dict.fromkeys(theme_text[f["query"]] for f in item["found_by"]))

    to_screen = [it for it in items if it.get("marshall") != "excluded"]
    if args.limit:
        to_screen = to_screen[: args.limit]
    load_env_file(args.env_file)
    chat = TejasChat(OpenAISettings.from_env(), args.model)
    try:
        decided, calls, tokens = screen(to_screen, chat, theme_of, Pace(args.per_minute))
    finally:
        chat.close()

    for it in items:
        if it.get("marshall") == "excluded":
            it["screen"] = {"decision": "exclude", "reason": "About the Marshall Fire (excluded before screening)",
                            "by": "rule"}
        elif it["openalex_id"] in decided:
            decision, reason = decided[it["openalex_id"]]
            it["screen"] = {"decision": decision, "reason": reason, "by": args.model}
        elif any(it is s for s in to_screen):
            it["screen"] = {"decision": "unscreened", "reason": "", "by": args.model}
    screened = [it for it in items if "screen" in it]
    counts = {d: sum(it["screen"]["decision"] == d for it in screened) for d in ("include", "exclude", "unscreened")}
    report = {"screened": len(screened), **counts, "calls": calls, "reported_tokens": tokens,
              "include_with_pdf_url": sum(it["screen"]["decision"] == "include" and bool(it.get("pdf_url"))
                                          for it in screened)}
    (folder / "screened.json").write_text(json.dumps({
        "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "model": args.model, "summary": report, "candidates": screened}, indent=1))
    rows = spot_check([it for it in screened if it["screen"]["by"] != "rule"], random.Random(SEED))
    with open(folder / "spot-check.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["openalex_id"])
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
