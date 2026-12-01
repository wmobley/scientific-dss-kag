#!/usr/bin/env python
"""Spot-check the model-drafted paper descriptors before they are shown (design spec
docs/design/2026-12-01-corpus-overview-and-quality-grades.md, section C).

  sample  Draw 40 papers over both layers, stratified by layer and drafted design (every stratum gets up to 2, the rest in
          proportion), in shuffled order. Writes, to work/spot-check-<field>/ (git-ignored): one blank CSV sheet per reviewer
          (A, B) and a consensus sheet, each listing title and DOI only, so reviewers grade blind from the full paper; and a
          key file with the model's values, read only by `score`.
  score   Read the filled sheets, the key and (optionally) a second model run made with
          `draft_card_descriptors.py --sources <sampled ids> --out work/spot-check-<field>/rerun-<layer>.json`. Reports per
          field, with 95% intervals: person vs person, model vs consensus, model run 1 vs run 2; raw agreement (Wilson
          interval) and Gwet's AC1 (bootstrap interval). Quality items are scored as met (yes) / not met (partly, no) / na.
          Pass marks (model vs consensus, raw agreement): design >= 0.80, each quality item >= 0.70. Writes ids and scores
          only to experiments/results/. With --apply, records the outcome as `descriptors_checked` in each layer's cards.json
          (tied to the model and prompt hash, so a re-draft makes it stale).

Usage:
  scripts/spot_check_descriptors.py sample --field design [--n 40] [--seed 7]
  scripts/spot_check_descriptors.py score --field design [--apply]
"""
import argparse
import csv
import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.cards import DESIGNS, QUALITY_ITEMS, cards_path  # noqa: E402

LAYERS = ("dss", "edss")
PASS_MARKS = {"design": 0.80, "quality": 0.70}
REVIEWERS = ("A", "B", "consensus")
WORK = ROOT / "work"
RESULTS = ROOT / "experiments" / "results"


# ---- statistics ----

def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None)
    p = k / n
    centre, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(centre - half, 3), round(centre + half, 3))


def gwet_ac1(pairs, categories):
    """Gwet's AC1 for two raters over nominal categories; stays stable when one category dominates (plain kappa does not)."""
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    n, q = len(pairs), len(categories)
    if n == 0 or q < 2:
        return None
    pa = sum(a == b for a, b in pairs) / n
    share = Counter(x for pair in pairs for x in pair)
    pe = sum((share[c] / (2 * n)) * (1 - share[c] / (2 * n)) for c in categories) / (q - 1)
    return 1.0 if pe == 1 else (pa - pe) / (1 - pe)


def agreement(pairs, categories, seed=7, draws=2000):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    k, n = sum(a == b for a, b in pairs), len(pairs)
    ac1 = gwet_ac1(pairs, categories)
    rng, boots = random.Random(seed), []
    for _ in range(draws if n else 0):
        value = gwet_ac1([pairs[rng.randrange(n)] for _ in range(n)], categories)
        if value is not None:
            boots.append(value)
    boots.sort()
    interval = (round(boots[int(0.025 * len(boots))], 3), round(boots[int(0.975 * len(boots)) - 1], 3)) if boots else (None, None)
    return {"n": n, "agree": round(k / n, 3) if n else None, "agree_95": wilson(k, n), "ac1": None if ac1 is None else round(ac1, 3), "ac1_95": interval}


# ---- sampling ----

def stratified_sample(papers, n=40, per_stratum=2, seed=7):
    """papers: [(layer, source_id, design)]. Up to `per_stratum` from every (layer, design) stratum, the rest in proportion to
    stratum size; returned shuffled."""
    rng = random.Random(seed)
    strata = defaultdict(list)
    for p in sorted(papers):
        strata[(p[0], p[2])].append(p)
    for members in strata.values():
        rng.shuffle(members)
    chosen = [m for members in strata.values() for m in members[:per_stratum]]
    rest = [m for members in strata.values() for m in members[per_stratum:]]
    rng.shuffle(rest)
    chosen += rest[:max(0, n - len(chosen))]  # a uniform draw from the rest is proportional to stratum size
    chosen = chosen[:n]
    rng.shuffle(chosen)
    return chosen


