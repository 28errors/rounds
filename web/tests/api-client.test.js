import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, getAccessToken, setAccessToken } from '../src/api/client.js';

const BASE = 'http://localhost:8000';

function reply(status, payload) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  };
}

describe('apiFetch', () => {
  let fetchMock;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken(null);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    setAccessToken(null);
  });

  it('sends the bearer token and includes credentials', async () => {
    fetchMock.mockResolvedValueOnce(reply(200, { id: 'u1', name: 'A Guard' }));
    setAccessToken('tok-1');

    const me = await apiFetch('/auth/me');

    expect(me).toEqual({ id: 'u1', name: 'A Guard' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE}/auth/me`);
    expect(init.method).toBe('GET');
    expect(init.credentials).toBe('include');
    expect(init.headers.Authorization).toBe('Bearer tok-1');
  });

  it('renews on 401 then retries the original request once', async () => {
    fetchMock
      .mockResolvedValueOnce(reply(401, { detail: 'token_expired' }))
      .mockResolvedValueOnce(reply(200, { access_token: 'tok-2', token_type: 'bearer', user: { id: 'u1' } }))
      .mockResolvedValueOnce(reply(200, { id: 'u1' }));

    setAccessToken('tok-1');
    const me = await apiFetch('/auth/me');

    expect(me).toEqual({ id: 'u1' });
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      `${BASE}/auth/me`,
      `${BASE}/auth/refresh`,
      `${BASE}/auth/me`,
    ]);
    fetchMock.mock.calls.forEach(([, init]) => expect(init.credentials).toBe('include'));
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBeUndefined();
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer tok-2');
    expect(getAccessToken()).toBe('tok-2');
  });

  it('reports an expired session when renewal fails', async () => {
    fetchMock
      .mockResolvedValueOnce(reply(401, { detail: 'token_expired' }))
      .mockResolvedValueOnce(reply(401, { detail: 'missing_refresh_token' }));

    const onExpired = vi.fn();
    window.addEventListener('rounds:session-expired', onExpired);
    setAccessToken('tok-1');

    let thrown = null;
    try {
      await apiFetch('/auth/me');
    } catch (err) {
      thrown = err;
    }
    window.removeEventListener('rounds:session-expired', onExpired);

    expect(thrown).toBeInstanceOf(ApiError);
    expect(thrown.status).toBe(401);
    expect(thrown.detail).toBe('token_expired');
    expect(onExpired).toHaveBeenCalledTimes(1);
    expect(getAccessToken()).toBeNull();
  });

  it('throws ApiError with the server detail for other failures', async () => {
    fetchMock.mockResolvedValueOnce(reply(422, { detail: 'invalid_payload' }));

    const err = await apiFetch('/incidents', { method: 'POST', body: { body: 'x' } }).catch((e) => e);

    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.detail).toBe('invalid_payload');
    expect(err.message).toBe('invalid_payload');
  });

  it('returns null for 204 responses', async () => {
    fetchMock.mockResolvedValueOnce({ ok: true, status: 204, json: async () => null });

    await expect(apiFetch('/auth/logout', { method: 'POST' })).resolves.toBeNull();
  });

  it('never touches localStorage or sessionStorage', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const getItem = vi.spyOn(Storage.prototype, 'getItem');
    fetchMock.mockResolvedValueOnce(reply(200, { id: 'u1' }));
    setAccessToken('tok-1');

    await apiFetch('/auth/me');

    expect(setItem).not.toHaveBeenCalled();
    expect(getItem).not.toHaveBeenCalled();
    setItem.mockRestore();
    getItem.mockRestore();
  });

  it('shares one refresh call between concurrent 401s (single-flight renew)', async () => {
    const calls = { me: 0, rounds: 0, refresh: 0 };
    fetchMock.mockImplementation(async (url) => {
      if (url === `${BASE}/auth/refresh`) {
        calls.refresh += 1;
        return reply(200, { access_token: 'tok-2', token_type: 'bearer', user: { id: 'u1' } });
      }
      if (url === `${BASE}/auth/me`) {
        calls.me += 1;
        return calls.me === 1 ? reply(401, { detail: 'token_expired' }) : reply(200, { id: 'u1' });
      }
      if (url === `${BASE}/rounds`) {
        calls.rounds += 1;
        return calls.rounds === 1 ? reply(401, { detail: 'token_expired' }) : reply(200, []);
      }
      throw new Error(`unexpected url ${url}`);
    });

    setAccessToken('tok-1');
    const [me, rounds] = await Promise.all([apiFetch('/auth/me'), apiFetch('/rounds')]);

    expect(me).toEqual({ id: 'u1' });
    expect(rounds).toEqual([]);
    expect(calls.refresh).toBe(1);
    expect(calls.me).toBe(2);
    expect(calls.rounds).toBe(2);
  });
});
