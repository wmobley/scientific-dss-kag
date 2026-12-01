import type { AttachedPaper } from './api-types';
import { DESIGNS } from './paperFields';

export interface CountRow {
  label: string;
  count: number;
}

/** Rows plus how many papers had a value at all; unknown values are coverage, never a row. */
export interface Counts {
  rows: CountRow[];
  known: number;
  total: number;
}

export type CountryMode = 'first' | 'any';

export const BIN_YEARS = 5;
export const TOP_N = 5;

/** The first copy of each paper, by `source_id`, in the order given. */
export function distinctPapers(papers: AttachedPaper[]): AttachedPaper[] {
  const seen = new Set<string>();
  return papers.filter((p) => !seen.has(p.source_id) && seen.add(p.source_id));
}

function tally(values: (string | null | undefined)[][]): Map<string, number> {
  const m = new Map<string, number>();
  for (const vs of values)
    for (const v of new Set(vs.filter((x): x is string => Boolean(x)))) m.set(v, (m.get(v) ?? 0) + 1);
  return m;
}

function byCountThenLabel(a: CountRow, b: CountRow) {
  return b.count - a.count || a.label.localeCompare(b.label);
}

function topWithOther(m: Map<string, number>, n: number): CountRow[] {
  const all = [...m].map(([label, count]) => ({ label, count })).sort(byCountThenLabel);
  const top = all.slice(0, n);
  const rest = all.slice(n).reduce((s, r) => s + r.count, 0);
  return rest ? [...top, { label: 'other', count: rest }] : top;
}

/** Counts of papers per 5-year bin, oldest first ("2015–2019"). */
export function yearCounts(papers: AttachedPaper[]): Counts {
  const ps = distinctPapers(papers);
  const years = ps.map((p) => p.year).filter((y): y is number => typeof y === 'number');
  const m = new Map<number, number>();
  for (const y of years) {
    const start = Math.floor(y / BIN_YEARS) * BIN_YEARS;
    m.set(start, (m.get(start) ?? 0) + 1);
  }
  const rows = [...m]
    .sort((a, b) => a[0] - b[0])
    .map(([start, count]) => ({ label: `${start}–${start + BIN_YEARS - 1}`, count }));
  return { rows, known: years.length, total: ps.length };
}

/** Counts per study design, in the fixed design order; designs not present are left out. */
export function designCounts(papers: AttachedPaper[]): Counts {
  const ps = distinctPapers(papers);
  const m = tally(ps.map((p) => [p.design]));
  const known = ps.filter((p) => p.design).length;
  const order = (l: string) => {
    const i = (DESIGNS as readonly string[]).indexOf(l);
    return i < 0 ? DESIGNS.length : i;
  };
  const rows = [...m].map(([label, count]) => ({ label, count })).sort((a, b) => order(a.label) - order(b.label));
  return { rows, known, total: ps.length };
}

/** Top venues plus "other". */
export function venueCounts(papers: AttachedPaper[], top = TOP_N): Counts {
  const ps = distinctPapers(papers);
  const known = ps.filter((p) => p.venue).length;
  return { rows: topWithOther(tally(ps.map((p) => [p.venue])), top), known, total: ps.length };
}

/**
 * Top countries plus "other". "first" counts each paper's first-author country; "any" counts each country once per
 * paper, so the rows can add up to more than the paper count.
 */
export function countryCounts(papers: AttachedPaper[], mode: CountryMode, top = TOP_N): Counts {
  const ps = distinctPapers(papers);
  const per = ps.map((p) => (mode === 'first' ? [p.first_author_country] : (p.countries ?? [])));
  const known = per.filter((vs) => vs.some(Boolean)).length;
  return { rows: topWithOther(tally(per), top), known, total: ps.length };
}
