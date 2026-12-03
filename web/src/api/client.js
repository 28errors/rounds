const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

let accessToken = null;

export function setAccessToken(token) {
  accessToken = token || null;
}

export function getAccessToken() {
  return accessToken;
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

let renewInFlight = null;

async function renew() {
  // Single-flight: concurrent 401s (StrictMode double-mount in dev, parallel dashboard
  // polls) must share ONE refresh call, because parallel rotations would present a consumed
  // token and trip reuse detection, revoking the whole session chain.
  if (!renewInFlight) {
    renewInFlight = (async () => {
      try {
        const result = await apiFetch('/auth/refresh', { method: 'POST', skipAuth: true });
        if (result && result.access_token) {
          setAccessToken(result.access_token);
          return result.access_token;
        }
        return null;
      } catch {
        return null;
      } finally {
        renewInFlight = null;
      }
    })();
  }
  return renewInFlight;
}

export async function apiFetch(path, { method = 'GET', body, skipAuth = false, retried = false } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (accessToken && !skipAuth) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    credentials: 'include',
    body: body ? JSON.stringify(body) : undefined,
  });

  if (response.status === 401 && !skipAuth && !retried) {
    const renewed = await renew();
    if (renewed) {
      return apiFetch(path, { method, body, retried: true });
    }
    setAccessToken(null);
    window.dispatchEvent(new Event('rounds:session-expired'));
  }

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(response.status, payload ? payload.detail : null);
  }

  if (response.status === 204) return null;
  return response.json().catch(() => null);
}
