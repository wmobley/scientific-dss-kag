import * as Accordion from '@radix-ui/react-accordion';
import clsx from 'clsx';
import { ChevronRight } from 'lucide-react';
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useOutletContext, useParams, useSearchParams } from 'react-router-dom';

import { ConfirmButton } from '@/components/common/ConfirmButton';
import { PageTitle } from '@/components/common/PageTitle';
import { CitedText, EvidenceProvider } from '@/components/evidence/CitedText';
import { PaperOverview } from '@/components/evidence/PaperOverview';
import { ReferenceList } from '@/components/evidence/ReferenceList';
import { Button } from '@/components/ui/Button';
import { Disclosure } from '@/components/ui/Disclosure';
import { TextArea, TextField } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { Pill, Tag, type Tone } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import type { Exploration, Part, PartInput, PartStatus } from '@/lib/api-types';
import { Numbering } from '@/lib/citations';
import {
  useAnswerParts,
  useAttachNotes,
  useDeleteExploration,
  useExpandPart,
  useExploration,
  useFollowUp,
  useInFlight,
  useOverview,
  usePromote,
  useRemovePaper,
  useSetParts,
} from '@/lib/queries/explorations';
import { useUnsavedGuard } from '@/lib/unsaved';

import type { DomainOutlet } from './DomainLayout';
import { papersPerPart } from './ExplorePage';

const STATUS: Record<PartStatus, { text: string; tone: Tone }> = {
  pending: { text: 'not answered', tone: 'neutral' },
  running: { text: 'answering…', tone: 'running' },
  answered: { text: 'answered', tone: 'done' },
  failed: { text: 'no answer', tone: 'failed' },
  stale: { text: 'question changed', tone: 'warning' },
};

const MAX_PARTS = 5;

