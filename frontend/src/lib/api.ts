import type { ApiErrorBody, RunEvent } from "./types";

const TOKEN_KEY = "analyst.token";
const USER_KEY = "analyst.user";

export class ApiError extends Error {
  constructor(
    public status: number,
    public body: ApiErrorBody,
    public requestId?: string,
  ) {
    super(body.message);
  }
}

export const session = {
  get token() {
    return typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY);
  },
  get user(): { user_id: string; role: string } | null {
    if (typeof window === "undefined") return null;
    const raw = window.localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  },
  set(token: string, user: { user_id: string; role: string }) {
    window.localStorage.setItem(TOKEN_KEY, token);
    window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear() {
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
  },
};

function headers(json = true): HeadersInit {
  const h: Record<string, string> = {};
  if (json) h["Content-Type"] = "application/json";
  if (session.token) h["Authorization"] = `Bearer ${session.token}`;
  return h;
}

async function handle<T>(res: Response): Promise<T> {
  if (res.ok) return (await res.json()) as T;
  let body: ApiErrorBody = { code: "http_error", message: `Request failed (${res.status})` };
  try {
    const parsed = await res.json();
    body = parsed.error ?? body;
  } catch {
    /* non-JSON error */
  }
  if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    session.clear();
    window.location.replace("/login");
  }
  throw new ApiError(res.status, body, res.headers.get("x-request-id") ?? undefined);
}

export const api = {
  get: <T>(path: string) => fetch(`/api${path}`, { headers: headers(false), cache: "no-store" }).then(handle<T>),
  post: <T>(path: string, body?: unknown) =>
    fetch(`/api${path}`, { method: "POST", headers: headers(), body: body ? JSON.stringify(body) : undefined }).then(
      handle<T>,
    ),
  put: <T>(path: string, body: unknown) =>
    fetch(`/api${path}`, { method: "PUT", headers: headers(), body: JSON.stringify(body) }).then(handle<T>),

  /** Download a protected file (bearer auth) and save it. */
  async download(path: string, filename: string) {
    const res = await fetch(path, { headers: headers(false) });
    if (!res.ok) await handle(res);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  },

  /** POST + server-sent events (EventSource cannot POST or send auth headers). */
  async stream(path: string, body: unknown, onEvent: (e: RunEvent) => void, signal?: AbortSignal) {
    const res = await fetch(`/api${path}`, {
      method: "POST",
      headers: { ...headers(), Accept: "text/event-stream" },
      body: JSON.stringify(body),
      signal,
    });
    if (!res.ok || !res.body) await handle(res);
    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx: number;
      while ((idx = buffer.indexOf("\n\n")) >= 0) {
        const chunk = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const data = chunk
          .split("\n")
          .filter((l) => l.startsWith("data: "))
          .map((l) => l.slice(6))
          .join("\n");
        if (data) onEvent(JSON.parse(data));
      }
    }
  },
};

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.body.message;
  if (e instanceof Error) return e.message;
  return "Unexpected error";
}
