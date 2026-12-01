import { Navigate, Outlet, useParams } from 'react-router-dom';

import { ErrorBoundary } from '@/components/common/ErrorBoundary';
import { AppShell } from '@/components/layout/AppShell';
import { ErrorMessage } from '@/components/ui/Message';
import { Skeleton } from '@/components/ui/Skeleton';
import { useAuth } from '@/lib/auth/useAuth';
import { DomainsProvider, useDomainList } from '@/lib/domains-context';
import { landingFor } from '@/lib/landing';
import { useDomains } from '@/lib/queries/domains';

import { SignInPage } from './pages/SignInPage';
import { NoAccessPage, NoDomainsPage } from './pages/StatePages';

/**
 * The root route: decides between the sign-in, no-access and app states, loads the domain list once, and renders the
 * matched page inside the shell.
 */
export function Root() {
  const { status } = useAuth();
  const domains = useDomains(status === 'ready');

  if (status === 'checking' || (status === 'ready' && domains.isPending)) {
    return (
      <AppShell domains={null}>
        <Skeleton lines={4} />
      </AppShell>
    );
  }
  if (status === 'signed-out') {
    return (
      <AppShell domains={null}>
        <SignInPage />
      </AppShell>
    );
  }
  if (status === 'no-access') {
    return (
      <AppShell domains={null}>
        <NoAccessPage />
      </AppShell>
    );
  }
  if (domains.isError) {
    return (
      <AppShell domains={[]}>
        <ErrorMessage error={domains.error} />
      </AppShell>
    );
  }
  return (
    <DomainsProvider domains={domains.data ?? []}>
      <AppShell domains={domains.data ?? []}>
        <ErrorBoundary>
          <Outlet />
        </ErrorBoundary>
      </AppShell>
    </DomainsProvider>
  );
}

/** "/" goes to the first domain's Ask page, or explains that there are no domains yet. */
export function HomeRoute() {
  const domains = useDomainList();
  const first = domains[0];
  return first ? <Navigate to={landingFor(first)} replace /> : <NoDomainsPage />;
}

export function RedirectToAsk() {
  const { id } = useParams();
  const domains = useDomainList();
  const domain = domains.find((d) => d.id === id);
  return <Navigate to={domain ? landingFor(domain) : `/domains/${encodeURIComponent(id ?? '')}/ask`} replace />;
}
