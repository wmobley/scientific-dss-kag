import type { ReactNode } from 'react';

/** One plain sentence that says what to do next, never "No data". */
export function EmptyState({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="dss-empty">
      <p>{children}</p>
      {action ? <div className="mt-sm">{action}</div> : null}
    </div>
  );
}
