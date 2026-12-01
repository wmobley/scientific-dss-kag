import clsx from 'clsx';
import { createContext, useContext, type ReactNode } from 'react';

import type { Citation } from '@/lib/api-types';
import { Numbering, paragraphs, segment } from '@/lib/citations';

/**
 * One numbering shared by everything inside (an answer, or a whole exploration), plus which reference is open and how
 * to open one. The citation buttons and the reference list both read it.
 */
export interface EvidenceContextValue {
  citations: Record<string, Citation>;
  numbering: Numbering;
  activeId: string | null;
  setActiveId: (id: string | null) => void;
}

export const EvidenceContext = createContext<EvidenceContextValue | null>(null);

export function useEvidence(): EvidenceContextValue {
  const v = useContext(EvidenceContext);
  if (!v) throw new Error('CitedText needs an EvidenceContext');
  return v;
}

/** Text with `[evidence-id]` marks rendered as numbered, clickable citations. */
export function CitedText({ text, className, as: Tag = 'p' }: { text: string; className?: string; as?: 'p' | 'span' }) {
  const { citations, numbering, activeId, setActiveId } = useEvidence();
  return (
    <>
      {paragraphs(text).map((para, i) => (
        <Tag key={i} className={className}>
          {segment(para, (id) => id in citations, numbering).map((s, j) =>
            s.kind === 'text' ? (
              <span key={j}>{s.text}</span>
            ) : (
              <button
                key={j}
                type="button"
                className={clsx('dss-cite', activeId === s.id && 'dss-cite--active')}
                title={citations[s.id]?.title ?? s.id}
                aria-label={`Reference ${s.n}: ${citations[s.id]?.title ?? s.id}`}
                onClick={() => setActiveId(activeId === s.id ? null : s.id)}
              >
                [{s.n}]
              </button>
            ),
          )}
        </Tag>
      ))}
    </>
  );
}

/** A note line such as "Not covered by the evidence: …" whose items may carry citations. */
export function CitedNote({ label, items }: { label: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <p className="dss-note">
      <strong>{label} </strong>
      <CitedText text={items.join('; ')} as="span" />
    </p>
  );
}

export function EvidenceProvider({ value, children }: { value: EvidenceContextValue; children: ReactNode }) {
  return <EvidenceContext.Provider value={value}>{children}</EvidenceContext.Provider>;
}