export default function ExplorationPage() {
  const { domain } = useOutletContext<DomainOutlet>();
  const { eid } = useParams();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const query = useExploration(domain.id, eid);
  const inFlight = useInFlight(eid);
  const attach = useAttachNotes(domain.id);
  const answer = useAnswerParts(domain.id);
  const expand = useExpandPart(domain.id);
  const follow = useFollowUp(domain.id);
  const remove = useRemovePaper(domain.id);
  const setParts = useSetParts(domain.id);
  const overview = useOverview(domain.id);
  const promote = usePromote(domain.id);
  const del = useDeleteExploration(domain.id);
  const [editing, setEditing] = useState(false);
  const [open, setOpen] = useState<string[] | null>(null);
  const [notice, setNotice] = useState<unknown>(null);
  const attachedOnce = useRef(false);

  const x = query.data;
  const tops = useMemo(() => (x?.parts ?? []).filter((p) => p.kind === 'part'), [x]);
  const withFlight = (p: Part): Part =>
    inFlight.has(p.id) && p.status !== 'answered' ? { ...p, status: 'running' } : p;

  // Arriving from "Break it down": attach the matching papers to every part, one part at a time.
  const attachMutate = attach.mutateAsync;
  const wantsAttach = search.get('attach') === '1';
  useEffect(() => {
    if (!x || !eid || attachedOnce.current || !wantsAttach) return;
    attachedOnce.current = true;
    const next = new URLSearchParams(search);
    next.delete('attach');
    setSearch(next, { replace: true });
    const parts = x.parts.filter((p) => p.kind === 'part' && !p.attached.length);
    if (parts.length) attachMutate({ eid, parts, count: papersPerPart() }).catch(setNotice);
    // `search`/`setSearch` are read once here on purpose; the guard above makes this a one-shot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [x, eid, wantsAttach, attachMutate]);

  // Default open: the first part that is not answered, else the first part.
  const openIds = open ?? (tops.length ? [tops.find((p) => p.status !== 'answered')?.id ?? tops[0]!.id] : []);

  const citations = x?.citations ?? {};
  const numbering = useMemo(() => new Numbering(), [x?.id, x?.overview, x?.parts.map((p) => p.answer).join('|')]); // eslint-disable-line react-hooks/exhaustive-deps
  const [activeId, setActiveId] = useState<string | null>(null);

  if (query.isPending) return <Skeleton lines={6} />;
  if (query.isError || !x || !eid) return <ErrorMessage error={query.error ?? new Error('Not found')} />;

  const unanswered = tops.filter((p) => withFlight(p).status !== 'answered' && withFlight(p).status !== 'running');
  const answered = tops.filter((p) => p.status === 'answered');
  const busy = inFlight.size > 0 || attach.isPending || answer.isPending || overview.isPending;
  const act = <T,>(p: Promise<T>) => p.then(() => setNotice(null)).catch(setNotice);

  const primary = unanswered.length ? (
    <Button
      variant="primary"
      busy={answer.isPending}
      onClick={() => void act(answer.mutateAsync({ eid, partIds: unanswered.map((p) => p.id) }))}
    >
      {unanswered.length === tops.length
        ? 'Answer all parts'
        : `Answer ${unanswered.length} remaining ${unanswered.length === 1 ? 'part' : 'parts'}`}
    </Button>
  ) : answered.length ? (
    <Button variant="primary" busy={overview.isPending} onClick={() => void act(overview.mutateAsync(eid))}>
      {x.overview ? 'Rewrite overview' : 'Write an overview'}
    </Button>
  ) : null;

  return (
    <EvidenceProvider value={{ citations, numbering, activeId, setActiveId }}>
      <PageTitle
        text={x.question}
        lede={
          <span className="dss-item__head">
            <span>{x.axis ? `Broken down by: ${x.axis}` : 'Not broken down yet'}</span>
            <span>·</span>
            <span>
              {answered.length} of {tops.length} parts answered
            </span>
            {x.promoted_question_id ? <Tag title={x.promoted_question_id}>in review questions</Tag> : null}
          </span>
        }
        actions={
          <>
            {primary}
            <Button onClick={() => setEditing(true)} disabled={busy}>
              Edit breakdown
            </Button>
            {x.promoted_question_id ? null : (
              <Button
                busy={promote.isPending}
                onClick={() =>
                  void act(
                    promote.mutateAsync(eid).then((out) =>
                      toast({
                        type: 'success',
                        title: 'Added to the review questions',
                        description: `It is reviewed like any other question (${out.question_id}).`,
                      }),
                    ),
                  )
                }
              >
                Add to review questions
              </Button>
            )}
            {x.can_delete ? (
              <ConfirmButton
                className="ml-lg"
                message="Delete this exploration for everyone in the project?"
                onConfirm={() =>
                  void act(
                    del.mutateAsync(eid).then(() => navigate(`/domains/${encodeURIComponent(domain.id)}/explore`)),
                  )
                }
                busy={del.isPending}
              >
                Delete
              </ConfirmButton>
            ) : null}
          </>
        }
      />
      <p className="dss-small">
        <Link to={`/domains/${encodeURIComponent(domain.id)}/explore`}>← All explorations</Link>
      </p>

      {notice ? <ErrorMessage error={notice} /> : null}

      {editing ? (
        <BreakdownEditor
          parts={tops}
          busy={setParts.isPending}
          onCancel={() => setEditing(false)}
          onSave={(parts) =>
            void act(
              setParts.mutateAsync({ eid, parts }).then((saved) => {
                setEditing(false);
                const fresh = saved.parts.filter((p) => p.kind === 'part' && !p.attached.length);
                if (fresh.length) return attach.mutateAsync({ eid, parts: fresh, count: papersPerPart() });
              }),
            )
          }
        />
      ) : (
        <div className="dss-reading-grid">
          <div className="flex flex-col gap-lg">
            {x.overview ? (
              <section className="dss-overview" aria-labelledby="overview">
                <h2 id="overview" className="mb-sm text-[length:var(--global-font-size--large)]">
                  Overview
                </h2>
                <div className="dss-prose">
                  <CitedText text={x.overview} />
                </div>
                <p className="dss-small dss-muted mt-sm">
                  Written from the part answers below, which stay the main answer.
                </p>
              </section>
            ) : null}

            <PaperOverview papers={x.parts.flatMap((p) => p.attached)} domainId={domain.id} size="normal" />

            <nav className="dss-navigator" aria-label="Parts">
              {tops.map((p, i) => {
                const s = STATUS[withFlight(p).status];
                return (
                  <button
                    key={p.id}
                    type="button"
                    className="dss-chip"
                    onClick={() => {
                      setOpen((cur) => [...new Set([...(cur ?? openIds), p.id])]);
                      document.getElementById(`part-${p.id}`)?.scrollIntoView({ block: 'start', behavior: 'smooth' });
                    }}
                  >
                    <span
                      className={clsx('dss-dot', `dss-dot--${s.tone === 'done' ? 'published' : 'draft'}`)}
                      aria-hidden="true"
                    />
                    {i + 1}. {p.label}
                  </button>
                );
              })}
              <span className="ml-auto flex gap-sm">
                <Button size="small" variant="link" onClick={() => setOpen(tops.map((p) => p.id))}>
                  Expand all
                </Button>
                <Button size="small" variant="link" onClick={() => setOpen([])}>
                  Collapse all
                </Button>
              </span>
            </nav>

            <Accordion.Root type="multiple" value={openIds} onValueChange={setOpen}>
              {tops.map((p) => (
                <PartItem
                  key={p.id}
                  domainId={domain.id}
                  x={x}
                  part={withFlight(p)}
                  allParts={x.parts.map(withFlight)}
                  onAnswer={(ids) => void act(answer.mutateAsync({ eid, partIds: ids }))}
                  onAttach={() => void act(attach.mutateAsync({ eid, parts: [p], count: papersPerPart() }))}
                  onExpand={() => void act(expand.mutateAsync({ eid, partId: p.id }))}
                  onFollowUp={(partId, q) => void act(follow.mutateAsync({ eid, partId, question: q }))}
                  onRemovePaper={(partId, sourceId) => void act(remove.mutateAsync({ eid, partId, sourceId }))}
                />
              ))}
            </Accordion.Root>
          </div>
          <aside>
            <ReferenceList domainId={domain.id} />
          </aside>
        </div>
      )}
    </EvidenceProvider>
  );
}

interface PartItemProps {
  domainId: string;
  x: Exploration;
  part: Part;
  allParts: Part[];
  onAnswer: (ids: string[]) => void;
  onAttach: () => void;
  onExpand: () => void;
  onFollowUp: (partId: string, question: string) => void;
  onRemovePaper: (partId: string, sourceId: string) => void;
}

function PartItem(props: PartItemProps) {
  const { part } = props;
  const s = STATUS[part.status];
  const preview = part.answer ? part.answer.replace(/\[[^\]]*\]/g, '').slice(0, 140) : part.question;
  return (
    <Accordion.Item value={part.id} className="dss-acc__item" id={`part-${part.id}`}>
      <Accordion.Header asChild>
        <h2 className="dss-acc__header">
          <Accordion.Trigger className="dss-acc__trigger">
            <ChevronRight className="dss-acc__chevron" aria-hidden="true" />
            <span className="dss-acc__label">{part.label}</span>
            <Pill tone={s.tone}>{s.text}</Pill>
            <span className="dss-acc__preview">{preview}</span>
          </Accordion.Trigger>
        </h2>
      </Accordion.Header>
      <Accordion.Content className="dss-acc__content">
        <PartBody {...props} />
      </Accordion.Content>
    </Accordion.Item>
  );
}

function PartBody({
  domainId,
  x,
  part,
  allParts,
  onAnswer,
  onAttach,
  onExpand,
  onFollowUp,
  onRemovePaper,
  compact = false,
}: PartItemProps & { compact?: boolean }) {
  const [asking, setAsking] = useState(false);
  const [q, setQ] = useState('');
  const children = allParts.filter((c) => c.parent_id === part.id);
  const subparts = children.filter((c) => c.kind === 'subpart');
  const followups = children.filter((c) => c.kind === 'followup');
  const running = part.status === 'running';

  const submitFollowUp = (ev: FormEvent) => {
    ev.preventDefault();
    if (q.trim().length >= 3) {
      onFollowUp(part.id, q.trim());
      setQ('');
      setAsking(false);
    }
  };

  return (
    <>
      <p className={clsx(compact ? 'dss-item__text text-[length:var(--global-font-size--medium)]' : 'dss-item__text')}>
        {part.question}
      </p>
      {part.answer ? (
        <div className="dss-prose dss-reading">
          <CitedText text={part.answer} />
        </div>
      ) : part.status === 'failed' ? (
        <p className="dss-muted">
          {part.failure === 'abstained'
            ? 'The papers found do not support an answer to this part.'
            : `No answer (${part.failure ?? 'failed'}).`}
        </p>
      ) : running ? (
        <Skeleton lines={3} />
      ) : null}

      {part.kind !== 'followup' ? (
        <>
          {part.attached.length ? (
            <>
              <PaperOverview papers={part.attached} domainId={domainId} />
              <Disclosure
                summary={`Papers whose notes match this part${part.status === 'answered' ? ` · ${part.attached.filter((a) => a.cited).length} cited by the answer` : ''}`}
                count={part.attached.length}
                size="small"
              >
                <ul className="m-0 list-none p-0">
                  {part.attached.map((a) => (
                    <li key={a.source_id} className="dss-item">
                      <div className="dss-item__head">
                        <strong>{a.title ?? a.source_id}</strong>
                        {a.year ? <span className="dss-muted">{a.year}</span> : null}
                        {a.cited === true ? (
                          <Pill tone="done">cited</Pill>
                        ) : a.cited === false ? (
                          <Pill tone="outline">not cited</Pill>
                        ) : null}
                        <Button
                          size="small"
                          variant="link"
                          onClick={() => onRemovePaper(part.id, a.source_id)}
                          title="Remove this paper from the part"
                        >
                          Remove
                        </Button>
                      </div>
                      {a.summary ? <p className="dss-muted">{a.summary}</p> : null}
                      {a.findings.length ? (
                        <ul className="dss-small m-0 pl-lg">
                          {a.findings.map((f) => (
                            <li key={f}>{f}</li>
                          ))}
                        </ul>
                      ) : null}
                    </li>
                  ))}
                </ul>
                <p className="dss-small dss-muted mt-sm">
                  Notes are model-written summaries of each paper, shown as a guide. Answers cite the papers' own
                  passages and search the whole domain.
                </p>
              </Disclosure>
            </>
          ) : part.kind === 'part' ? (
            <Button size="small" onClick={onAttach} disabled={running}>
              Show papers whose notes match
            </Button>
          ) : null}

          <div className="dss-actions">
            {!running ? (
              <Button size="small" onClick={() => onAnswer([part.id])}>
                {part.status === 'answered' ? 'Answer again' : 'Answer'}
              </Button>
            ) : null}
            {part.kind === 'part' && part.facets.length && !subparts.length ? (
              <Button size="small" onClick={onExpand} disabled={running}>
                Break down further ({part.facets.length})
              </Button>
            ) : null}
            {!asking ? (
              <Button size="small" variant="link" onClick={() => setAsking(true)}>
                Ask a follow-up
              </Button>
            ) : null}
          </div>
          {asking ? (
            <form onSubmit={submitFollowUp} className="dss-form-row">
              <TextField
                label="Follow-up about this part"
                maxLength={1000}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                autoFocus
              />
              <Button type="submit" size="small" variant="primary">
                Ask
              </Button>
              <Button type="button" size="small" variant="link" onClick={() => setAsking(false)}>
                Cancel
              </Button>
            </form>
          ) : null}

          {subparts.length ? (
            <Disclosure summary="Narrower questions" count={subparts.length} defaultOpen>
              <ol className="dss-tree">
                {subparts.map((c) => (
                  <li key={c.id} className="dss-item">
                    <div className="dss-item__head">
                      <span className="dss-small dss-muted">Narrower question</span>
                      <Pill tone={STATUS[c.status].tone}>{STATUS[c.status].text}</Pill>
                    </div>
                    <PartBody
                      domainId={domainId}
                      x={x}
                      part={c}
                      allParts={allParts}
                      onAnswer={onAnswer}
                      onAttach={onAttach}
                      onExpand={onExpand}
                      onFollowUp={onFollowUp}
                      onRemovePaper={onRemovePaper}
                      compact
                    />
                  </li>
                ))}
              </ol>
            </Disclosure>
          ) : null}
        </>
      ) : null}

      {followups.length ? (
        <Disclosure summary="Follow-ups" count={followups.length} defaultOpen>
          <ol className="dss-tree">
            {followups.map((c) => (
              <li key={c.id} className="dss-item">
                <div className="dss-item__head">
                  <span className="dss-small dss-muted">Follow-up</span>
                  <Pill tone={STATUS[c.status].tone}>{STATUS[c.status].text}</Pill>
                </div>
                <p className="dss-item__text text-[length:var(--global-font-size--medium)]">{c.question}</p>
                {c.answer ? (
                  <div className="dss-prose dss-reading">
                    <CitedText text={c.answer} />
                  </div>
                ) : c.status === 'running' ? (
                  <Skeleton lines={2} />
                ) : c.status === 'failed' ? (
                  <p className="dss-muted">No answer ({c.failure ?? 'failed'}).</p>
                ) : null}
              </li>
            ))}
          </ol>
        </Disclosure>
      ) : null}
    </>
  );
}

function BreakdownEditor({
  parts,
  busy,
  onSave,
  onCancel,
}: {
  parts: Part[];
  busy: boolean;
  onSave: (parts: PartInput[]) => void;
  onCancel: () => void;
}) {
  const [rows, setRows] = useState<(PartInput & { key: string })[]>(() =>
    parts.map((p) => ({ key: p.id, id: p.id, label: p.label, question: p.question, facets: p.facets })),
  );
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useUnsavedGuard(dirty);

  const update = (key: string, patch: Partial<PartInput>) => {
    setDirty(true);
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  };
  const save = (ev: FormEvent) => {
    ev.preventDefault();
    const out = rows
      .map((r) => ({
        ...(r.id ? { id: r.id } : {}),
        label: r.label.trim(),
        question: r.question.trim(),
        facets: r.facets
          .map((f) => f.trim())
          .filter((f) => f.length >= 3)
          .slice(0, 3),
      }))
      .filter((r) => r.question.length >= 3);
    if (!out.length || out.length > MAX_PARTS) {
      setError(`Keep between one and ${MAX_PARTS} parts, each with a question of at least three characters.`);
      return;
    }
    setDirty(false);
    onSave(out);
  };

  return (
    <form onSubmit={save} className="flex flex-col gap-md" aria-labelledby="edit-breakdown">
      <h2 id="edit-breakdown" className="text-[length:var(--global-font-size--large)]">
        Edit the breakdown
      </h2>
      <Message type="warning" scope="inline">
        Changing a part's question clears its answer, its papers and anything under it.
      </Message>
      {error ? <Message type="error">{error}</Message> : null}
      {rows.map((r, i) => (
        <fieldset key={r.key} className="c-card dss-card m-0 p-md">
          <legend className="dss-small dss-muted px-xs">Part {i + 1}</legend>
          <div className="flex flex-col gap-sm">
            <TextField
              label="Short label"
              maxLength={120}
              value={r.label}
              onChange={(e) => update(r.key, { label: e.target.value })}
            />
            <TextArea
              label="The part's question"
              rows={2}
              maxLength={1000}
              value={r.question}
              onChange={(e) => update(r.key, { question: e.target.value })}
            />
            <TextArea
              label="Narrower questions, one per line (up to 3)"
              rows={2}
              value={r.facets.join('\n')}
              onChange={(e) => update(r.key, { facets: e.target.value.split('\n') })}
            />
            <div>
              <Button
                size="small"
                variant="danger"
                onClick={() => {
                  setDirty(true);
                  setRows((rs) => rs.filter((q) => q.key !== r.key));
                }}
              >
                Remove part
              </Button>
            </div>
          </div>
        </fieldset>
      ))}
      <div className="dss-actions">
        <Button type="submit" variant="primary" busy={busy}>
          Save breakdown
        </Button>
        <Button
          onClick={() => {
            if (rows.length < MAX_PARTS) {
              setDirty(true);
              setRows((rs) => [...rs, { key: `new-${Date.now()}`, label: '', question: '', facets: [] }]);
            } else setError(`${MAX_PARTS} parts at most.`);
          }}
        >
          Add a part
        </Button>
        <Button
          variant="link"
          onClick={() => {
            if (!dirty || window.confirm('Discard your edits?')) {
              setDirty(false);
              onCancel();
            }
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}
