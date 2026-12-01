import * as RadixTooltip from '@radix-ui/react-tooltip';
import type { ReactNode } from 'react';

/** Radix's tooltip for behaviour, Core-Styles tokens for the look (globals.css). */
export function TooltipProvider({ children }: { children: ReactNode }) {
  return <RadixTooltip.Provider delayDuration={300}>{children}</RadixTooltip.Provider>;
}

export function Tooltip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <RadixTooltip.Root>
      <RadixTooltip.Trigger asChild>{children}</RadixTooltip.Trigger>
      <RadixTooltip.Portal>
        <RadixTooltip.Content className="dss-tooltip" sideOffset={6} collisionPadding={8}>
          {content}
          <RadixTooltip.Arrow className="dss-tooltip__arrow" />
        </RadixTooltip.Content>
      </RadixTooltip.Portal>
    </RadixTooltip.Root>
  );
}

/** A term with a dotted underline and its definition on hover or focus (the visual rules). */
export function Term({ children, definition }: { children: ReactNode; definition: ReactNode }) {
  return (
    <Tooltip content={definition}>
      <button type="button" className="dss-term">
        {children}
      </button>
    </Tooltip>
  );
}
