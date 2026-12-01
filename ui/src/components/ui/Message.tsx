import clsx from 'clsx';
import type { ReactNode } from 'react';

import { explain } from '@/lib/errors';

type Type = 'error' | 'warning' | 'success' | 'info';
type Scope = 'inline' | 'section';

/** Core-Styles' c-message: the one way the interface shows a notice in the page. */
export function Message({
  type = 'info',
  scope = 'section',
  children,
  className,
  role,
}: {
  type?: Type;
  scope?: Scope;
  children: ReactNode;
  className?: string;
  role?: string;
}) {
  return (
    <div
      role={role ?? (type === 'error' ? 'alert' : 'status')}
      className={clsx('c-message', `c-message--type-${type}`, `c-message--scope-${scope}`, className)}
    >
      {children}
    </div>
  );
}

/** An error from the service, explained by its code (lib/errors.ts). */
export function ErrorMessage({
  error,
  scope = 'section',
  className,
}: {
  error: unknown;
  scope?: Scope;
  className?: string;
}) {
  const e = explain(error);
  return (
    <Message type="error" scope={scope} className={className}>
      <strong>{e.title}.</strong> {e.message}
      {e.action ? <> {e.action}</> : null}
      {e.reasons.length ? (
        <ul className="dss-reasons">
          {e.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      ) : null}
    </Message>
  );
}
