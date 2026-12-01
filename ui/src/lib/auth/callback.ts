/**
 * Runs once in main.tsx, before React mounts, when the page is /oauth2/callback: reads the token from the fragment,
 * checks the `state`, stores the token, and rewrites the address to the app route the person came from. Doing this
 * before React means StrictMode's double effects cannot consume the state twice, and the token never stays in the
 * address bar or history.
 */
import { STATE_KEY, leaveNotice, storeTapisToken } from './token-store';

export const APP_BASE = '/app';

export function isCallbackUrl(location: Location = window.location): boolean {
  return location.pathname.replace(/\/+$/, '') === '/oauth2/callback';
}

function safeReturnTo(value: unknown): string {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//')) return '/';
  return value;
}

export interface CallbackResult {
  ok: boolean;
  message: string | null;
  returnTo: string;
}

export function handleCallback(
  location: Location = window.location,
  storage: Storage | null = safeStorage(),
): CallbackResult {
  const hash = new URLSearchParams(location.hash.replace(/^#/, ''));
  const query = new URLSearchParams(location.search);
  const get = (k: string) => hash.get(k) || query.get(k);
  const token = get('access_token');
  const state = get('state');
  const error = get('error');

  type Expected = { state?: string; returnTo?: string };
  let expected: Expected | null = null;
  try {
    const parsed: unknown = JSON.parse(storage?.getItem(STATE_KEY) ?? 'null');
    expected = parsed && typeof parsed === 'object' ? (parsed as Expected) : null;
  } catch {
    expected = null;
  }
  storage?.removeItem(STATE_KEY);
  const returnTo = safeReturnTo(expected?.returnTo);

  let message: string | null = null;
  if (error) message = `Sign-in was not completed (${error}).`;
  else if (!token) message = 'Sign-in returned no token; please try again.';
  else if (!expected?.state || state !== expected.state)
    message = 'Sign-in could not be verified (state mismatch); please try again.';

  if (message) leaveNotice(message);
  else if (token) storeTapisToken(token);
  return { ok: !message, message, returnTo };
}

/** Replace the callback address with the app route, dropping the fragment and the token with it. */
export function finishCallback(result: CallbackResult, history: History = window.history) {
  const target = `${APP_BASE}${result.returnTo === '/' ? '/' : result.returnTo}`;
  history.replaceState(null, '', target);
}

function safeStorage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}
