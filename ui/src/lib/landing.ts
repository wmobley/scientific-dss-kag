import type { DomainSummary } from './api-types';

/**
 * Where a domain opens: a draft is being built, so reviewers and admins land on Build; a published domain, and anyone
 * who cannot build, lands on Ask.
 */
export function landingFor(domain: DomainSummary): string {
  const builder = domain.role === 'admin' || domain.role === 'reviewer';
  const page = domain.status !== 'published' && builder ? 'build' : 'ask';
  return `/domains/${encodeURIComponent(domain.id)}/${page}`;
}
