import { useState } from 'react';

import { EmptyState } from '@/components/common/EmptyState';
import { Button } from '@/components/ui/Button';
import { Disclosure } from '@/components/ui/Disclosure';
import { SelectField, TextField } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { Pill, type Tone } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import { Term } from '@/components/ui/Tooltip';
import { ApiError } from '@/lib/api';
import type { Agreement, LabelCheckView, LabelPaper, LabelReport } from '@/lib/api-types';
import { useDrawLabelSample, useLabelCheck, useReviewLabel, useSettleLabel, useShowLabels } from '@/lib/queries/labels';

type Filter = 'all' | 'mine' | 'settle' | 'agreed';
const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'mine', label: 'To review by me' },
  { id: 'settle', label: 'Needs settling' },
  { id: 'agreed', label: 'Labelled' },
];
/** The select's value for "Can't tell", which the service stores as no value. */
const CANT_TELL = '__cant_tell__';

function matches(p: LabelPaper, filter: Filter) {
  if (filter === 'mine') return p.can_review && !p.reviewed_by_me;
  if (filter === 'settle') return Boolean(p.needs_settle);
  if (filter === 'agreed') return p.revealed && (p.agreed != null || p.settled != null);
  return true;
}

const toValue = (choice: string) => (choice === CANT_TELL ? null : choice);
const toChoice = (value: string | null | undefined, saved: boolean) => (saved ? (value ?? CANT_TELL) : '');

