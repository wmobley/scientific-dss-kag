import clsx from 'clsx';
import { useRef, useState, type DragEvent, type FormEvent } from 'react';
import { useOutletContext } from 'react-router-dom';

import { EmptyState } from '@/components/common/EmptyState';
import { HumanDate } from '@/components/common/HumanDate';
import { Ident } from '@/components/common/Ident';
import { PageTitle } from '@/components/common/PageTitle';
import { RequireRole } from '@/components/common/RequireRole';
import { allows } from '@/components/layout/Sidebar';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Disclosure } from '@/components/ui/Disclosure';
import { SelectField, TextArea } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { Pill, type Tone } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import { Dash, Table } from '@/components/ui/Table';
import { useToast } from '@/components/ui/Toast';
import type { Job, JobKind, Reference } from '@/lib/api-types';
import {
  useJobAction,
  useJobs,
  usePublish,
  useSetReferences,
  useStartJob,
  useUploadFiles,
  useUploads,
  type UploadOutcome,
} from '@/lib/queries/build';

import type { DomainOutlet } from './DomainLayout';

const STEPS: { kind: JobKind | 'publish'; name: string; detail: string }[] = [
  { kind: 'process', name: 'Process papers', detail: 'Extract text, match the reference list, draft questions.' },
  {
    kind: 'check',
    name: 'Check drafted questions',
    detail: 'A second model checks each drafted answer against the passages.',
  },
  { kind: 'benchmark', name: 'Run benchmark', detail: 'Answer the accepted questions and score the domain.' },
  { kind: 'publish', name: 'Publish', detail: 'Members can then ask questions of this domain.' },
];
const JOB_TONE: Record<string, Tone> = {
  queued: 'queued',
  waiting: 'queued',
  running: 'running',
  done: 'done',
  failed: 'failed',
  cancelled: 'cancelled',
};

export default function BuildPage() {
  const { domain } = useOutletContext<DomainOutlet>();
  return (
    <RequireRole role={domain.role} needed="reviewer">
      <BuildBody domainId={domain.id} admin={allows(domain.role, 'admin')} />
    </RequireRole>
  );
}

