import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useOutletContext, useSearchParams } from 'react-router-dom';

import { EmptyState } from '@/components/common/EmptyState';
import { Ident } from '@/components/common/Ident';
import { PageTitle } from '@/components/common/PageTitle';
import { RequireRole } from '@/components/common/RequireRole';
import { Button } from '@/components/ui/Button';
import { Disclosure } from '@/components/ui/Disclosure';
import { TextArea, TextField } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { Pill, Tag, type Tone } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import type { Decision, Question, QuestionsResponse } from '@/lib/api-types';
import { useAuth } from '@/lib/auth/useAuth';
import { useAddQuestion, useQuestions, useReview, useSettle } from '@/lib/queries/review';
import { useUnsavedGuard } from '@/lib/unsaved';

import type { DomainOutlet } from './DomainLayout';
import { LabelCheck } from './LabelCheck';

const SET_LABELS: Record<string, string> = {
  research: 'Research questions',
  paragraphs: 'Paragraph questions',
  sentences: 'Sentence questions',
  human: 'Written by people',
};
const SET_ORDER = ['research', 'paragraphs', 'sentences', 'human'];
const STATUS_TONE: Record<string, Tone> = {
  accepted: 'done',
  pending: 'queued',
  rejected: 'outline',
  disagreement: 'warning',
};

export default function ReviewPage() {
  const { domain } = useOutletContext<DomainOutlet>();
  const [search, setSearch] = useSearchParams();
  const labels = search.get('section') === 'labels';
  const setSection = (labelsOn: boolean) => {
    const next = new URLSearchParams(search);
    if (labelsOn) next.set('section', 'labels');
    else next.delete('section');
    setSearch(next, { replace: true });
  };
  return (
    <RequireRole role={domain.role} needed="reviewer">
      <div className="dss-segmented" role="group" aria-label="Review section">
        <button type="button" aria-pressed={!labels} onClick={() => setSection(false)}>
          Questions
        </button>
        <button type="button" aria-pressed={labels} onClick={() => setSection(true)}>
          Labels to check
        </button>
      </div>
      {labels ? <LabelCheck domainId={domain.id} /> : <ReviewBody domainId={domain.id} projectId={domain.project_id} />}
    </RequireRole>
  );
}

function ReviewBody({ domainId, projectId }: { domainId: string; projectId: string }) {
  const [search, setSearch] = useSearchParams();
  const filter = search.get('set') ?? 'all';
  const mode = search.get('mode') === 'queue' ? 'queue' : 'list';
  const setParam = (k: string, v: string | null) => {
    const next = new URLSearchParams(search);
    if (v && v !== 'all' && v !== 'list') next.set(k, v);
    else next.delete(k);
    setSearch(next, { replace: true });
  };
  const q = useQuestions(domainId);
  const data = q.data;

  const { roots, byParent, counts, subCount } = useMemo(() => organise(data), [data]);
  const need = data?.required_reviewers ?? 2;
  const shown = roots.filter((r) => filter === 'all' || r.question_set === filter);

  return (
    <>
      <PageTitle
        text="Review questions"
        lede={
          need === 1
            ? 'A question enters the benchmark once a reviewer accepts it (or edits it). A rejection keeps it out.'
            : `A question enters the benchmark only when ${need} reviewers accept it. Your decisions are independent of the other reviewers'.`
        }
        actions={
          <div className="dss-segmented" role="group" aria-label="View">
            <button type="button" aria-pressed={mode === 'list'} onClick={() => setParam('mode', null)}>
              List
            </button>
            <button type="button" aria-pressed={mode === 'queue'} onClick={() => setParam('mode', 'queue')}>
              Review queue
            </button>
          </div>
        }
      />
      {q.isPending ? <Skeleton lines={6} /> : null}
      {q.isError ? <ErrorMessage error={q.error} /> : null}
      {data ? (
        <>
          <div className="dss-item__head">
            <Pill tone="done">{data.accepted} accepted</Pill>
            <Pill tone="queued">{data.pending.length} waiting</Pill>
            <Pill tone="outline">{data.rejected.length} rejected</Pill>
            <Pill tone={data.disagreements.length ? 'warning' : 'outline'}>
              {data.disagreements.length} {data.disagreements.length === 1 ? 'disagreement' : 'disagreements'}
            </Pill>
          </div>
          <div className="dss-segmented" role="group" aria-label="Question set">
            <button type="button" aria-pressed={filter === 'all'} onClick={() => setParam('set', null)}>
              All ({counts.all ?? 0})
            </button>
            {SET_ORDER.filter((s) => counts[s]).map((s) => (
              <button key={s} type="button" aria-pressed={filter === s} onClick={() => setParam('set', s)}>
                {SET_LABELS[s]} ({counts[s]}
                {s === 'research' && subCount ? ` + ${subCount} sub-questions` : ''})
              </button>
            ))}
          </div>
          {mode === 'queue' ? (
            <Queue domainId={domainId} projectId={projectId} questions={shown} byParent={byParent} need={need} />
          ) : shown.length === 0 ? (
            <EmptyState>
              No drafted questions in this set yet. Run "Check drafted questions" under Build to create them.
            </EmptyState>
          ) : (
            SET_ORDER.filter((s) => shown.some((r) => r.question_set === s)).map((s) => (
              <section key={s} aria-labelledby={`set-${s}`}>
                <h2 id={`set-${s}`} className="dss-group-title">
                  {SET_LABELS[s] ?? s}
                </h2>
                <div>
                  {shown
                    .filter((r) => r.question_set === s)
                    .map((r) => (
                      <QuestionItem
                        key={r.id}
                        domainId={domainId}
                        projectId={projectId}
                        q={r}
                        children={byParent[r.id] ?? []}
                        need={need}
                      />
                    ))}
                </div>
              </section>
            ))
          )}
          <Disclosure summary="Add a question written by a person" size="small">
            <AddQuestionForm domainId={domainId} />
          </Disclosure>
        </>
      ) : null}
    </>
  );
}

