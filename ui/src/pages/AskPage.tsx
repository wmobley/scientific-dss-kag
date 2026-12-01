import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useOutletContext } from 'react-router-dom';

import { PageTitle } from '@/components/common/PageTitle';
import { CitedNote, CitedText, EvidenceProvider } from '@/components/evidence/CitedText';
import { ReferenceList } from '@/components/evidence/ReferenceList';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { TextArea } from '@/components/ui/Field';
import { ErrorMessage } from '@/components/ui/Message';
import { Pill } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import type { AskMode, Citation } from '@/lib/api-types';
import { Numbering } from '@/lib/citations';
import { loadDraft, saveDraft } from '@/lib/drafts';
import { useAsk, type AskedQuestion } from '@/lib/queries/ask';

import type { DomainOutlet } from './DomainLayout';

export function AskPage() {
  const { domain } = useOutletContext<DomainOutlet>();
  const scope = `ask:${domain.id}`;
  const [query, setQuery] = useState(() => loadDraft(scope));
  const [mode, setMode] = useState<AskMode>('plain');
  const [history, setHistory] = useState<AskedQuestion[]>([]);
  const [shown, setShown] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ask = useAsk(domain.id);
  const answerRef = useRef<HTMLDivElement>(null);

  useEffect(() => saveDraft(scope, query), [scope, query]);

  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    const q = query.trim();
    if (q.length < 3) {
      setError('Write at least three characters.');
      return;
    }
    setError(null);
    try {
      const response = await ask.mutateAsync({ query: q, mode });
      const item: AskedQuestion = { id: `${Date.now()}`, query: q, mode, askedAt: Date.now(), response };
      setHistory((h) => [item, ...h]);
      setShown(item.id);
      setQuery('');
      window.setTimeout(() => answerRef.current?.focus(), 0);
    } catch {
      // the error is rendered from ask.error below
    }
  };

  const current = history.find((h) => h.id === shown) ?? history[0] ?? null;
  const compact = history.length > 0;

  return (
    <>
      <PageTitle
        text="Ask"
        lede="Answers cite passages from this domain's papers. Click a citation to read the passage."
      />
      <Card>
        <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-md">
          <TextArea
            label="Your question"
            rows={compact ? 2 : 3}
            maxLength={2000}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            error={error}
            placeholder="Ask a question about this domain's literature"
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') void submit(e);
            }}
          />
          <div className="dss-actions dss-actions--split">
            <fieldset className="dss-actions m-0 border-0 p-0">
              <legend className="dss-visually-hidden">Search mode</legend>
              <label className="dss-radio">
                <input
                  type="radio"
                  name="mode"
                  value="plain"
                  checked={mode === 'plain'}
                  onChange={() => setMode('plain')}
                />{' '}
                Plain
              </label>
              <label className="dss-radio">
                <input
                  type="radio"
                  name="mode"
                  value="in_depth"
                  checked={mode === 'in_depth'}
                  onChange={() => setMode('in_depth')}
                />{' '}
                In depth <Pill tone="outline">experimental</Pill>
              </label>
            </fieldset>
            <Button type="submit" variant="primary" busy={ask.isPending}>
              Ask
            </Button>
          </div>
        </form>
      </Card>

      {ask.isPending ? (
        <section aria-live="polite" aria-busy="true">
          <p className="dss-muted mb-sm">
            {mode === 'in_depth' ? 'Searching in depth; this can take a minute…' : 'Searching…'}
          </p>
          <Skeleton lines={5} />
        </section>
      ) : null}
      {ask.isError && !ask.isPending ? <ErrorMessage error={ask.error} /> : null}

      {current && !ask.isPending ? (
        <div ref={answerRef} tabIndex={-1} aria-live="polite">
          <AnswerView domainId={domain.id} item={current} />
        </div>
      ) : null}

      {history.length > 1 ? (
        <section aria-label="Earlier questions">
          <h2 className="dss-group-title">Earlier questions this session</h2>
          <ul className="m-0 list-none p-0">
            {history.map((h) => (
              <li key={h.id} className="dss-item">
                <button
                  type="button"
                  className="dss-ref-title"
                  aria-current={h.id === current?.id ? 'true' : undefined}
                  onClick={() => setShown(h.id)}
                >
                  {h.query}
                </button>{' '}
                <span className="dss-small dss-muted">{h.mode === 'in_depth' ? 'in depth' : 'plain'}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

function AnswerView({ domainId, item }: { domainId: string; item: AskedQuestion }) {
  const { response } = item;
  const a = response.answer;
  const citations = useMemo(
    () => Object.fromEntries(response.citations.map((c) => [c.id, c])) as Record<string, Citation>,
    [response.citations],
  );
  const numbering = useMemo(() => new Numbering(), []);
  const [activeId, setActiveId] = useState<string | null>(null);
  const papers = new Set(response.citations.map((c) => c.source_id ?? c.id)).size;

  return (
    <EvidenceProvider value={{ citations, numbering, activeId, setActiveId }}>
      <article className="dss-reading-grid">
        <div>
          <h2 className="dss-item__text">{item.query}</h2>
          <p className="dss-small dss-muted mt-xs">
            {response.citations.length} passages from {papers} {papers === 1 ? 'paper' : 'papers'} ·{' '}
            {response.mode === 'in_depth' ? 'in-depth' : 'plain'} search
          </p>
          <div className="dss-prose dss-reading mt-md">
            {a.status === 'answered' && a.text ? (
              <CitedText text={a.text} />
            ) : a.status === 'answered' ? (
              (a.claims ?? []).map((c, i) => (
                <CitedText key={i} text={`${c.text} ${c.evidence_ids.map((id) => `[${id}]`).join('')}`} />
              ))
            ) : (
              <p className="dss-muted">
                {a.status === 'abstained'
                  ? 'The evidence found does not support an answer.'
                  : `No answer (${a.failure?.code ?? a.status}).`}
              </p>
            )}
          </div>
          <div className="mt-md flex flex-col gap-sm">
            <CitedNote label="Not covered by the evidence:" items={a.gaps ?? []} />
            <CitedNote label="Uncertainties:" items={a.uncertainties ?? []} />
            {response.experimental ? (
              <p className="dss-note">
                In-depth mode is experimental: its gain over plain search is not yet confirmed on this service.
              </p>
            ) : null}
          </div>
        </div>
        <aside>
          <ReferenceList domainId={domainId} />
        </aside>
      </article>
    </EvidenceProvider>
  );
}
