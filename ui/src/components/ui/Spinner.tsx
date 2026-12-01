/** A small turning ring (CSS animation in globals.css; honours reduced motion). */
export function Spinner({ label }: { label?: string }) {
  return (
    <span
      className="dss-spinner"
      role={label ? 'status' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <span className="dss-spinner__ring" />
    </span>
  );
}
