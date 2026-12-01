/**
 * Where the sign-in lives. A Tapis token is kept in sessionStorage under the same key service.js used (`dss.tapisToken`):
 * this tab only, gone when it closes. Development sign-ins (a pasted token or a dev username on loopback) are kept in
 * memory only and are never written anywhere.
 */
import type { AuthHeader } from '../api';

export const TOKEN_KEY = 'dss.tapisToken';
export const STATE_KEY = 'dss.oauthState';
export const NOTICE_KEY = 'dss.signinNotice';

export type SignIn =
  { kind: 'tapis'; token: string } | { kind: 'pasted'; token: string } | { kind: 'dev'; username: string };

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function storedTapisToken(): string | null {
  return storage()?.getItem(TOKEN_KEY) ?? null;
}

export function storeTapisToken(token: string) {
  storage()?.setItem(TOKEN_KEY, token);
}

export function clearTapisToken() {
  storage()?.removeItem(TOKEN_KEY);
}

export function headerFor(signIn: SignIn | null): AuthHeader | null {
  if (!signIn) return null;
  if (signIn.kind === 'dev') return { name: 'x-dev-user', value: signIn.username };
  return { name: 'authorization', value: `Bearer ${signIn.token}` };
}

/** A one-time message for the sign-in page (callback errors), read once and removed. */
export function takeNotice(): string | null {
  const s = storage();
  const notice = s?.getItem(NOTICE_KEY) ?? null;
  s?.removeItem(NOTICE_KEY);
  return notice;
}

export function leaveNotice(message: string) {
  storage()?.setItem(NOTICE_KEY, message);
}

export function isLoopback(): boolean {
  return ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
}
