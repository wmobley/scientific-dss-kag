import * as Collapsible from '@radix-ui/react-collapsible';
import clsx from 'clsx';
import { ChevronRight } from 'lucide-react';
import { useState, type ReactNode } from 'react';

/**
 * A closed-by-default section with a count on its header (progressive disclosure, the visual rules). Radix Collapsible
 * supplies the behaviour and the aria wiring.
 */
export function Disclosure({
  summary,
  count,
  defaultOpen = false,
  open,
  onOpenChange,
  children,
  className,
  size = 'normal',
}: {
  summary: ReactNode;
  count?: number;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  children: ReactNode;
  className?: string;
  size?: 'normal' | 'small';
}) {
  const [inner, setInner] = useState(defaultOpen);
  const isOpen = open ?? inner;
  const change = onOpenChange ?? setInner;
  return (
    <Collapsible.Root
      open={isOpen}
      onOpenChange={change}
      className={clsx('dss-disclosure', size === 'small' && 'dss-disclosure--small', className)}
    >
      <Collapsible.Trigger asChild>
        <button type="button" className="dss-disclosure__trigger">
          <ChevronRight className="dss-disclosure__chevron" aria-hidden="true" />
          <span>{summary}</span>
          {count != null ? <span className="dss-disclosure__count">{count}</span> : null}
        </button>
      </Collapsible.Trigger>
      <Collapsible.Content className="dss-disclosure__content">{children}</Collapsible.Content>
    </Collapsible.Root>
  );
}