function BuildBody({ domainId, admin }: { domainId: string; admin: boolean }) {
  const uploads = useUploads(domainId);
  const jobs = useJobs(domainId);
  return (
    <>
      <PageTitle
        text="Build domain"
        lede="Upload the review paper and the papers it cites, then run the pipeline and publish to members."
      />
      <UploadCard domainId={domainId} />
      {uploads.isPending ? <Skeleton lines={4} /> : null}
      {uploads.isError ? <ErrorMessage error={uploads.error} /> : null}
      {uploads.data ? (
        <>
          <section aria-labelledby="papers">
            <h2 id="papers" className="dss-group-title">
              Papers
            </h2>
            <p className="dss-small dss-muted mb-sm">
              {uploads.data.uploads.length} uploaded ·{' '}
              {uploads.data.coverage
                ? `${uploads.data.coverage.ingested} of ${uploads.data.coverage.cited} cited papers ingested`
                : 'reference list not matched yet'}
            </p>
            {uploads.data.uploads.length ? (
              <Table caption="Uploaded papers">
                <thead>
                  <tr>
                    <th>File</th>
                    <th className="num">Pages</th>
                    <th>Matched reference</th>
                    <th>Extraction</th>
                  </tr>
                </thead>
                <tbody>
                  {uploads.data.uploads.map((u) => (
                    <tr key={u.id}>
                      <td>
                        {u.filename} <Ident value={u.id} label="upload" />
                      </td>
                      <td className="num">{u.pages ?? <Dash />}</td>
                      <td>{u.reference_key ?? u.match?.key ?? <Dash />}</td>
                      <td>
                        {u.extraction ? (
                          u.extraction.ok === false ? (
                            <Pill tone="failed">problem</Pill>
                          ) : (
                            <Pill tone="done">ok</Pill>
                          )
                        ) : (
                          <Dash />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <EmptyState>No papers yet. Drop the review's PDF and the PDFs it cites above.</EmptyState>
            )}
          </section>
          {admin ? (
            <Disclosure summary="The review and its reference list" size="small">
              <ReferencesForm domainId={domainId} uploads={uploads.data.uploads} />
            </Disclosure>
          ) : null}
        </>
      ) : null}

      <Pipeline domainId={domainId} jobs={jobs.data ?? []} admin={admin} />

      <section aria-labelledby="jobs">
        <h2 id="jobs" className="dss-group-title">
          Jobs
        </h2>
        {jobs.isPending ? <Skeleton lines={2} /> : null}
        {jobs.data && jobs.data.length === 0 ? (
          <EmptyState>No jobs yet. Start with "Process papers" once the PDFs are uploaded.</EmptyState>
        ) : null}
        {jobs.data && jobs.data.length ? (
          <JobTable domainId={domainId} jobs={[...jobs.data].slice(-10).reverse()} admin={admin} />
        ) : null}
      </section>
    </>
  );
}

function UploadCard({ domainId }: { domainId: string }) {
  const upload = useUploadFiles(domainId);
  const [over, setOver] = useState(false);
  const [progress, setProgress] = useState<UploadOutcome[]>([]);
  const [total, setTotal] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();

  const send = (files: FileList | File[]) => {
    const list = Array.from(files).filter((f) => f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf'));
    if (!list.length) {
      toast({ type: 'error', title: 'Only PDF files can be uploaded' });
      return;
    }
    setTotal(list.length);
    setProgress([]);
    upload.mutate(
      { files: list, onProgress: setProgress },
      {
        onSuccess: (done) => {
          const ok = done.filter((d) => d.ok).length;
          toast({
            type: ok === done.length ? 'success' : 'error',
            title: `${ok} of ${done.length} uploaded`,
            description: ok === done.length ? undefined : 'See the list for the files that were refused.',
          });
        },
      },
    );
    if (input.current) input.current.value = '';
  };
  const onDrop = (ev: DragEvent) => {
    ev.preventDefault();
    setOver(false);
    send(ev.dataTransfer.files);
  };

  return (
    <Card
      title="Upload papers"
      description="PDFs of the review paper and the papers it cites. Scanned or encrypted PDFs are refused by the server."
    >
      <div
        className={clsx('dss-dropzone', over && 'dss-dropzone--over')}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <p>Drop PDF files here, or</p>
        <label className="c-button c-button--secondary">
          Choose files
          <input
            ref={input}
            type="file"
            accept="application/pdf"
            multiple
            className="dss-visually-hidden"
            onChange={(e) => e.target.files && send(e.target.files)}
          />
        </label>
      </div>
      {upload.isPending || progress.length ? (
        <ul className="m-0 list-none p-0" aria-live="polite">
          {upload.isPending ? (
            <li className="dss-small dss-muted">
              Uploading {progress.length + 1} of {total}…
            </li>
          ) : null}
          {progress.map((p) => (
            <li key={p.file.name} className="dss-item__head dss-small">
              <Pill tone={p.ok ? 'done' : 'failed'}>{p.ok ? 'uploaded' : 'refused'}</Pill>
              <span>{p.file.name}</span>
              {p.message ? <span className="dss-muted">{p.message}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}

function ReferencesForm({ domainId, uploads }: { domainId: string; uploads: { id: string; filename: string }[] }) {
  const set = useSetReferences(domainId);
  const toast = useToast();
  const [review, setReview] = useState('');
  const [text, setText] = useState('');
  const [error, setError] = useState<string | null>(null);

  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    const refs: Reference[] = [];
    for (const line of text.split('\n')) {
      const cells = line.split('|').map((c) => c.trim());
      const key = cells[0];
      if (!key) continue;
      const year = cells[3] ? Number(cells[3]) : null;
      refs.push({
        key,
        title: cells[1] || null,
        doi: cells[2] || null,
        year: year && !Number.isNaN(year) ? year : null,
      });
    }
    if (!refs.length && !review) {
      setError('Name the review upload or list at least one reference.');
      return;
    }
    setError(null);
    set.mutate(
      { reviewUpload: review || null, references: refs },
      {
        onSuccess: (out) =>
          toast({
            type: 'success',
            title: 'Reference list saved',
            description: `${out.references} references; the next "Process papers" run matches uploads against it.`,
          }),
      },
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-sm">
      <SelectField
        label="The review paper (one of the uploads)"
        value={review}
        onChange={(e) => setReview(e.target.value)}
      >
        <option value="">Not set</option>
        {uploads.map((u) => (
          <option key={u.id} value={u.id}>
            {u.filename}
          </option>
        ))}
      </SelectField>
      <TextArea
        label="References, one per line: key | title | doi | year"
        rows={6}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="smith2019 | Habitat models for Aedes | 10.1000/xyz | 2019"
        error={error}
      />
      {set.isError ? <ErrorMessage error={set.error} scope="inline" /> : null}
      <div>
        <Button type="submit" size="small" variant="primary" busy={set.isPending}>
          Save reference list
        </Button>
      </div>
    </form>
  );
}

function Pipeline({ domainId, jobs, admin }: { domainId: string; jobs: Job[]; admin: boolean }) {
  const start = useStartJob(domainId);
  const publish = usePublish(domainId);
  const toast = useToast();
  const latest = (kind: string) => [...jobs].reverse().find((j) => j.kind === kind);

  return (
    <section aria-labelledby="pipeline">
      <h2 id="pipeline" className="dss-group-title">
        Pipeline
      </h2>
      <ol className="dss-stepper m-0 list-none p-0">
        {STEPS.map((step, i) => {
          const job = step.kind === 'publish' ? undefined : latest(step.kind);
          return (
            <li key={step.kind} className="dss-step">
              <div className="dss-step__n">Step {i + 1}</div>
              <div className="dss-step__name">{step.name}</div>
              <p className="dss-small dss-muted mt-xs">{step.detail}</p>
              <div className="dss-item__head mt-sm">
                {job ? (
                  <Pill tone={JOB_TONE[job.state] ?? 'neutral'}>{job.state}</Pill>
                ) : (
                  <span className="dss-small dss-muted">not run</span>
                )}
                {admin ? (
                  step.kind === 'publish' ? (
                    <Button
                      size="small"
                      variant="primary"
                      busy={publish.isPending}
                      onClick={() =>
                        publish.mutate(undefined, {
                          onSuccess: () =>
                            toast({
                              type: 'success',
                              title: 'Published',
                              description: 'Members can now ask questions of this domain.',
                            }),
                        })
                      }
                    >
                      Publish
                    </Button>
                  ) : (
                    <Button
                      size="small"
                      busy={start.isPending && start.variables === step.kind}
                      onClick={() =>
                        start.mutate(step.kind as JobKind, {
                          onSuccess: () => toast({ type: 'success', title: `${step.name} queued` }),
                        })
                      }
                    >
                      {job ? 'Run again' : 'Run'}
                    </Button>
                  )
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
      {start.isError ? <ErrorMessage error={start.error} className="mt-sm" /> : null}
      {publish.isError ? <ErrorMessage error={publish.error} className="mt-sm" /> : null}
      {!admin ? (
        <Message type="info" className="mt-sm">
          Only project admins run the pipeline and publish.
        </Message>
      ) : null}
    </section>
  );
}

function JobTable({ domainId, jobs, admin }: { domainId: string; jobs: Job[]; admin: boolean }) {
  const action = useJobAction(domainId);
  return (
    <Table caption="Pipeline jobs, newest first">
      <thead>
        <tr>
          <th>Kind</th>
          <th>State</th>
          <th>Step</th>
          <th>Started</th>
          <th>Error</th>
          {admin ? (
            <th>
              <span className="dss-visually-hidden">Actions</span>
            </th>
          ) : null}
        </tr>
      </thead>
      <tbody>
        {jobs.map((j) => (
          <tr key={j.id}>
            <td>
              {j.kind} <Ident value={j.id} label="job" />
            </td>
            <td>
              <Pill tone={JOB_TONE[j.state] ?? 'neutral'}>{j.state}</Pill>
            </td>
            <td>{j.step ?? <Dash />}</td>
            <td>
              <HumanDate iso={j.created_at} />
            </td>
            <td className="text-danger-dark">{j.error ?? ''}</td>
            {admin ? (
              <td>
                {['queued', 'running', 'waiting'].includes(j.state) ? (
                  <Button
                    size="small"
                    variant="danger"
                    onClick={() => action.mutate({ jobId: j.id, action: 'cancel' })}
                    busy={action.isPending}
                  >
                    Cancel
                  </Button>
                ) : ['failed', 'cancelled'].includes(j.state) ? (
                  <Button
                    size="small"
                    onClick={() => action.mutate({ jobId: j.id, action: 'retry' })}
                    busy={action.isPending}
                  >
                    Retry
                  </Button>
                ) : null}
              </td>
            ) : null}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
