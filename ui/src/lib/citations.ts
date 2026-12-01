/**
 * Answers carry `[evidence-id]` marks (one id, or several separated by commas or semicolons). The interface shows them
 * as numbered references, numbered in order of first appearance across the whole answer or exploration. Ids the
 * service did not return as citations are left as plain text, exactly as service.js did.
 */
export const CITATION_MARK = /\[\s*([A-Za-z0-9_.:-]+(?:\s*[,;]\s*[A-Za-z0-9_.:-]+)*)\s*\]/g;

export type Segment = { kind: 'text'; text: string } | { kind: 'cite'; id: string; n: number };

/** Shared numbering: the same id gets the same number wherever it appears. */
export class Numbering {
  private order: string[] = [];

  number(id: string): number {
    let i = this.order.indexOf(id);
    if (i === -1) {
      this.order.push(id);
      i = this.order.length - 1;
    }
    return i + 1;
  }

  get ids(): readonly string[] {
    return this.order;
  }

  idAt(n: number): string | undefined {
    return this.order[n - 1];
  }
}

/** Split one paragraph into text and citation segments, numbering the known ids. */
export function segment(text: string, known: (id: string) => boolean, numbering: Numbering): Segment[] {
  const out: Segment[] = [];
  let position = 0;
  for (const mark of text.matchAll(CITATION_MARK)) {
    const ids = (mark[1] ?? '').split(/\s*[,;]\s*/).filter(known);
    if (!ids.length) continue;
    const before = text.slice(position, mark.index).replace(/\s+$/, '');
    if (before) out.push({ kind: 'text', text: before });
    for (const id of ids) out.push({ kind: 'cite', id, n: numbering.number(id) });
    position = (mark.index ?? 0) + mark[0].length;
  }
  const rest = text.slice(position);
  if (rest) out.push({ kind: 'text', text: rest });
  return out;
}

export function paragraphs(text: string): string[] {
  return text.split(/\n\s*\n/).filter((p) => p.trim().length > 0);
}
