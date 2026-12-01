import { describe, expect, it } from 'vitest';

import { ApiError } from './api';
import { explain } from './errors';

describe('explain', () => {
  it('maps every known code to a message and, where it exists, an action', () => {
    for (const code of [
      'daily_limit',
      'busy',
      'quota',
      'index_not_ready',
      'search_unavailable',
      'models_unavailable',
      'not_ready',
      'not_retryable',
      'not_pdf',
      'too_large',
      'cross_site',
      'not_found',
      'not_allowed',
      'exists',
      'invalid',
      'http_401',
      'http_403',
      'http_422',
    ]) {
      const e = explain(new ApiError(400, code, 'server text'));
      expect(e.title, code).not.toBe('Something went wrong');
      expect(e.message.length, code).toBeGreaterThan(0);
    }
    expect(explain(new ApiError(503, 'search_unavailable', 'x')).action).toMatch(/minute/);
    expect(
      explain(new ApiError(429, 'daily_limit', 'The daily in-depth limit is reached; use plain mode.')).action,
    ).toMatch(/Plain mode/);
  });

  it('falls back to the server text for unknown codes and keeps the reasons', () => {
    const e = explain(new ApiError(409, 'something_new', 'The server said so.', ['one', 'two']));
    expect(e.title).toBe('Something went wrong');
    expect(e.message).toBe('The server said so.');
    expect(e.reasons).toEqual(['one', 'two']);
  });

  it('names a network failure', () => {
    expect(explain(new TypeError('Failed to fetch')).title).toBe('No connection');
  });
});
