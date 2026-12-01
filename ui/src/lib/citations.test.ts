import { describe, expect, it } from 'vitest';

import { Numbering, paragraphs, segment } from './citations';

const known = (id: string) => ['ev-a', 'ev-b', 'ev-c'].includes(id);

describe('citations', () => {
  it('numbers ids in order of first appearance and shares numbers across paragraphs', () => {
    const n = new Numbering();
    const first = segment('One [ev-b]. Two [ev-a].', known, n);
    const second = segment('Again [ev-a] and [ev-c].', known, n);
    expect(first.filter((s) => s.kind === 'cite')).toEqual([
      { kind: 'cite', id: 'ev-b', n: 1 },
      { kind: 'cite', id: 'ev-a', n: 2 },
    ]);
    expect(second.filter((s) => s.kind === 'cite')).toEqual([
      { kind: 'cite', id: 'ev-a', n: 2 },
      { kind: 'cite', id: 'ev-c', n: 3 },
    ]);
    expect([...n.ids]).toEqual(['ev-b', 'ev-a', 'ev-c']);
  });

  it('splits several ids in one mark and drops the space before a mark', () => {
    const n = new Numbering();
    expect(segment('Point [ev-a, ev-b; ev-c].', known, n)).toEqual([
      { kind: 'text', text: 'Point' },
      { kind: 'cite', id: 'ev-a', n: 1 },
      { kind: 'cite', id: 'ev-b', n: 2 },
      { kind: 'cite', id: 'ev-c', n: 3 },
      { kind: 'text', text: '.' },
    ]);
  });

  it('leaves unknown ids as plain text', () => {
    const n = new Numbering();
    expect(segment('See [ev-zzz] and [ev-a].', known, n)).toEqual([
      { kind: 'text', text: 'See [ev-zzz] and' },
      { kind: 'cite', id: 'ev-a', n: 1 },
      { kind: 'text', text: '.' },
    ]);
  });

  it('splits paragraphs on blank lines and drops empty ones', () => {
    expect(paragraphs('a\n\n\nb\n \nc')).toEqual(['a', 'b', 'c']);
  });
});