function organise(data: QuestionsResponse | undefined) {
  const byParent: Record<string, Question[]> = {};
  const roots: Question[] = [];
  for (const q of data?.questions ?? []) {
    const parent = q.case?.parent;
    if (parent) (byParent[parent] ??= []).push(q);
    else roots.push(q);
  }
  const counts: Record<string, number> = { all: roots.length };
  for (const r of roots) counts[r.question_set] = (counts[r.question_set] ?? 0) + 1;
  return { roots, byParent, counts, subCount: (data?.questions.length ?? 0) - roots.length };
}

function QuestionItem({
  domainId,
  projectId,
  q,
  children,
  need,
  compact = false,
}: {
  domainId: string;
  projectId: string;
  q: Question;
  children: Question[];
  need: number;
  compact?: boolean;
}) {
  const c = q.case ?? {};
  const edited = Boolean(q.agreed?.query && q.agreed.query !== c.query);
  const statusText = q.status === 'pending' ? `waiting (${q.reviews} of ${need})` : q.status;
  const linked = c.linked_questions ?? {};
  const para = linked.paragraph ?? [];
  const sent = linked.sentence ?? [];
  const done = children.filter((x) => x.status === 'accepted').length;

  return (
    <article className="dss-item" aria-labelledby={`q-${q.id}`}>
      <p
        id={`q-${q.id}`}
        className={compact ? 'dss-item__text text-[length:var(--global-font-size--medium)]' : 'dss-item__text'}
      >
        {edited ? q.agreed?.query : c.query}
        {edited ? (
          <Tag title={`Drafted as: ${c.query ?? ''}`} className="ml-sm">
            edited
          </Tag>
        ) : null}
      </p>
      <div className="dss-item__head dss-small">
        <Pill tone={STATUS_TONE[q.status] ?? 'neutral'}>{statusText}</Pill>
        {compact && c.kind ? (
          <span className="dss-muted">{c.kind}</span>
        ) : c.section ? (
          <span className="dss-muted">Section {c.section}</span>
        ) : (
          <Tag>{q.origin}</Tag>
        )}
        <Ident value={q.id} label="question" />
      </div>
      {q.question_set === 'research' ? (
        <>
          {!children.length ? (
            <p className="dss-small dss-muted">
              {para.length
                ? `No reference answer: scored against its ${para.length} linked paragraph questions.`
                : sent.length
                  ? `No reference answer: scored against its ${sent.length} linked sentence questions.`
                  : 'Nothing to score against yet: no paragraph or sentence questions come from this part of the review.'}
            </p>
          ) : null}
          <p className="dss-small dss-muted">
            Gold papers: {(c.expected_sources ?? []).length} in the corpus
            {c.cited_not_ingested ? ` · ${c.cited_not_ingested} cited works not ingested` : ''}
          </p>
          {para.length || sent.length ? (
            <Disclosure
              summary={children.length ? "Questions on the section's introduction" : 'Linked questions'}
              count={para.length + sent.length}
              size="small"
            >
              {para.length ? <LinkedList title="Paragraph" items={para} /> : null}
              {sent.length ? <LinkedList title="Sentence" items={sent} /> : null}
            </Disclosure>
          ) : null}
        </>
      ) : (
        <p className="dss-small dss-muted">Reference: {q.agreed?.rubric ?? c.rubric ?? '–'}</p>
      )}
      {q.check ? (
        <p className={q.check.supported === false ? 'dss-small text-danger-dark' : 'dss-small dss-muted'}>
          {q.check.supported === false ? 'Second model: no passage states this answer.' : 'Second model: supported.'}
        </p>
      ) : null}
      <DecisionRow domainId={domainId} projectId={projectId} q={q} />
      {children.length ? (
        <Disclosure summary={`Breakdown: ${children.length} sub-questions · ${done} accepted`} defaultOpen={false}>
          <ol className="dss-tree">
            {children.map((child) => (
              <li key={child.id}>
                <QuestionItem domainId={domainId} projectId={projectId} q={child} children={[]} need={need} compact />
              </li>
            ))}
          </ol>
        </Disclosure>
      ) : null}
    </article>
  );
}

