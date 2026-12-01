import { HttpResponse, http } from 'msw';
import { afterEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';

import { ApiError, api, request, setAuthHeaderSource } from './api';

afterEach(() => setAuthHeaderSource(null));

describe('request', () => {
  it('sends the sign-in header and JSON bodies', async () => {
    let seen: { auth: string | null; type: string | null; body: unknown } | null = null;
    server.use(
      http.post('/domains/vbd/ask', async ({ request: r }) => {
        seen = { auth: r.headers.get('authorization'), type: r.headers.get('content-type'), body: await r.json() };
        return HttpResponse.json({ ok: true });
      }),
    );
    setAuthHeaderSource(() => ({ name: 'authorization', value: 'Bearer t' }));
    await api.ask('vbd', 'q', 'plain');
    expect(seen).toEqual({ auth: 'Bearer t', type: 'application/json', body: { query: 'q', mode: 'plain' } });
  });

  it('turns {detail: {code, message, reasons}} into an ApiError and never clears the sign-in', async () => {
    server.use(
      http.post('/domains/vbd/publish', () =>
        HttpResponse.json(
          { detail: { code: 'not_ready', message: 'Not yet.', reasons: ['no benchmark run'] } },
          { status: 409 },
        ),
      ),
    );
    let asked = 0;
    setAuthHeaderSource(() => {
      asked += 1;
      return { name: 'authorization', value: 'Bearer t' };
    });
    const error = await api.publish('vbd').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: 'not_ready', message: 'Not yet.', reasons: ['no benchmark run'] });
    expect(asked).toBe(1); // the header source is still installed and was consulted, not cleared
  });

  it('gives a 401 without a body a generic code', async () => {
    server.use(http.get('/me', () => new HttpResponse(null, { status: 401 })));
    const error = (await request('/me').catch((e: unknown) => e)) as ApiError;
    expect(error.code).toBe('http_401');
    expect(error.message).toBe('Request failed (401)');
  });
});
