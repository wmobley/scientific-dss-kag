import clsx from 'clsx';
import type { ButtonHTMLAttributes, ReactNode } from 'react';

import { Spinner } from './Spinner';

type Variant = 'primary' | 'secondary' | 'tertiary' | 'link' | 'danger';
type Size = 'normal' | 'small';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  /** Disables the button and shows a spinner while a request runs. */
  busy?: boolean;
  icon?: ReactNode;
}

/**
 * Core-Styles' c-button with its modifiers. One primary per view; `danger` is Core's secondary shape in the danger colour,
 * used only for Delete and Remove and never placed next to a primary.
 */
export function Button({
  variant = 'secondary',
  size = 'normal',
  busy = false,
  icon,
  className,
  children,
  disabled,
  type = 'button',
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={clsx(
        'c-button',
        variant === 'primary' && 'c-button--primary',
        variant === 'secondary' && 'c-button--secondary',
        variant === 'tertiary' && 'c-button--tertiary',
        variant === 'link' && 'c-button--as-link',
        variant === 'danger' && 'c-button--secondary dss-button--danger',
        size === 'small' && 'c-button--size-small',
        busy && 'c-button--is-busy',
        className,
      )}
      {...rest}
    >
      {busy ? <Spinner /> : icon}
      {children}
    </button>
  );
}
