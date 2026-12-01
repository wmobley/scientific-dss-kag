import { useEffect, type ReactNode } from 'react';

/** The one h1 of a view; also sets the document title. */
export function PageTitle({
  children,
  text,
  lede,
  actions,
}: {
  children?: ReactNode;
  text: string;
  lede?: ReactNode;
  actions?: ReactNode;
}) {
  useEffect(() => {
    document.title = `${text} · Domain Evidence`;
  }, [text]);
  return (
    <header className="dss-page-title">
      <div>
        <h1>{children ?? text}</h1>
        {lede ? <p className="dss-lede">{lede}</p> : null}
      </div>
      {actions ? <div className="dss-page-title__actions">{actions}</div> : null}
    </header>
  );
}
