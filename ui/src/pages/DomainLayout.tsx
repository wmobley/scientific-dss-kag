import { Link, Outlet, useParams } from 'react-router-dom';

import { ErrorBoundary } from '@/components/common/ErrorBoundary';
import { TrustPanel } from '@/components/evidence/TrustPanel';
import { Disclosure } from '@/components/ui/Disclosure';
import { Pill, Tag } from '@/components/ui/Pill';
import type { DomainSummary } from '@/lib/api-types';
import { useDomainList } from '@/lib/domains-context';

import { NotFoundPage } from './StatePages';

export interface DomainOutlet {
  domain: DomainSummary;
}

/**
 * Everything under /domains/:id. The domain is the breadcrumb (title, status, role) and the trust panel opens from it;
 * each page under it owns the h1.
 */
export function DomainLayout() {
  const { id } = useParams();
  const domains = useDomainList();
  const domain = domains.find((d) => d.id === id);
  if (!domain) return <NotFoundPage />;
  const card = domain.scorecard;
  const summary = card
    ? Object.entries(card.sets)
        .map(
          ([name, s]) =>
            `${name}: ${fmt(s.agreement_no_answer_as_zero)} agreement over ${s.questions} ${s.questions === 1 ? 'question' : 'questions'}`,
        )
        .join(' · ')
    : 'not benchmarked yet';
  return (
    <>
      <nav className="dss-breadcrumb" aria-label="Domain">
        <Link to="/">Domains</Link>
        <span aria-hidden="true">/</span>
        <strong className="text-neutral-2x-dark">{domain.title}</strong>
        <Pill tone={domain.status === 'published' ? 'published' : 'draft'}>{domain.status}</Pill>
        <Tag>your role: {domain.role}</Tag>
        <span className="dss-small">project {domain.project_id}</span>
      </nav>
      <Disclosure summary="How far this domain can be trusted" size="small">
        <p className="dss-small dss-muted mb-sm">{summary}</p>
        <div className="c-card dss-card">
          <TrustPanel scorecard={card} coverage={card?.coverage} />
        </div>
      </Disclosure>
      <ErrorBoundary>
        <Outlet context={{ domain } satisfies DomainOutlet} />
      </ErrorBoundary>
    </>
  );
}

function fmt(x: number | null | undefined) {
  return x == null ? '–' : Number(x).toFixed(2);
}
