import { createContext, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';

import { ApiError, api, setAuthHeaderSource } from '../api';
import type { Me } from '../api-types';

import { beginTapisSignIn, endTapisSession } from './oauth2';
import { clearTapisToken, headerFor, isLoopback, storedTapisToken, takeNotice, type SignIn } from './token-store';

export type AuthStatus = 'checking' | 'signed-out' | 'no-access' | 'ready';

export interface AuthState {
  status: AuthStatus;
  me: Me | null;
  /** The one-time message for the sign-in page (a callback error, or a refused development sign-in). */
  notice: string | null;
  /** True for a pasted token or a dev username: there is no Tapis session to end. */
  local: boolean;
  signInWithTacc: (returnTo: string) => Promise<void>;
  signInLocally: (signIn: SignIn) => Promise<void>;
  signOut: () => Promise<void>;
  isAdminOf: (projectId: string) => boolean;
}

export const AuthContext = createContext<AuthState | null>(null);

/**
 * Decides which of the four states the page is in and owns the sign-in. The 401 rule is service.js's, no wider: a
 * stored Tapis token is cleared only when `GET /me` fails with 401 at start, never for a development sign-in, and never
 * by any other call.
 */
export function AuthProvider({ children, initialSignIn }: { children: ReactNode; initialSignIn?: SignIn | null }) {
  const [signIn, setSignIn] = useState<SignIn | null>(() => {
    if (initialSignIn !== undefined) return initialSignIn;
    const devUser = isLoopback() ? new URLSearchParams(window.location.search).get('as') : null;
    if (devUser) return { kind: 'dev', username: devUser };
    const token = storedTapisToken();
    return token ? { kind: 'tapis', token } : null;
  });
  const [status, setStatus] = useState<AuthStatus>(signIn ? 'checking' : 'signed-out');
  const [me, setMe] = useState<Me | null>(null);
  const [notice, setNotice] = useState<string | null>(() => takeNotice());

  // api.ts asks here for the header on every request.
  useEffect(() => {
    setAuthHeaderSource(() => headerFor(signIn));
    return () => setAuthHeaderSource(null);
  }, [signIn]);

  const check = useCallback(async (current: SignIn | null) => {
    if (!current) {
      setMe(null);
      setStatus('signed-out');
      return false;
    }
    setStatus('checking');
    try {
      const who = await api.me();
      setMe(who);
      setStatus(who.has_access ? 'ready' : 'no-access');
      return true;
    } catch (error) {
      setMe(null);
      if (error instanceof ApiError && error.status === 401) {
        if (current.kind === 'tapis') clearTapisToken(); // expired or revoked
        setSignIn(null);
        setNotice(current.kind === 'tapis' ? null : 'That sign-in was not accepted.');
      } else {
        setNotice(error instanceof Error ? error.message : String(error));
      }
      setStatus('signed-out');
      return false;
    }
  }, []);

  useEffect(() => {
    void check(signIn);
    // Only the initial sign-in and later explicit sign-ins run the check; `check` is stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const signInLocally = useCallback(
    async (next: SignIn) => {
      setSignIn(next);
      setNotice(null);
      setAuthHeaderSource(() => headerFor(next));
      await check(next);
    },
    [check],
  );

  const signInWithTacc = useCallback(async (returnTo: string) => {
    setNotice(null);
    await beginTapisSignIn(returnTo);
  }, []);

  const signOut = useCallback(async () => {
    const wasTapis = signIn?.kind === 'tapis';
    clearTapisToken();
    setSignIn(null);
    setMe(null);
    setStatus('signed-out');
    if (wasTapis) await endTapisSession();
  }, [signIn]);

  const value = useMemo<AuthState>(
    () => ({
      status,
      me,
      notice,
      local: signIn !== null && signIn.kind !== 'tapis',
      signInWithTacc,
      signInLocally,
      signOut,
      isAdminOf: (projectId) => me?.projects?.[projectId] === 'admin',
    }),
    [status, me, notice, signIn, signInWithTacc, signInLocally, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
