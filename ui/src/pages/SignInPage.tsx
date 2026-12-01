import { useState, type FormEvent } from 'react';
import { useLocation } from 'react-router-dom';

import { PageTitle } from '@/components/common/PageTitle';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Disclosure } from '@/components/ui/Disclosure';
import { TextField } from '@/components/ui/Field';
import { Message } from '@/components/ui/Message';
import { isLoopback } from '@/lib/auth/token-store';
import { useAuth } from '@/lib/auth/useAuth';

export function SignInPage() {
  const { notice, signInWithTacc, signInLocally, status } = useAuth();
  const location = useLocation();
  const [token, setToken] = useState('');
  const [user, setUser] = useState('');
  const [starting, setStarting] = useState(false);

  const start = async () => {
    setStarting(true);
    try {
      await signInWithTacc(location.pathname + location.search);
    } finally {
      setStarting(false);
    }
  };
  const useToken = (ev: FormEvent) => {
    ev.preventDefault();
    if (token.trim()) void signInLocally({ kind: 'pasted', token: token.trim() });
  };
  const useDev = (ev: FormEvent) => {
    ev.preventDefault();
    if (user.trim()) void signInLocally({ kind: 'dev', username: user.trim() });
  };

  return (
    <div className="mx-auto w-full max-w-[480px]">
      <PageTitle text="Sign in" lede="This service signs you in with your TACC account through Tapis." />
      <Card className="mt-lg">
        {notice ? <Message type="error">{notice}</Message> : null}
        <Button variant="primary" onClick={() => void start()} busy={starting || status === 'checking'}>
          Sign in with TACC
        </Button>
        {isLoopback() ? (
          <Disclosure summary="Local development" size="small">
            <p className="dss-small dss-muted">Only for running the service locally without the TACC sign-in.</p>
            <form onSubmit={useToken} className="dss-form-row mt-sm">
              <TextField
                label="Tapis access token (portals tenant)"
                type="password"
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
              <Button type="submit">Use token</Button>
            </form>
            <form onSubmit={useDev} className="dss-form-row mt-sm">
              <TextField
                label="Development username (DSS_AUTH_MODE=dev, loopback only)"
                autoComplete="off"
                value={user}
                onChange={(e) => setUser(e.target.value)}
              />
              <Button type="submit">Use</Button>
            </form>
          </Disclosure>
        ) : null}
      </Card>
    </div>
  );
}
