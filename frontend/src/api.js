/**
 * Centralized API & WebSocket client for Bushwood Stratton India.
 * - Production: reads VITE_API_BASE_URL (e.g. https://darwanian-models.onrender.com)
 * - Local dev: falls back to http://localhost:8050 when import.meta.env.DEV is true
 * - WebSocket: automatically uses WSS for https:// backends and WS for http://
 */

function resolveApiBaseUrl() {
  const configured = (import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/+$/, "");
  if (configured) {
    return configured;
  }
  if (import.meta.env.DEV) {
    return "http://localhost:8050";
  }
  throw new Error(
    "VITE_API_BASE_URL is not configured. Set VITE_API_BASE_URL in Vercel Environment Variables to your Render backend URL."
  );
}

export function getApiBaseUrl() {
  return resolveApiBaseUrl();
}

export function getWsUrl(path = "/ws") {
  const base = resolveApiBaseUrl();
  const wsBase = base.replace(/^https:\/\//i, "wss://").replace(/^http:\/\//i, "ws://");
  return `${wsBase}${path}`;
}

async function request(path, options = {}) {
  const base = resolveApiBaseUrl();
  const url = `${base}${path}`;
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
    });
  } catch (err) {
    throw new Error(`Cannot reach backend at ${url} (${err.message || "Network error"})`);
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const detail = (data && (data.detail || data.error)) || `HTTP ${response.status} ${response.statusText}`;
    throw new Error(`Backend error on ${path}: ${detail}`);
  }
  return data;
}

export const api = {
  getHealth: () => request("/health"),
  getState: () => request("/api/state"),
  connectKite: (api_key, access_token) =>
    request("/api/kite", { method: "POST", body: JSON.stringify({ api_key, access_token }) }),
  initPaper: (capital) =>
    request("/api/init-paper", { method: "POST", body: JSON.stringify({ capital }) }),
  runCycle: () => request("/api/run-cycle", { method: "POST" }),
  runCull: () => request("/api/cull", { method: "POST" }),
};

export function connectStateSocket(onMessage, onStatus) {
  let ws = null;
  let closed = false;

  function open() {
    if (closed) return;
    let url;
    try {
      url = getWsUrl("/ws");
    } catch (err) {
      onStatus?.({ connected: false, error: err.message });
      return;
    }

    ws = new WebSocket(url);
    ws.onopen = () => onStatus?.({ connected: true, url });
    ws.onmessage = (evt) => {
      try {
        const payload = JSON.parse(evt.data);
        onMessage?.(payload);
      } catch {
        // ignore malformed frames
      }
    };
    ws.onerror = () => onStatus?.({ connected: false, url, error: `WebSocket error on ${url}` });
    ws.onclose = () => {
      onStatus?.({ connected: false, url });
      if (!closed) {
        setTimeout(open, 5000);
      }
    };
  }

  open();
  return () => {
    closed = true;
    ws?.close();
  };
}