def columns(field):
    return ["design"] if field == "design" else list(QUALITY_ITEMS)


def allowed(field):
    return list(DESIGNS) if field == "design" else ["yes", "partly", "no", "na"]


def model_values(card, field):
    if field == "design":
        return {"design": card.get("design")}
    return {k: (card.get("quality") or {}).get(k, {}).get("grade") for k in QUALITY_ITEMS}


def collapse(field, value):
    """Quality grades are gated as met / not met / na."""
    if field == "design" or value is None:
        return value
    return {"yes": "met", "partly": "not met", "no": "not met", "na": "na"}.get(value)


def load_layers():
    docs = {layer: json.loads(cards_path(layer).read_text()) for layer in LAYERS if cards_path(layer).is_file()}
    return docs


def sample(args):
    docs = load_layers()
    papers = [(layer, c["source_id"], c.get("design") or "undrafted") for layer, doc in docs.items() for c in doc["cards"]
              if args.field == "design" and c.get("design") or args.field == "quality" and c.get("quality")]
    if len(papers) < args.n:
        sys.exit(f"only {len(papers)} papers have a drafted {args.field}")
    chosen = stratified_sample(papers, n=args.n, seed=args.seed)
    cards = {(layer, c["source_id"]): c for layer, doc in docs.items() for c in doc["cards"]}
    sources = {layer: {s["id"]: s for s in json.loads((cards_path(layer).parent / "corpus.json").read_text())["sources"]} for layer in docs}
    out = WORK / f"spot-check-{args.field}"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, (layer, sid, _) in enumerate(chosen, 1):
        source = sources[layer].get(sid, {})
        rows.append({"sheet_id": f"s{i:02d}", "layer": layer, "source_id": sid, "title": cards[(layer, sid)].get("title") or source.get("title"),
                     "doi": source.get("doi") or ""})
    for reviewer in REVIEWERS:
        with open(out / f"sheet-{reviewer}.csv", "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]) + columns(args.field) + ["note"])
            writer.writeheader()
            writer.writerows(rows)
    key = {"field": args.field, "seed": args.seed, "drawn": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "papers": [{**{k: r[k] for k in ("sheet_id", "layer", "source_id")}, "model": model_values(cards[(r["layer"], r["source_id"])], args.field),
                       "origin": (cards[(r["layer"], r["source_id"])].get("descriptors_origin") or {}).get(args.field)} for r in rows]}
    (out / "key.json").write_text(json.dumps(key, indent=1) + "\n")
    (out / "README.txt").write_text(
        f"Spot-check of the model-drafted '{args.field}' ({len(rows)} papers).\n"
        "Reviewers A and B: fill your own sheet without looking at the other's. Open each paper from its DOI and read the whole\n"
        "paper, not only its abstract. Then agree on the consensus sheet together.\n"
        f"Allowed values for {', '.join(columns(args.field))}: {', '.join(allowed(args.field))}\n"
        + ("Quality items: aim = aim stated; method_fit = method fits the aim; data = data described; checked = results checked;\n"
           "limitations = limitations stated. They grade reporting and fit, not whether the findings are true.\n" if args.field == "quality" else "")
        + "Leave a cell empty if you cannot tell; use the note column for anything worth saying.\n")
    print(f"{len(rows)} papers -> {out}  ({Counter(r['layer'] for r in rows)})")
    print("second model run: " + "; ".join(
        f"draft_card_descriptors.py --layer {layer} --fields {args.field} --sources {','.join(r['source_id'] for r in rows if r['layer'] == layer)} "
        f"--out {out / f'rerun-{layer}.json'}" for layer in LAYERS if any(r["layer"] == layer for r in rows)))
    return 0


def read_sheet(path, field):
    values = {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            values[row["sheet_id"]] = {c: (" ".join(row.get(c, "").lower().split()) or None) for c in columns(field)}
    bad = {v for vals in values.values() for v in vals.values() if v is not None and v not in allowed(field)}
    if bad:
        sys.exit(f"{path.name}: values not allowed: {sorted(bad)}")
    return values


def score_field(field, key, sheets, rerun=None):
    """Per column: person vs person, model vs consensus, model vs rerun; and whether model vs consensus meets the pass mark."""
    cats = allowed(field) if field == "design" else ["met", "not met", "na"]
    report = {}
    for col in columns(field):
        def pairs(left, right):
            return [(collapse(field, left(p)), collapse(field, right(p))) for p in key["papers"]]
        model = lambda p: p["model"].get(col)  # noqa: E731
        a = lambda p: sheets["A"].get(p["sheet_id"], {}).get(col)  # noqa: E731
        b = lambda p: sheets["B"].get(p["sheet_id"], {}).get(col)  # noqa: E731
        consensus = lambda p: sheets["consensus"].get(p["sheet_id"], {}).get(col)  # noqa: E731
        entry = {"person_vs_person": agreement(pairs(a, b), cats), "model_vs_consensus": agreement(pairs(model, consensus), cats)}
        if rerun is not None:
            again = lambda p: (rerun.get(p["source_id"], {}).get(field) if field == "design" else  # noqa: E731
                               (rerun.get(p["source_id"], {}).get(field) or {}).get(col, {}).get("grade"))
            entry["model_vs_rerun"] = agreement(pairs(model, again), cats)
        mc = entry["model_vs_consensus"]
        entry["passed"] = mc["agree"] is not None and mc["agree"] >= PASS_MARKS[field]
        report[col] = entry
    return report


def score(args):
    out = WORK / f"spot-check-{args.field}"
    key = json.loads((out / "key.json").read_text())
    sheets = {r: read_sheet(out / f"sheet-{r}.csv", args.field) for r in REVIEWERS}
    rerun = {}
    for layer in LAYERS:
        path = out / f"rerun-{layer}.json"
        if path.is_file():
            rerun.update(json.loads(path.read_text())["drafts"])
    report = score_field(args.field, key, sheets, rerun or None)
    passed = all(entry["passed"] for entry in report.values())
    origins = {(p["origin"] or {}).get("model") for p in key["papers"]}, {(p["origin"] or {}).get("prompt_sha256") for p in key["papers"]}
    if len(origins[0]) != 1 or len(origins[1]) != 1:
        sys.exit("the sample mixes models or prompts; redraw it")
    model, prompt = next(iter(origins[0])), next(iter(origins[1]))
    for col, entry in report.items():
        line = "  ".join(f"{name}: agree {e['agree']} {e['agree_95']} AC1 {e['ac1']} {e['ac1_95']} (n={e['n']})"
                         for name, e in entry.items() if isinstance(e, dict))
        print(f"{col:12s} {'PASS' if entry['passed'] else 'fail'}  {line}")
    note = "provisional: about +/-14 points at 0.70 with 40 papers"
    result = {"field": args.field, "scored": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": model, "prompt_sha256": prompt,
              "pass_mark": PASS_MARKS[args.field], "passed": passed, "note": note, "papers": [p["source_id"] for p in key["papers"]], "report": report}
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"spot-check-{args.field}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    path.write_text(json.dumps(result, indent=1) + "\n")
    print(f"{'PASSED' if passed else 'NOT PASSED'} ({note}) -> {path}")
    if args.apply:
        for layer, doc in load_layers().items():
            doc.setdefault("descriptors_checked", {})[args.field] = {"passed": passed, "model": model, "prompt_sha256": prompt,
                                                                     "scored": result["scored"], "results": path.name}
            cards_path(layer).write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
        print("descriptors_checked written to " + ", ".join(LAYERS))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--field", choices=["design", "quality"], required=True)
    s.add_argument("--n", type=int, default=40)
    s.add_argument("--seed", type=int, default=7)
    c = sub.add_parser("score")
    c.add_argument("--field", choices=["design", "quality"], required=True)
    c.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    return sample(args) if args.command == "sample" else score(args)


if __name__ == "__main__":
    sys.exit(main())