function LinkedList({ title, items }: { title: string; items: { id: string; query: string }[] }) {
  return (
    <>
      <p className="dss-small mt-sm font-medium">{title}</p>
      <ul className="dss-small m-0 pl-lg">
        {items.map((x) => (
          <li key={x.id}>
            {x.query} <Ident value={x.id} label="question" />
          </li>
        ))}
      </ul>
    </>
  );
}

function DecisionRow({
  domainId,
  projectId,
  q,
  onDecided,
}: {
  domainId: string;
  projectId: string;
  q: Question;
  onDecided?: () => void;
}) {
  const review = useReview(domainId);
  const settle = useSettle(domainId);
  const toast = useToast();
  const { isAdminOf } = useAuth();
  const [editing, setEditing] = useState(false);

  const decide = (decision: Decision, editedCase?: Record<string, unknown>) => {
    const before = q.my_decision;
    review.mutate(
      { questionId: q.id, decision, editedCase },
      {
        onSuccess: () => {
          toast({
            type: 'success',
            title: decision === 'reject' ? 'Rejected' : decision === 'edit' ? 'Saved and accepted' : 'Accepted',
            description: q.case?.query?.slice(0, 80),
            action:
              before && before !== decision && before !== 'edit'
                ? { label: 'Undo', onClick: () => review.mutate({ questionId: q.id, decision: before }) }
                : undefined,
          });
          onDecided?.();
        },
        onError: (error) => toast({ type: 'error', title: 'Decision not saved', description: error.message }),
      },
    );
  };

  return (
    <>
      <div className="dss-actions">
        <span className="dss-small dss-muted">Your decision: {q.my_decision ?? 'none'}</span>
        <Button
          size="small"
          variant={q.my_decision === 'accept' ? 'primary' : 'secondary'}
          onClick={() => decide('accept')}
          busy={review.isPending}
        >
          Accept
        </Button>
        <Button size="small" onClick={() => setEditing((e) => !e)}>
          Edit
        </Button>
        <Button size="small" variant="danger" onClick={() => decide('reject')} busy={review.isPending}>
          Reject
        </Button>
        {q.status === 'disagreement' && isAdminOf(projectId) ? (
          <>
            <span className="dss-small dss-muted">Settle:</span>
            <Button
              size="small"
              onClick={() => settle.mutate({ questionId: q.id, decision: 'accept' })}
              busy={settle.isPending}
            >
              Accept
            </Button>
            <Button
              size="small"
              variant="danger"
              onClick={() => settle.mutate({ questionId: q.id, decision: 'reject' })}
              busy={settle.isPending}
            >
              Reject
            </Button>
          </>
        ) : null}
      </div>
      {settle.isError ? <ErrorMessage error={settle.error} scope="inline" /> : null}
      {editing ? (
        <Editor
          q={q}
          onCancel={() => setEditing(false)}
          onSave={(edited) => {
            setEditing(false);
            decide('edit', edited);
          }}
        />
      ) : null}
    </>
  );
}

function Editor({
  q,
  onSave,
  onCancel,
}: {
  q: Question;
  onSave: (edited: Record<string, unknown>) => void;
  onCancel: () => void;
}) {
  const c = q.case ?? {};
  const [query, setQuery] = useState(c.query ?? '');
  const [rubric, setRubric] = useState(c.rubric ?? '');
  const dirty = query !== (c.query ?? '') || rubric !== (c.rubric ?? '');
  useUnsavedGuard(dirty);
  const research = q.question_set === 'research';
  return (
    <form
      className="c-card dss-card p-md"
      onSubmit={(ev: FormEvent) => {
        ev.preventDefault();
        if (!query.trim()) return;
        const edited: Record<string, unknown> = { query: query.trim() };
        if (!research) edited.rubric = rubric.trim();
        onSave(edited);
      }}
    >
      <div className="flex flex-col gap-sm">
        <TextArea label="Question" rows={2} value={query} onChange={(e) => setQuery(e.target.value)} autoFocus />
        {research ? null : (
          <TextArea label="Reference answer" rows={3} value={rubric} onChange={(e) => setRubric(e.target.value)} />
        )}
        <div className="dss-actions">
          <Button type="submit" size="small" variant="primary">
            Save and accept
          </Button>
          <Button
            size="small"
            variant="link"
            onClick={() => {
              if (!dirty || window.confirm('Discard your edits?')) onCancel();
            }}
          >
            Cancel
          </Button>
        </div>
      </div>
    </form>
  );
}

