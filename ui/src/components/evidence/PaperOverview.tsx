import clsx from 'clsx';
import { useState } from 'react';

import { Disclosure } from '@/components/ui/Disclosure';
import { ErrorMessage } from '@/components/ui/Message';
import { Pill, type Tone } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import { Dash, Table } from '@/components/ui/Table';
import type { AttachedPaper, QualityGrade, QualityKey } from '@/lib/api-types';
import { ApiError } from '@/lib/api';
import {
  countryCounts,
  designCounts,
  distinctPapers,
  venueCounts,
  yearCounts,
  type Counts,
  type CountryMode,
} from '@/lib/paperCounts';
import { GRADE_TEXT, GRADE_WORDS, QUALITY_KEYS, QUALITY_LABELS } from '@/lib/paperFields';
import { usePassage } from '@/lib/queries/domains';

/** Below this many papers, counts are a plain list; from here they are bars (venue and country appear from here too). */
export const BARS_FROM = 10;

const GRADE_TONE: Record<QualityGrade, Tone> = { yes: 'done', partly: 'warning', no: 'failed', na: 'neutral' };

/**
 * "About these papers": counts of year, design, venue and country over a set of attached papers, and, when any paper has
 * a checked reporting checklist, a table of its grades. Closed by default. Papers are deduplicated by `source_id`.
 */
export function PaperOverview({
  papers,
  domainId,
  size = 'small',
}: {
  papers: AttachedPaper[];
  domainId: string;
  size?: 'normal' | 'small';
}) {
  const [mode, setMode] = useState<CountryMode>('first');
  const distinct = distinctPapers(papers);
  if (!distinct.length) return null;
  const bars = distinct.length >= BARS_FROM;
  const hasDesign = distinct.some((p) => p.design);
  const hasQuality = distinct.some((p) => p.quality);
  return (
    <Disclosure summary="About these papers" count={distinct.length} size={size}>
      <div className="flex flex-col gap-md">
        <CountBlock title="Year" noun="year" counts={yearCounts(distinct)} bars={bars} />
        {hasDesign ? (
          <CountBlock title="Study design" noun="design" counts={designCounts(distinct)} bars={bars} />
        ) : null}
        <CountBlock title="Venue" noun="venue" counts={venueCounts(distinct)} bars={bars} listOnlyFromBars />
        <CountBlock
          title={mode === 'first' ? 'Country of the first author' : 'Country of any author'}
          noun="country"
          counts={countryCounts(distinct, mode)}
          bars={bars}
          listOnlyFromBars
          action={
            <button
              type="button"
              className="dss-small underline"
              aria-pressed={mode === 'any'}
              onClick={() => setMode(mode === 'first' ? 'any' : 'first')}
            >
              {mode === 'first' ? 'Show any author' : 'Show first author only'}
            </button>
          }
          note={
            mode === 'any'
              ? 'A paper counts once for each country among its authors, so the totals can exceed the number of papers.'
              : undefined
          }
        />
        {hasQuality ? <QualityTable papers={distinct} domainId={domainId} /> : null}
      </div>
    </Disclosure>
  );
}