/** The "Labels to check" section of the Review page: spot-check the model's study-design labels. */
export function LabelCheck({ domainId }: { domainId: string }) {
  const q = useLabelCheck(domainId);
  const [filter, setFilter] = useState<Filter>('all');
  const view = q.data;
  const name = (v: string | null | undefined) => (v == null ? "Can't tell" : (view?.labels[v] ?? v));

  return (
    <section aria-labelledby="labels-title" className="flex flex-col gap-md">
      <h2 id="labels-title" className="dss-group-title">
        Study design labels
      </h2>
      <p className="dss-muted">
        Check the model's study-design labels before they are shown in Explore.{' '}
        {(view?.reviewers_required ?? 1) === 1
          ? "One reviewer labels each paper without seeing the model's label."
          : "Two people label each paper without seeing the model's label or each other's."}
      </p>
      {q.isPending ? <Skeleton lines={4} /> : null}
      {q.isError ? <ErrorMessage error={q.error} /> : null}
      {view ? (
        <>
          <SamplePanel domainId={domainId} view={view} />
          {view.sample ? (
            <>
              <ReportPanel domainId={domainId} view={view} />
              <div className="dss-segmented" role="group" aria-label="Papers">
                {FILTERS.map((f) => (
                  <button key={f.id} type="button" aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>
                    {f.label} ({view.papers.filter((p) => matches(p, f.id)).length})
                  </button>
                ))}
              </div>
              {view.papers.filter((p) => matches(p, filter)).length === 0 ? (
                <EmptyState>No papers in this view.</EmptyState>
              ) : (
                <div>
                  {view.papers
                    .filter((p) => matches(p, filter))
                    .map((p) => (
                      <PaperRow key={p.source_id} domainId={domainId} view={view} paper={p} name={name} />
                    ))}
                </div>
              )}
            </>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

function SamplePanel({ domainId, view }: { domainId: string; view: LabelCheckView }) {
  const draw = useDrawLabelSample(domainId);
  const redraw = () => {
    if (window.confirm('Drawing again clears every review made so far. Continue?')) draw.mutate(true);
  };
  const exists = draw.error instanceof ApiError && draw.error.code === 'sample_exists';
  return (
    <>
      {view.stale ? (
        <Message type="warning">
          The labels were re-drafted since this sample was drawn.{' '}
          <Button size="small" onClick={redraw} busy={draw.isPending}>
            Draw again
          </Button>
        </Message>
      ) : null}
      {view.sample ? (
        <p className="dss-small dss-muted">
          {view.sample.size} papers drawn by {view.sample.drawn_by} from {view.drafted} with a drafted label.
        </p>
      ) : (
        <div className="dss-actions">
          <span className="dss-small">
            {view.drafted === 0
              ? 'Nothing is drafted yet, so there is nothing to check.'
              : `${view.drafted} papers have a drafted label.`}
          </span>
          <Button variant="primary" onClick={() => draw.mutate(false)} busy={draw.isPending} disabled={!view.drafted}>
            Draw a sample
          </Button>
        </div>
      )}
      {draw.isError ? (
        <>
          <ErrorMessage error={draw.error} scope="inline" />
          {exists ? (
            <div>
              <Button size="small" onClick={redraw} busy={draw.isPending}>
                Draw again
              </Button>
            </div>
          ) : null}
        </>
      ) : null}
    </>
  );
}

const pct = (x: number | null | undefined) => (x == null ? null : `${Math.round(x * 100)}%`);

function AgreementRow({ title, a }: { title: string; a: Agreement }) {
  const [lo, hi] = a.agree_95;
  return (
    <tr>
      <th scope="row">{title}</th>
      <td>{pct(a.agree) ?? 'not enough yet'}</td>
      <td>{lo != null && hi != null ? `${pct(lo)} to ${pct(hi)}` : '–'}</td>
      <td>{a.ac1 == null ? '–' : a.ac1.toFixed(2)}</td>
      <td>{a.n}</td>
    </tr>
  );
}

function ReportPanel({ domainId, view }: { domainId: string; view: LabelCheckView }) {
  const show = useShowLabels(domainId);
  const report: LabelReport | null = view.report;
  if (!report) return null;
  const status: { text: string; tone: Tone } = report.passed
    ? { text: 'Passed', tone: 'done' }
    : report.complete
      ? { text: 'Not yet', tone: 'warning' }
      : { text: 'In progress', tone: 'queued' };
  const markText = pct(report.pass_mark) ?? '80%';
  return (
    <section aria-label="Agreement report" className="c-card dss-card flex flex-col gap-sm p-md">
      <div className="dss-item__head">
        <strong>
          {report.agreed} of {report.papers} papers agreed · {report.reviewed} reviewed
          {(report.reviewers_required ?? 1) === 2 ? ' by two people' : ''}
        </strong>
        <Pill tone={status.tone}>{status.text}</Pill>
      </div>
      <table className="dss-small">
        <thead>
          <tr>
            <th scope="col">Compared</th>
            <th scope="col">Agree</th>
            <th scope="col">95% range</th>
            <th scope="col">
              <Term definition="Agreement adjusted for chance">AC1</Term>
            </th>
            <th scope="col">Papers</th>
          </tr>
        </thead>
        <tbody>
          {report.person_vs_person ? <AgreementRow title="People vs each other" a={report.person_vs_person} /> : null}
          {report.model_vs_blind ? (
            <AgreementRow title="Model vs your first labels (blind)" a={report.model_vs_blind} />
          ) : null}
          <AgreementRow
            title={
              report.model_vs_blind
                ? `Model vs final labels${report.revised ? ` (${report.revised} revised)` : ''}`
                : 'Model vs agreed label'
            }
            a={report.model_vs_agreed}
          />
          <AgreementRow title="Model run 1 vs run 2" a={report.model_vs_rerun} />
        </tbody>
      </table>
      <p className="dss-small dss-muted">
        Shown in Explore when model vs {report.model_vs_blind ? 'final labels' : 'agreed label'} is at least {markText}{' '}
        and every paper has a label.{' '}
        {report.model_vs_blind
          ? 'Your first labels were given blind; a revision after seeing the model needs a reason, and both figures are shown.'
          : ''}
      </p>
      <div className="dss-actions">
        {view.shown ? (
          <>
            <Pill tone="published">Shown in Explore</Pill>
            <Button size="small" onClick={() => show.mutate(false)} busy={show.isPending}>
              Hide
            </Button>
          </>
        ) : (
          <>
            <Button variant="primary" onClick={() => show.mutate(true)} busy={show.isPending} disabled={!view.can_show}>
              Show study design in Explore
            </Button>
            {!view.can_show ? (
              <span className="dss-small dss-muted">
                {view.stale
                  ? 'Draw a new sample first: the labels changed since this one was drawn.'
                  : 'Available once the check passes.'}
              </span>
            ) : null}
          </>
        )}
      </div>
      {show.isError ? <ErrorMessage error={show.error} scope="inline" /> : null}
    </section>
  );
}

function PaperRow({
  domainId,
  view,
  paper: p,
  name,
}: {
  domainId: string;
  view: LabelCheckView;
  paper: LabelPaper;
  name: (v: string | null | undefined) => string;
}) {
  const meta = [p.year, p.venue].filter((x) => x != null && x !== '').join(' · ');
  const reviewers = p.review_values ?? [];
  const final = p.agreed;
  const one = (view.reviewers_required ?? 1) === 1;
  return (
    <article className="dss-item" aria-label={p.title ?? p.source_id}>
      <p className="dss-item__text">
        {p.title ?? p.source_id}
        {p.doi ? (
          <>
            {' '}
            <a href={`https://doi.org/${p.doi}`} target="_blank" rel="noreferrer">
              DOI
            </a>
          </>
        ) : null}
      </p>
      {meta ? <p className="dss-small dss-muted">{meta}</p> : null}
      {p.summary ? (
        <Disclosure summary="Summary" size="small">
          <p className="dss-small">{p.summary}</p>
        </Disclosure>
      ) : null}
      {p.revealed ? (
        <>
          <div className="dss-item__head dss-small">
            {p.needs_settle ? <Pill tone="warning">Needs settling</Pill> : null}
            {final != null ? (
              p.model_matches ? (
                <Pill tone="done">Model matches</Pill>
              ) : (
                <Pill tone="warning">Model differs</Pill>
              )
            ) : null}
            {p.revised ? <Pill tone="queued">Revised</Pill> : null}
          </div>
          <ul className="dss-small m-0 pl-lg">
            {reviewers.map((r) => (
              <li key={r.reviewer}>
                {r.reviewer}
                {one ? ' (blind)' : ''}: {name(r.value)}
                {r.note ? <span className="dss-muted"> ({r.note})</span> : null}
              </li>
            ))}
            {p.settled != null ? (
              <li>
                {one ? 'Revised to' : 'Settled on'}: {name(p.settled)}
                {p.settle_note ? <span className="dss-muted"> ({p.settle_note})</span> : null}
              </li>
            ) : null}
            <li>Model: {name(p.model)}</li>
          </ul>
          {p.can_settle ? <SettleForm domainId={domainId} view={view} paper={p} one={one} /> : null}
        </>
      ) : p.can_review ? (
        <ReviewForm domainId={domainId} view={view} paper={p} name={name} />
      ) : (
        <p className="dss-small dss-muted">This paper has already been reviewed.</p>
      )}
    </article>
  );
}

function Choices({ view }: { view: LabelCheckView }) {
  return (
    <>
      {view.allowed.map((v) => (
        <option key={v} value={v}>
          {view.labels[v] ?? v}
        </option>
      ))}
      <option value={CANT_TELL}>Can't tell</option>
    </>
  );
}

function ReviewForm({
  domainId,
  view,
  paper: p,
  name,
}: {
  domainId: string;
  view: LabelCheckView;
  paper: LabelPaper;
  name: (v: string | null | undefined) => string;
}) {
  const review = useReviewLabel(domainId);
  const [choice, setChoice] = useState(toChoice(p.my_value, p.reviewed_by_me));
  const [note, setNote] = useState(p.my_note ?? '');
  return (
    <form
      className="flex flex-col gap-sm"
      onSubmit={(ev) => {
        ev.preventDefault();
        if (!choice) return;
        review.mutate({ sourceId: p.source_id, value: toValue(choice), note: note.trim() || null });
      }}
    >
      {p.reviewed_by_me ? <p className="dss-small">Your label: {name(p.my_value)}</p> : null}
      <SelectField label="Study design" value={choice} onChange={(e) => setChoice(e.target.value)}>
        <option value="" disabled>
          Choose a study design
        </option>
        <Choices view={view} />
      </SelectField>
      <Definition view={view} choice={choice} />
      <Definitions view={view} />
      <TextField label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
      {review.isError ? <ErrorMessage error={review.error} scope="inline" /> : null}
      <div>
        <Button type="submit" size="small" variant="primary" busy={review.isPending} disabled={!choice}>
          Save
        </Button>
      </div>
    </form>
  );
}

function Definition({ view, choice }: { view: LabelCheckView; choice: string }) {
  const text = choice && choice !== CANT_TELL ? view.definitions?.[choice] : undefined;
  return text ? <p className="dss-small dss-muted m-0">{text}</p> : null;
}

/** Every design with the meaning the model was given, so reviewer and model work from the same definitions. */
function Definitions({ view }: { view: LabelCheckView }) {
  if (!view.definitions) return null;
  return (
    <Disclosure summary="What each study design means" size="small">
      <dl className="dss-small m-0">
        {view.allowed.map((v) => (
          <div key={v}>
            <dt className="font-semibold">{view.labels[v] ?? v}</dt>
            <dd className="m-0 mb-xs">{view.definitions?.[v]}</dd>
          </div>
        ))}
      </dl>
    </Disclosure>
  );
}

function SettleForm({
  domainId,
  view,
  paper: p,
  one,
}: {
  domainId: string;
  view: LabelCheckView;
  paper: LabelPaper;
  one: boolean;
}) {
  const settle = useSettleLabel(domainId);
  const [open, setOpen] = useState(!one || Boolean(p.needs_settle));
  const [choice, setChoice] = useState(p.settled === undefined || p.settled === null ? '' : p.settled);
  const [note, setNote] = useState(p.settle_note ?? '');
  if (!open) {
    return (
      <div>
        <Button size="small" onClick={() => setOpen(true)}>
          Change my label
        </Button>
      </div>
    );
  }
  const needsNote = one && !note.trim();
  return (
    <form
      className="flex flex-col gap-sm"
      onSubmit={(ev) => {
        ev.preventDefault();
        if (!choice || needsNote) return;
        settle.mutate({ sourceId: p.source_id, value: toValue(choice), note: note.trim() || null });
      }}
    >
      <SelectField
        label={one ? 'Change label to' : 'Settle on'}
        value={choice}
        onChange={(e) => setChoice(e.target.value)}
      >
        <option value="" disabled>
          Choose a study design
        </option>
        <Choices view={view} />
      </SelectField>
      <Definition view={view} choice={choice} />
      {one ? <TextField label="Why (required)" value={note} onChange={(e) => setNote(e.target.value)} /> : null}
      {settle.isError ? <ErrorMessage error={settle.error} scope="inline" /> : null}
      <div>
        <Button type="submit" size="small" busy={settle.isPending} disabled={!choice || needsNote}>
          {one ? 'Save change' : 'Settle'}
        </Button>
      </div>
    </form>
  );
}
