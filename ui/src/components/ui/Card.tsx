import clsx from 'clsx';
import type { ReactNode } from 'react';

/**
 * Core-Styles' c-card, used only to group a form or a table (the visual rules): running text and lists sit on the page.
 */
export function Card({
  title,
  description,
  actions,
  children,
  className,
  as: Heading = 'h2',
}: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  as?: 'h2' | 'h3';
}) {
  return (
    <section className={clsx('c-card dss-card', className)}>
      {title || actions ? (
        <header className="dss-card__header">
          <div>
            {title ? <Heading className="dss-card__title">{title}</Heading> : null}
            {description ? <p className="dss-card__description">{description}</p> : null}
          </div>
          {actions ? <div className="dss-card__actions">{actions}</div> : null}
        </header>
      ) : null}
      <div className="dss-card__body">{children}</div>
    </section>
  );
}
