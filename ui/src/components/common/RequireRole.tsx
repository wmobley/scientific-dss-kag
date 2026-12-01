import type { ReactNode } from 'react';

import { allows } from '@/components/layout/Sidebar';
import { Message } from '@/components/ui/Message';
import type { Role } from '@/lib/api-types';

/** A page reached by URL that the person's role does not allow says so instead of failing call by call. */
export function RequireRole({ role, needed, children }: { role: Role | undefined; needed: Role; children: ReactNode }) {
  if (!allows(role, needed)) {
    return (
      <Message type="info">
        This page is for {needed === 'admin' ? 'project admins' : 'reviewers and admins'}. Your role in this project is{' '}
        {role ?? 'none'}.
      </Message>
    );
  }
  return <>{children}</>;
}