/** One undecided question at a time, with progress and A / E / R keys. */
function Queue({
  domainId,
  projectId,
  questions,
  byParent,
  need,
}: {
  domainId: string;
  projectId: string;
  questions: Question[];
  byParent: Record<string, Question[]>;
  need: number;
}) {
  const all = useMemo(() => questions.flatMap((r) => [r, ...(byParent[r.id] ?? [])]), [questions, byParent]);
  const undecided = all.filter((x) => !x.my_decision);
  const [index, setIndex] = useState(0);
  const current = undecided[Math.min(index, Math.max(undecided.length - 1, 0))];

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!current || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
      const button = (label: string) => document.querySelector<HTMLButtonElement>(`[data-queue-action="${label}"]`);
      if (e.key === 'a' || e.key === 'A') button('accept')?.click();
      if (e.key === 'r' || e.key === 'R') button('reject')?.click();
      if (e.key === 'e' || e.key === 'E') button('edit')?.click();
      if (e.key === 'ArrowRight') setIndex((i) => Math.min(i + 1, undecided.length - 1));
      if (e.key === 'ArrowLeft') setIndex((i) => Math.max(i - 1, 0));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [current, undecided.length]);

  if (!current) {
    return (
      <Message type="success">
        Every question in this set has your decision. {all.length - undecided.length} of {all.length} decided.
      </Message>
    );
  }
  return (
    <section aria-label="Review queue" className="flex flex-col gap-md">
      <div className="dss-item__head">
        <strong>
          {all.length - undecided.length + 1} of {all.length}
        </strong>
        <span className="dss-small dss-muted">
          {undecided.length} still undecided · keys: A accept, E edit, R reject, ← → skip
        </span>
        <span className="ml-auto flex gap-sm">
          <Button size="small" onClick={() => setIndex((i) => Math.max(i - 1, 0))} disabled={index === 0}>
            Previous
          </Button>
          <Button
            size="small"
            onClick={() => setIndex((i) => Math.min(i + 1, undecided.length - 1))}
            disabled={index >= undecided.length - 1}
          >
            Skip
          </Button>
        </span>
      </div>
      <div className="c-card dss-card p-lg">
        <QueueItem domainId={domainId} projectId={projectId} q={current} need={need} />
      </div>
    </section>
  );
}

function QueueItem({
  domainId,
  projectId,
  q,
  need,
}: {
  domainId: string;
  projectId: string;
  q: Question;
  need: number;
}) {
  // The same item, with data attributes on its buttons for the keys.
  useEffect(() => {
    const buttons = document.querySelectorAll<HTMLButtonElement>('[aria-label="Review queue"] .dss-actions > button');
    const labels = ['accept', 'edit', 'reject'];
    buttons.forEach((b, i) => {
      if (labels[i]) b.dataset.queueAction = labels[i];
    });
  });
  return <QuestionItem domainId={domainId} projectId={projectId} q={q} children={[]} need={need} />;
}

function AddQuestionForm({ domainId }: { domainId: string }) {
  const add = useAddQuestion(domainId);
  const toast = useToast();
  const [id, setId] = useState('');
  const [query, setQuery] = useState('');
  const [rubric, setRubric] = useState('');
  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    add.mutate(
      { id: id.trim(), query: query.trim(), rubric: rubric.trim(), expected_sources: [] },
      {
        onSuccess: () => {
          toast({
            type: 'success',
            title: 'Question added',
            description: 'It needs a reviewer like any other question.',
          });
          setId('');
          setQuery('');
          setRubric('');
        },
      },
    );
  };
  return (
    <form onSubmit={submit} className="flex flex-col gap-sm">
      <TextField
        label="Short id (letters, digits, . _ -)"
        value={id}
        onChange={(e) => setId(e.target.value)}
        pattern="[A-Za-z0-9_.-]{1,80}"
        required
      />
      <TextArea
        label="Question"
        rows={2}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        minLength={3}
        required
      />
      <TextArea
        label="Reference answer"
        rows={3}
        value={rubric}
        onChange={(e) => setRubric(e.target.value)}
        minLength={3}
        required
      />
      {add.isError ? <ErrorMessage error={add.error} scope="inline" /> : null}
      <div>
        <Button type="submit" size="small" variant="primary" busy={add.isPending}>
          Add question
        </Button>
      </div>
    </form>
  );
}
