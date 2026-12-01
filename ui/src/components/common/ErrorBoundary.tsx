import { Component, type ErrorInfo, type ReactNode } from 'react';

import { Button } from '@/components/ui/Button';
import { Message } from '@/components/ui/Message';

interface State {
  error: Error | null;
  copied: boolean;
}

/** Per-route boundary with a "copy details" button, so a bug report carries the route, the time and the error. */
export class ErrorBoundary extends Component<{ children: ReactNode; label?: string }, State> {
  state: State = { error: null, copied: false };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('interface error', error, info.componentStack);
  }

  details() {
    const e = this.state.error;
    return [
      `route: ${window.location.pathname}`,
      `time: ${new Date().toISOString()}`,
      `error: ${e?.name}: ${e?.message}`,
      e?.stack ?? '',
    ].join('\n');
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <Message type="error">
        <strong>This part of the page failed to render.</strong> Reload the page; if it happens again, copy the details
        into a bug report.
        <div className="mt-sm flex gap-sm">
          <Button size="small" onClick={() => window.location.reload()}>
            Reload
          </Button>
          <Button
            size="small"
            variant="tertiary"
            onClick={() => {
              void navigator.clipboard?.writeText(this.details()).then(() => this.setState({ copied: true }));
            }}
          >
            {this.state.copied ? 'Copied' : 'Copy details'}
          </Button>
        </div>
      </Message>
    );
  }
}
