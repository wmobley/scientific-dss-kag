import clsx from 'clsx';

/** A grey block the shape of the content that is loading. */
export function Skeleton({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={clsx('dss-skeleton', className)} aria-busy="true" aria-live="polite">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className="dss-skeleton__line" style={{ width: `${100 - (i % 3) * 18}%` }} />
      ))}
      <span className="dss-visually-hidden">Loading</span>
    </div>
  );
}
