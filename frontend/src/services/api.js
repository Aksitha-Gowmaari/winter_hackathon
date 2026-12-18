/**
 * MistMap Backend API Service
 * Compatible with backend REST endpoints without requiring AWS SDK or Location Service keys.
 */

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '');

export function isBackendConfigured() {
  return Boolean(API_BASE_URL);
}

async function requestJson(path, options = {}) {
  if (!API_BASE_URL) {
    throw new Error('VITE_API_BASE_URL is not configured');
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    throw new Error(`API request failed (${response.status}): ${path}`);
  }

  return response.json();
}

export function getGrid(params = {}) {
  const qs = new URLSearchParams(params).toString();
  return requestJson(`/grid${qs ? `?${qs}` : ''}`);
}

export function getRisk(params = {}) {
  const qs = new URLSearchParams(params).toString();
  return requestJson(`/risk${qs ? `?${qs}` : ''}`);
}

export function getForecast(params = {}) {
  const qs = new URLSearchParams(params).toString();
  return requestJson(`/forecast${qs ? `?${qs}` : ''}`);
}

export function getAlerts(params = {}) {
  const qs = new URLSearchParams(params).toString();
  return requestJson(`/alerts${qs ? `?${qs}` : ''}`);
}

export function subscribe(payload) {
  return requestJson('/subscribe', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function scoreRoute(payload) {
  return requestJson('/score-route', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}
