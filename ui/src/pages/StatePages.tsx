import { Link } from 'react-router-dom';

import { EmptyState } from '@/components/common/EmptyState';
import { PageTitle } from '@/components/common/PageTitle';
import { useAuth } from '@/lib/auth/useAuth';

export function NoAccessPage() {
  const { me } = useAuth();
  return (
    <div className="mx-auto w-full max-w-[560px]">
      <PageTitle
        text="No access yet"
        lede={
          <>
            You are signed in as <strong>{me?.username}</strong>, but you are not a member of any project.
          </>
        }
      />
      <p className="dss-muted mt-md">
        Ask a project admin to add your TACC username to their project, then reload this page.
      </p>
    </div>
  );
}

export function NoDomainsPage() {
  const { me } = useAuth();
  const admin = Object.values(me?.projects ?? {}).includes('admin') || me?.can_create_projects;
  return (
    <div>
      <PageTitle text="Your domains" />
      <EmptyState
        action={
          admin ? (
            <Link to="/manage" className="c-button c-button--primary">
              Create a domain
            </Link>
          ) : undefined
        }
      >
        {admin
          ? 'No domains yet. Create one for your project to start uploading papers.'
          : 'No domains yet. A project admin creates one; you will see it here once it is published.'}
      </EmptyState>
    </div>
  );
}

export function NotFoundPage() {
  return (
    <div>
      <PageTitle text="Not found" />
      <EmptyState
        action={
          <Link to="/" className="c-button c-button--secondary">
            Back to your domains
          </Link>
        }
      >
        This page does not exist, or the domain it belonged to is no longer visible to you.
      </EmptyState>
    </div>
  );
}
