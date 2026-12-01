import clsx from 'clsx';
import type { ReactNode } from 'react';

/**
 * Status and state badges, on Core-Styles' c-pill. The tone names are the interface's semantic tokens (globals.css), so
 * a status is never painted with a raw grey or the accent colour.
 */
export type Tone =
  'published' | 'draft' | 'queued' | 'running' | 'done' | 'failed' | 'cancelled' | 'warning' | 'neutral' | 'outline';

export function Pill({
  tone = 'neutral',
  children,
  className,
  title,
}: {
  tone?: Tone;
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <span className={clsx('c-pill', `dss-pill--${tone}`, className)} title={title}>
      {children}
    </span>
  );
}

/** A quiet label for origin and role (drafted, human, admin): outline only, no colour. */
export function Tag({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <span className={clsx('c-tag dss-tag', className)} title={title}>
      {children}
    </span>
  );
}
