import clsx from 'clsx';
import { useEffect, useRef } from 'react';

import { Ident } from '@/components/common/Ident';
import { ErrorMessage } from '@/components/ui/Message';
import { Skeleton } from '@/components/ui/Skeleton';
import { usePassage } from '@/lib/queries/domains';

import { useEvidence } from './CitedText';

/**
 * The numbered references in order of first citation. Clicking one (or its citation in the text) opens the passage
 * under it; the open reference scrolls into view.
 */
export function ReferenceList({ domainId, title = 'References' }: { domainId: string; title?: string }) {
  const { citations, numbering, activeId, setActiveId } = useEvidence();
  const ids = numbering.ids;
  if (!ids.length) return null;
  return (
    <section className="dss-references" aria-label={title}>
      <h2 className="dss-references__title">{title}</h2>
      <ol>
        {ids.map((id, i) => {
          const c = citations[id];
          return (
            <Reference
              key={id}
              domainId={domainId}
              id={id}
              n={i + 1}
              title={c?.title ?? c?.source_id ?? id}
              year={c?.year ?? null}
              active={activeId === id}
              onToggle={() => setActiveId(activeId === id ? null : id)}
            />
          );
        })}
      </ol>
    </section>
  );
}

function Reference({
  domainId,
  id,
  n,
  title,
  year,
  active,
  onToggle,
}: {
  domainId: string;
  id: string;
  n: number;
  title: string;
  year: number | null;
  active: boolean;
  onToggle: () => void;
}) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (active) ref.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [active]);
  return (
    <li ref={ref} id={`ref-${n}`} className={clsx(active && 'dss-reference--active')}>
      <button type="button" className="dss-ref-title" aria-expanded={active} onClick={onToggle}>
        {title}
        {year ? ` (${year})` : ''}
      </button>{' '}
      <Ident value={id} label="evidence" />
      {active ? <PassageBox domainId={domainId} evidenceId={id} /> : null}
    </li>
  );
}

function PassageBox({ domainId, evidenceId }: { domainId: string; evidenceId: string }) {
  const q = usePassage(domainId, evidenceId);
  if (q.isPending) return <Skeleton lines={3} className="mt-sm" />;
  if (q.isError) return <ErrorMessage error={q.error} scope="inline" className="mt-sm" />;
  return <div className="dss-passage">{q.data.passage}</div>;
}
