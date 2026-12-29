const API_BASE = import.meta.env?.VITE_API_URL || "";

function expireSession(status, path) {
  if (status === 401 && path !== "/v1/auth/login" && path !== "/v1/auth/trial" && typeof window !== "undefined") {
    window.dispatchEvent(new Event("xinfu:unauthorized"));
  }
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function request(path, options = {}, token = "") {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!response.ok) {
    expireSession(response.status, path);
    let detail = "请求失败";
    const text = await response.text();
    try {
      const payload = JSON.parse(text);
      detail = payload.detail || detail;
    } catch {
      detail = text || detail;
    }
    if (Array.isArray(detail)) detail = detail.map((item) => item?.msg || item?.message || JSON.stringify(item)).join("；");
    else if (detail && typeof detail === "object") detail = detail.message || detail.error || JSON.stringify(detail);
    throw new ApiError(String(detail), response.status);
  }
  const contentType = response.headers.get("content-type") || "";
  return contentType.includes("application/json") ? response.json() : response;
}

export async function followAgentRun(runId, token, signal, onSnapshot) {
  try {
    const response = await request(`/v1/agent/runs/${encodeURIComponent(runId)}/stream`, { signal }, token);
    if (!response.body || !response.headers.get("content-type")?.includes("application/x-ndjson")) return null;
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) return null;
        pending += decoder.decode(value, { stream: true });
        let newline;
        while ((newline = pending.indexOf("\n")) >= 0) {
          const line = pending.slice(0, newline);
          pending = pending.slice(newline + 1);
          if (!line) continue;
          const snapshot = JSON.parse(line);
          onSnapshot?.(snapshot);
          if (snapshot.status !== "RUNNING") return snapshot;
        }
      }
    } finally {
      void reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  } catch (error) {
    if (signal?.aborted || error.status === 401) throw error;
    return null;
  }
}

export const authApi = {
  trial: () => request("/v1/auth/trial", { method: "POST" }),
  login: (username, password) => request("/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  }),
  me: (token) => request("/v1/auth/me", {}, token),
  logout: (token) => request("/v1/auth/logout", { method: "POST" }, token),
};

export async function fetchBlob(path, token) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) { expireSession(response.status, path); throw new ApiError("资源读取失败", response.status); }
  return response.blob();
}
