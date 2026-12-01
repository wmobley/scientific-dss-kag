/**
 * Tapis sign-in, the implicit flow the service is registered for (MINT's pattern, kept from service.js): send the
 * browser to Tapis's authorize page with this service's client id and a random `state`; Tapis returns to
 * /oauth2/callback with the token in the URL fragment; callback.ts checks the state and stores the token.
 * The `state` also carries the route to return to, so a person lands where they were.
 */
import { api } from '../api';

import { STATE_KEY } from './token-store';

function randomState(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

export function callbackUrl(): string {
  return `${window.location.origin}/oauth2/callback`;
}

/** Begin the Tapis sign-in; `returnTo` is a path inside the app (without the /app prefix). */
export async function beginTapisSignIn(returnTo: string) {
  const config = await api.authConfig();
  const state = randomState();
  try {
    window.sessionStorage.setItem(STATE_KEY, JSON.stringify({ state, returnTo }));
  } catch {
    // without storage the callback cannot be verified; it will say so
  }
  const params = new URLSearchParams({
    client_id: config.client_id,
    response_type: 'token',
    redirect_uri: callbackUrl(),
    state,
  });
  window.location.assign(`${config.authorize_url}?${params}`);
}

/** End the Tapis session too, so the next "Sign in with TACC" asks for credentials again. */
export async function endTapisSession() {
  try {
    const config = await api.authConfig();
    window.location.assign(config.logout_url);
  } catch {
    window.location.assign('/app/');
  }
}
