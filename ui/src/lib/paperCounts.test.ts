import { describe, expect, it } from 'vitest';

import type { AttachedPaper } from './api-types';
import { countryCounts, designCounts, distinctPapers, venueCounts, yearCounts } from './paperCounts';

const paper = (id: string, extra: Partial<AttachedPaper> = {}): AttachedPaper => ({
  source_id: id,
  cited: null,
  title: id,
  year: null,
  summary: null,
  findings: [],
  ...extra,
});

describe('paperCounts', () => {
  it('counts a paper once when it is attached to several parts', () => {
    const ps = [paper('a', { year: 2016 }), paper('b', { year: 2017 }), paper('a', { year: 2016 })];
    expect(distinctPapers(ps).map((p) => p.source_id)).toEqual(['a', 'b']);
    expect(yearCounts(ps)).toEqual({ rows: [{ label: '2015–2019', count: 2 }], known: 2, total: 2 });
  });

  it('bins years in five-year steps, oldest first, and counts missing years as coverage only', () => {
    const ps = [
      paper('a', { year: 2019 }),
      paper('b', { year: 2020 }),
      paper('c', { year: 2004 }),
      paper('d', { year: 2021 }),
      paper('e'),
    ];
    const c = yearCounts(ps);
    expect(c.rows).toEqual([
      { label: '2000–2004', count: 1 },
      { label: '2015–2019', count: 1 },
      { label: '2020–2024', count: 2 },
    ]);
    expect([c.known, c.total]).toEqual([4, 5]);
  });

  it('counts designs in the fixed design order and leaves papers without one out of the rows', () => {
    const ps = [
      paper('a', { design: 'review' }),
      paper('b', { design: 'controlled experiment' }),
      paper('c', { design: 'review' }),
      paper('d'),
    ];
    expect(designCounts(ps)).toEqual({
      rows: [
        { label: 'controlled experiment', count: 1 },
        { label: 'review', count: 2 },
      ],
      known: 3,
      total: 4,
    });
  });

  it('keeps the top five venues and sums the rest as "other"', () => {
    const venues = ['A', 'A', 'A', 'B', 'B', 'C', 'D', 'E', 'F', 'G'];
    const ps = venues.map((v, i) => paper(`p${i}`, { venue: v }));
    ps.push(paper('none'));
    const c = venueCounts(ps);
    expect(c.rows.map((r) => r.label)).toEqual(['A', 'B', 'C', 'D', 'E', 'other']);
    expect(c.rows.at(-1)).toEqual({ label: 'other', count: 2 });
    expect([c.known, c.total]).toEqual([10, 11]);
  });

  it('does not add an "other" row when there are five venues or fewer', () => {
    expect(venueCounts([paper('a', { venue: 'A' }), paper('b', { venue: 'B' })]).rows).toHaveLength(2);
  });

  it('counts first-author country, or each country once per paper for any author', () => {
    const ps = [
      paper('a', { first_author_country: 'US', countries: ['US', 'CA', 'US'] }),
      paper('b', { first_author_country: 'CA', countries: ['CA'] }),
      paper('c', { countries: [] }),
    ];
    expect(countryCounts(ps, 'first')).toEqual({
      rows: [
        { label: 'CA', count: 1 },
        { label: 'US', count: 1 },
      ],
      known: 2,
      total: 3,
    });
    const any = countryCounts(ps, 'any');
    expect(any.rows).toEqual([
      { label: 'CA', count: 2 },
      { label: 'US', count: 1 },
    ]);
    expect([any.known, any.total]).toEqual([2, 3]);
  });
});
