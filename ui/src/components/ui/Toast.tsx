import * as RadixToast from '@radix-ui/react-toast';
import clsx from 'clsx';
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';

export interface ToastInput {
  title: string;
  description?: string;
  type?: 'success' | 'error' | 'info';
  /** An action the toast offers, for example Undo. */
  action?: { label: string; onClick: () => void };
  durationMs?: number;
}

interface ToastItem extends ToastInput {
  id: number;
}

const ToastContext = createContext<{ toast: (t: ToastInput) => void } | null>(null);

export function useToast() {
  const value = useContext(ToastContext);
  if (!value) throw new Error('useToast must be used inside ToastProvider');
  return value.toast;
}

/** Radix's toast for the behaviour (timers, swipe, focus), Core-Styles' c-message colours for the look. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const toast = useCallback(
    (t: ToastInput) => setItems((all) => [...all, { ...t, id: Date.now() + Math.random() }]),
    [],
  );
  const value = useMemo(() => ({ toast }), [toast]);
  return (
    <ToastContext.Provider value={value}>
      <RadixToast.Provider swipeDirection="right" duration={6000}>
        {children}
        {items.map((item) => (
          <RadixToast.Root
            key={item.id}
            duration={item.durationMs}
            onOpenChange={(open) => {
              if (!open) setItems((all) => all.filter((i) => i.id !== item.id));
            }}
            className={clsx('dss-toast', `dss-toast--${item.type ?? 'info'}`)}
          >
            <RadixToast.Title className="dss-toast__title">{item.title}</RadixToast.Title>
            {item.description ? (
              <RadixToast.Description className="dss-toast__description">{item.description}</RadixToast.Description>
            ) : null}
            {item.action ? (
              <RadixToast.Action altText={item.action.label} asChild>
                <button
                  type="button"
                  className="c-button c-button--as-link dss-toast__action"
                  onClick={item.action.onClick}
                >
                  {item.action.label}
                </button>
              </RadixToast.Action>
            ) : null}
            <RadixToast.Close className="dss-toast__close" aria-label="Dismiss">
              ×
            </RadixToast.Close>
          </RadixToast.Root>
        ))}
        <RadixToast.Viewport className="dss-toast-viewport" label="Notifications" />
      </RadixToast.Provider>
    </ToastContext.Provider>
  );
}