function CountBlock({
  title,
  noun,
  counts,
  bars,
  listOnlyFromBars = false,
  action,
  note,
}: {
  title: string;
  noun: string;
  counts: Counts;
  bars: boolean;
  /** Venue and country: show the rows only when there are enough papers; otherwise just the coverage line. */
  listOnlyFromBars?: boolean;
  action?: React.ReactNode;
  note?: string;
}) {
  const showRows = counts.rows.length > 0 && (bars || !listOnlyFromBars);
  const max = Math.max(1, ...counts.rows.map((r) => r.count));
  return (
    <section aria-label={title}>
      <div className="dss-item__head">
        <strong>{title}</strong>
        {action}
      </div>
      <p className="dss-small dss-muted m-0">
        {noun} known for {counts.known} of {counts.total}
      </p>
      {note ? <p className="dss-small dss-muted m-0">{note}</p> : null}
      {showRows ? (
        bars ? (
          <ul className="m-0 mt-xs list-none p-0">
            {counts.rows.map((r) => (
              <li key={r.label} className="dss-small flex items-center gap-sm">
                <span className="w-1/3 shrink-0 truncate" title={r.label}>
                  {r.label}
                </span>
                <span className="flex-1" aria-hidden="true">
                  <span
                    className="h-3 block rounded bg-[var(--dss-citation)]"
                    style={{ width: `${(r.count / max) * 100}%` }}
                  />
                </span>
                <span className="w-8 text-right">{r.count}</span>
              </li>
            ))}
          </ul>
        ) : (
          <ul className="dss-small m-0 mt-xs pl-lg">
            {counts.rows.map((r) => (
              <li key={r.label}>
                {r.label}: {r.count}
              </li>
            ))}
          </ul>
        )
      ) : null}
    </section>
  );
}

interface Selected {
  sourceId: string;
  key: QualityKey;
}

function QualityTable({ papers, domainId }: { papers: AttachedPaper[]; domainId: string }) {
  const [sel, setSel] = useState<Selected | null>(null);
  const selPaper = sel ? papers.find((p) => p.source_id === sel.sourceId) : undefined;
  const selItem = sel && selPaper ? selPaper.quality?.[sel.key] : undefined;
  return (
    <section aria-label="Reporting completeness">
      <strong>Reporting completeness</strong>
      <Table caption="Reporting completeness by paper">
        <thead>
          <tr>
            <th scope="col">Paper</th>
            {QUALITY_KEYS.map((k) => (
              <th key={k} scope="col">
                {QUALITY_LABELS[k]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {papers.map((p) => (
            <tr key={p.source_id}>
              <th scope="row">{p.title ?? p.source_id}</th>
              {QUALITY_KEYS.map((k) => {
                const item = p.quality?.[k];
                if (!p.quality || !item)
                  return (
                    <td key={k}>
                      <Dash />
                    </td>
                  );
                const active = sel?.sourceId === p.source_id && sel.key === k;
                return (
                  <td key={k}>
                    <button
                      type="button"
                      className={clsx('dss-ref-title', active && 'dss-reference--active')}
                      aria-expanded={active}
                      aria-label={`${QUALITY_LABELS[k]}: ${GRADE_WORDS[item.grade]} (${p.title ?? p.source_id})`}
                      onClick={() => setSel(active ? null : { sourceId: p.source_id, key: k })}
                    >
                      <Pill tone={GRADE_TONE[item.grade]}>{GRADE_TEXT[item.grade]}</Pill>
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </Table>
      {sel && selPaper && selItem ? (
        <div aria-live="polite">
          <p className="dss-small m-0 mt-sm">
            <strong>{QUALITY_LABELS[sel.key]}</strong> for {selPaper.title ?? selPaper.source_id}: passages behind this
            grade
          </p>
          {selItem.passages.length ? (
            selItem.passages.map((id) => <GradePassage key={id} domainId={domainId} evidenceId={id} />)
          ) : (
            <p className="dss-small dss-muted m-0">No passages are recorded for this grade.</p>
          )}
        </div>
      ) : null}
      <p className="dss-small dss-muted mt-sm">
        This checklist grades how completely a paper reports and whether its method fits its aim. It does not say
        whether the findings are true.
      </p>
    </section>
  );
}

function GradePassage({ domainId, evidenceId }: { domainId: string; evidenceId: string }) {
  const q = usePassage(domainId, evidenceId);
  if (q.isPending) return <Skeleton lines={2} className="mt-sm" />;
  if (q.isError)
    return q.error instanceof ApiError && q.error.status === 404 ? (
      <div className="dss-passage dss-muted">passage no longer available</div>
    ) : (
      <ErrorMessage error={q.error} scope="inline" className="mt-sm" />
    );
  return <div className="dss-passage">{q.data.passage}</div>;
}
