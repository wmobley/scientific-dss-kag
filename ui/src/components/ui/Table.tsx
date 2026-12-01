import clsx from 'clsx';
import type { ReactNode } from 'react';

/** Core-Styles' table inside its o-table-wrap: numbers right-aligned by the `num` cell, a muted dash for nothing. */
export function Table({ children, className, caption }: { children: ReactNode; className?: string; caption?: string }) {
  return (
    <div className={clsx('o-table-wrap dss-table-wrap', className)}>
      <table className="dss-table">
        {caption ? <caption className="dss-visually-hidden">{caption}</caption> : null}
        {children}
      </table>
    </div>
  );
}

export function Dash() {
  return (
    <span className="dss-muted" aria-label="none">
      –
    </span>
  );
}

export function Num({ value, digits = 2 }: { value: number | null | undefined; digits?: number }) {
  if (value == null) return <Dash />;
  return <span className="dss-num">{Number(value).toFixed(digits)}</span>;
}
