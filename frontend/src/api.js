let unauthorizedHandler = null;

/**
 * Register a callback invoked whenever any non-login API call returns HTTP 401.
 */
export function setUnauthorizedHandler(cb) {
  unauthorizedHandler = typeof cb === 'function' ? cb : null;
}

/**
 * Perform a same-origin JSON API request against `/api`.
 */
export async function api(path, options = {}) {
  const { headers, ...rest } = options;
  const res = await fetch(`./api${path}`, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(headers || {}) },
    ...rest,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== '/auth/login' && unauthorizedHandler) {
    unauthorizedHandler();
  }
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}
