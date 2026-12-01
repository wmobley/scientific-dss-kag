import { Button, type ButtonProps } from '@/components/ui/Button';

/**
 * A destructive action that confirms in a dialog naming the thing. `window.confirm` is used on purpose: a modal dialog
 * component would inject inline styles the Content Security Policy forbids.
 */
export function ConfirmButton({
  message,
  onConfirm,
  ...rest
}: ButtonProps & { message: string; onConfirm: () => void }) {
  return (
    <Button
      variant="danger"
      {...rest}
      onClick={() => {
        if (window.confirm(message)) onConfirm();
      }}
    />
  );
}
