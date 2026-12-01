/** Query keys, one place, so invalidation after a write names the same thing the read used. */
export const keys = {
  me: ['me'] as const,
  domains: ['domains'] as const,
  domain: (id: string) => ['domains', id] as const,
  questions: (id: string) => ['domains', id, 'questions'] as const,
  labelCheck: (id: string) => ['domains', id, 'labels', 'design'] as const,
  uploads: (id: string) => ['domains', id, 'uploads'] as const,
  jobs: (id: string) => ['domains', id, 'jobs'] as const,
  explorations: (id: string) => ['domains', id, 'explorations'] as const,
  exploration: (id: string, eid: string) => ['domains', id, 'explorations', eid] as const,
  passage: (id: string, evidenceId: string) => ['domains', id, 'passages', evidenceId] as const,
  members: (projectId: string) => ['projects', projectId, 'members'] as const,
};
