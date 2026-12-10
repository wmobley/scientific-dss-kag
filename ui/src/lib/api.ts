/**
 * The one way the interface talks to the service. Adds the sign-in header, sends JSON, and turns `{detail: {code,
 * message, reasons}}` into an ApiError. It never clears the sign-in itself: only the start-up check does (AuthProvider),
 * as service.js did, so one failed call cannot sign a person out.
 */
import type {
  AskMode,
  AskResponse,
  SearchResponse,
  AuthConfig,
  Decision,
  DomainDetail,
  DomainSummary,
  Exploration,
  ExplorationSummary,
  Job,
  LabelCheckView,
  JobKind,
  Me,
  Member,
  PartInput,
  Passage,
  QuestionsResponse,
  Reference,
  Role,
  UploadsResponse,
} from './api-types';

export class ApiError extends Error {
  status: number;
  code: string;
  reasons: string[];

  constructor(status: number, code: string, message: string, reasons: string[] = []) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.reasons = reasons;
  }
}

export interface AuthHeader {
  name: string;
  value: string;
}

let authHeader: (() => AuthHeader | null) | null = null;

/** AuthProvider registers how to find the current sign-in header; nothing else holds the token. */
export function setAuthHeaderSource(source: (() => AuthHeader | null) | null) {
  authHeader = source;
}

interface Options {
  method?: string;
  json?: unknown;
  body?: BodyInit;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

export async function request<T>(path: string, options: Options = {}): Promise<T> {
  const headers: Record<string, string> = { ...(options.headers ?? {}) };
  const auth = authHeader?.();
  if (auth) headers[auth.name] = auth.value;
  let body = options.body;
  if (options.json !== undefined) {
    headers['content-type'] = 'application/json';
    body = JSON.stringify(options.json);
  }
  const response = await fetch(path, {
    method: options.method ?? (body ? 'POST' : 'GET'),
    headers,
    body,
    credentials: 'same-origin',
    signal: options.signal,
  });
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // empty body
  }
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    const d =
      typeof detail === 'object' && detail !== null
        ? (detail as { code?: string; message?: string; reasons?: string[] })
        : null;
    const message = d?.message ?? (typeof detail === 'string' ? detail : null) ?? `Request failed (${response.status})`;
    throw new ApiError(response.status, d?.code ?? `http_${response.status}`, message, d?.reasons ?? []);
  }
  return data as T;
}

const enc = encodeURIComponent;

/**
 * Every route of the service, in one place. tests/test_service_api.py reads this file and fails when the app has a
 * route that is not named here, so the client cannot silently fall behind the API.
 */
