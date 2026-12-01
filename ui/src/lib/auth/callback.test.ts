import { describe, expect, it } from 'vitest';

import { finishCallback, handleCallback, isCallbackUrl } from './callback';
import { NOTICE_KEY, STATE_KEY, TOKEN_KEY } from './token-store';

function location(hash: string, pathname = '/oauth2/callback'): Location {
  return { pathname, hash, search: '' } as Location;
}

describe('the Tapis callback', () => {
  it('stores the token when the state matches and returns to the remembered route', () => {
    sessionStorage.setItem(STATE_KEY, JSON.stringify({ state: 'abc', returnTo: '/domains/vbd/explore/x-1' }));
    const result = handleCallback(location('#access_token=tok&state=abc&expires_in=3600'), sessionStorage);
    expect(result.ok).toBe(true);
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe('tok');
    expect(sessionStorage.getItem(STATE_KEY)).toBeNull();
    const calls: string[] = [];
    finishCallback(result, {
      replaceState: (_s: unknown, _t: string, url: string) => calls.push(url),
    } as unknown as History);
    expect(calls).toEqual(['/app/domains/vbd/explore/x-1']);
  });

  it('refuses a token whose state does not match and leaves a notice', () => {
    sessionStorage.setItem(STATE_KEY, JSON.stringify({ state: 'abc', returnTo: '/' }));
    const result = handleCallback(location('#access_token=tok&state=other'), sessionStorage);
    expect(result.ok).toBe(false);
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(sessionStorage.getItem(NOTICE_KEY)).toMatch(/state mismatch/);
  });

  it('cannot be replayed: the second run finds no state and fails', () => {
    sessionStorage.setItem(STATE_KEY, JSON.stringify({ state: 'abc', returnTo: '/' }));
    expect(handleCallback(location('#access_token=tok&state=abc'), sessionStorage).ok).toBe(true);
    sessionStorage.removeItem(TOKEN_KEY);
    expect(handleCallback(location('#access_token=tok&state=abc'), sessionStorage).ok).toBe(false);
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it('reports a provider error and never follows an external return route', () => {
    sessionStorage.setItem(STATE_KEY, JSON.stringify({ state: 'abc', returnTo: 'https://evil.example/' }));
    const result = handleCallback(location('#error=access_denied&state=abc'), sessionStorage);
    expect(result.message).toMatch(/access_denied/);
    expect(result.returnTo).toBe('/');
  });

  it('recognises only the callback path', () => {
    expect(isCallbackUrl(location('', '/oauth2/callback/'))).toBe(true);
    expect(isCallbackUrl(location('', '/app/'))).toBe(false);
  });
});
