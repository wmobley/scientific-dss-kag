import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate, useOutletContext } from 'react-router-dom';

import { EmptyState } from '@/components/common/EmptyState';
import { HumanDate } from '@/components/common/HumanDate';
import { PageTitle } from '@/components/common/PageTitle';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Disclosure } from '@/components/ui/Disclosure';
import { SelectField, TextArea } from '@/components/ui/Field';
import { ErrorMessage } from '@/components/ui/Message';
import { Pill, Tag, type Tone } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import type { ExplorationSummary } from '@/lib/api-types';
import { loadDraft, saveDraft } from '@/lib/drafts';
import { useExplorations, useStartExploration } from '@/lib/queries/explorations';

import type { DomainOutlet } from './DomainLayout';

export const PAPERS_KEY = 'dss.explore.papers';

export function papersPerPart(): number {
  try {
    return Number(window.sessionStorage.getItem(PAPERS_KEY)) || 5;
  } catch {
    return 5;
  }
}

const STATUS_TONE: Record<string, Tone> = {
  new: 'draft',
  planned: 'queued',
  answering: 'running',
  answered: 'done',
  done: 'done',
};

export default function ExplorePage() {
  const { domain } = useOutletContext<DomainOutlet>();
  const navigate = useNavigate();
  const scope = `explore:${domain.id}`;
  const [question, setQuestion] = useState(() => loadDraft(scope));
  const [papers, setPapers] = useState(() => String(papersPerPart()));
  const [error, setError] = useState<string | null>(null);
  const list = useExplorations(domain.id);
  const start = useStartExploration(domain.id);

  useEffect(() => saveDraft(scope, question), [scope, question]);
  useEffect(() => {
    try {
      window.sessionStorage.setItem(PAPERS_KEY, papers);
    } catch {
      // fine
    }
  }, [papers]);

  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    const q = question.trim();
    if (q.length < 3) {
      setError('Write at least three characters.');
      return;
    }
    setError(null);
    try {
      const x = await start.mutateAsync(q);
      setQuestion('');
      navigate(`/domains/${encodeURIComponent(domain.id)}/explore/${encodeURIComponent(x.id)}?attach=1`);
    } catch {
      // shown below
    }
  };

  return (
    <>
      <PageTitle
        text="Explore a research question"
        lede="A broad question is broken into parts you can edit. Each part shows the papers whose notes match it and gets its own cited answer."
      />
      <Card>
        <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-md">
          <TextArea
            label="Your research question"
            rows={3}
            maxLength={1000}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            error={error}
            placeholder="For example: what kinds of methods are used, and how are they validated?"
          />
          <Disclosure summary="Advanced" size="small">
            <SelectField
              label="Papers shown per part"
              value={papers}
              onChange={(e) => setPapers(e.target.value)}
              className="max-w-[200px]"
            >
              <option value="5">5</option>
              <option value="10">10</option>
              <option value="15">15</option>
            </SelectField>
          </Disclosure>
          <div className="dss-actions">
            <Button type="submit" variant="primary" busy={start.isPending}>
              Break it down
            </Button>
            {start.isPending ? (
              <span className="dss-small dss-muted">One model call; this takes a few seconds.</span>
            ) : null}
          </div>
        </form>
        {start.isError ? <ErrorMessage error={start.error} /> : null}
      </Card>

      <section aria-labelledby="saved">
        <h2 id="saved" className="dss-group-title">
          Saved explorations
        </h2>
        {list.isPending ? <Skeleton lines={3} /> : null}
        {list.isError ? <ErrorMessage error={list.error} /> : null}
        {list.data && list.data.length === 0 ? (
          <EmptyState>
            No explorations yet. Ask a research question above to start one; every member of the project can open it
            afterwards.
          </EmptyState>
        ) : null}
        {list.data && list.data.length > 0 ? (
          <ul className="m-0 list-none p-0">
            {list.data.map((x) => (
              <ExplorationRow key={x.id} domainId={domain.id} x={x} />
            ))}
          </ul>
        ) : null}
      </section>
    </>
  );
}

function ExplorationRow({ domainId, x }: { domainId: string; x: ExplorationSummary }) {
  return (
    <li className="dss-item">
      <div className="dss-item__head">
        <Link
          to={`/domains/${encodeURIComponent(domainId)}/explore/${encodeURIComponent(x.id)}`}
          className="dss-item__text"
        >
          {x.question}
        </Link>
      </div>
      <div className="dss-item__head dss-small dss-muted">
        <Pill tone={STATUS_TONE[x.status] ?? 'neutral'}>{x.status}</Pill>
        <span>{x.created_by}</span>
        <HumanDate iso={x.created_at} />
        {x.axis ? <span>broken down by {x.axis}</span> : null}
        {x.promoted_question_id ? <Tag>in review questions</Tag> : null}
      </div>
    </li>
  );
}