export const api = {
  authConfig: () => request<AuthConfig>('/auth-config'),
  me: () => request<Me>('/me'),
  domains: () => request<{ domains: DomainSummary[] }>('/domains'),
  domain: (id: string) => request<DomainDetail>(`/domains/${enc(id)}`),
  sources: (id: string) => request<{ sources: unknown[] }>(`/domains/${enc(id)}/sources`),
  passage: (id: string, evidenceId: string) => request<Passage>(`/domains/${enc(id)}/passages/${enc(evidenceId)}`),
  ask: (id: string, query: string, mode: AskMode) =>
    request<AskResponse>(`/domains/${enc(id)}/ask`, { json: { query, mode } }),
  /** Passages for a query with no answer and no chat call (for agents); its own daily count. */
  search: (id: string, query: string, k = 10) =>
    request<SearchResponse>(`/domains/${enc(id)}/search`, { json: { query, k } }),
  benchmark: (id: string) => request<{ runs: unknown[]; scorecard: unknown }>(`/domains/${enc(id)}/benchmark`),

  createProject: (id: string, title: string) => request<unknown>('/projects', { json: { id, title } }),
  members: (projectId: string) => request<{ members: Member[] }>(`/projects/${enc(projectId)}/members`),
  setMember: (projectId: string, username: string, role: Role) =>
    request<Member>(`/projects/${enc(projectId)}/members`, { json: { username, role } }),
  removeMember: (projectId: string, username: string) =>
    request<{ removed: string }>(`/projects/${enc(projectId)}/members/${enc(username)}`, { method: 'DELETE' }),

  createDomain: (projectId: string, id: string, title: string, layers: string[]) =>
    request<unknown>('/domains', { json: { project_id: projectId, id, title, layers } }),
  uploads: (id: string) => request<UploadsResponse>(`/domains/${enc(id)}/uploads`),
  upload: (id: string, file: File) =>
    request<{ id: string; sha256: string; bytes: number }>(`/domains/${enc(id)}/uploads?filename=${enc(file.name)}`, {
      method: 'POST',
      body: file,
      headers: { 'content-type': 'application/pdf' },
    }),
  jobs: (id: string) => request<{ jobs: Job[] }>(`/domains/${enc(id)}/jobs`),
  startJob: (id: string, kind: JobKind) => request<Job>(`/domains/${enc(id)}/jobs`, { json: { kind } }),
  cancelJob: (id: string, jobId: string) =>
    request<Job>(`/domains/${enc(id)}/jobs/${enc(jobId)}/cancel`, { method: 'POST' }),
  retryJob: (id: string, jobId: string) =>
    request<Job>(`/domains/${enc(id)}/jobs/${enc(jobId)}/retry`, { method: 'POST' }),
  setReferences: (id: string, reviewUpload: string | null, references: Reference[]) =>
    request<{ review_upload: string | null; references: number }>(`/domains/${enc(id)}/references`, {
      method: 'PUT',
      json: { review_upload: reviewUpload, references },
    }),
  publish: (id: string) => request<DomainDetail>(`/domains/${enc(id)}/publish`, { method: 'POST' }),

  questions: (id: string) => request<QuestionsResponse>(`/domains/${enc(id)}/questions`),
  review: (id: string, questionId: string, decision: Decision, editedCase?: Record<string, unknown>) =>
    request<{ question_id: string; decision: Decision }>(`/domains/${enc(id)}/questions/${enc(questionId)}/review`, {
      json: { decision, edited_case: editedCase ?? null },
    }),
  settle: (id: string, questionId: string, decision: Decision) =>
    request<{ question_id: string; settled: Decision }>(`/domains/${enc(id)}/questions/${enc(questionId)}/settle`, {
      json: { decision },
    }),
  addQuestion: (id: string, body: { id: string; query: string; rubric: string; expected_sources: string[] }) =>
    request<{ id: string }>(`/domains/${enc(id)}/questions`, { json: body }),

  labelCheck: (id: string) => request<LabelCheckView>(`/domains/${enc(id)}/labels/design`),
  drawLabelSample: (id: string, replace: boolean) =>
    request<LabelCheckView>(`/domains/${enc(id)}/labels/design/sample`, { json: { replace } }),
  reviewLabel: (id: string, sourceId: string, value: string | null, note: string | null) =>
    request<LabelCheckView>(`/domains/${enc(id)}/labels/design/papers/${enc(sourceId)}`, {
      method: 'PUT',
      json: { value, note },
    }),
  settleLabel: (id: string, sourceId: string, value: string | null, note: string | null) =>
    request<LabelCheckView>(`/domains/${enc(id)}/labels/design/papers/${enc(sourceId)}/settle`, {
      method: 'PUT',
      json: { value, note },
    }),
  showLabels: (id: string, show: boolean) =>
    request<LabelCheckView>(`/domains/${enc(id)}/labels/design/show`, { json: { show } }),

  explorations: (id: string) => request<{ explorations: ExplorationSummary[] }>(`/domains/${enc(id)}/explorations`),
  createExploration: (id: string, question: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations`, { json: { question } }),
  exploration: (id: string, eid: string) => request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}`),
  deleteExploration: (id: string, eid: string) =>
    request<{ deleted: string }>(`/domains/${enc(id)}/explorations/${enc(eid)}`, { method: 'DELETE' }),
  plan: (id: string, eid: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/plan`, { method: 'POST' }),
  setParts: (id: string, eid: string, parts: PartInput[]) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/parts`, { method: 'PUT', json: { parts } }),
  notes: (id: string, eid: string, partId: string, count: number) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/parts/${enc(partId)}/notes`, {
      json: { count },
    }),
  answerPart: (id: string, eid: string, partId: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/parts/${enc(partId)}/answer`, {
      method: 'POST',
    }),
  expandPart: (id: string, eid: string, partId: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/parts/${enc(partId)}/expand`, {
      method: 'POST',
    }),
  followUp: (id: string, eid: string, partId: string, question: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/parts/${enc(partId)}/followups`, {
      json: { question },
    }),
  removePaper: (id: string, eid: string, partId: string, sourceId: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/parts/${enc(partId)}`, {
      method: 'PATCH',
      json: { remove_paper: sourceId },
    }),
  overview: (id: string, eid: string) =>
    request<Exploration>(`/domains/${enc(id)}/explorations/${enc(eid)}/overview`, { method: 'POST' }),
  promote: (id: string, eid: string) =>
    request<{ question_id: string; created: boolean }>(`/domains/${enc(id)}/explorations/${enc(eid)}/promote`, {
      method: 'POST',
    }),
};
