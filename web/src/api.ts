import type { User } from "./lib/types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** fetch wrapper: same-origin cookies, CSRF header on every unsafe request. */
export function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (method !== "GET" && method !== "HEAD") headers.set("x-qc-csrf", "1");
  return fetch(path, { ...init, method, headers, credentials: "same-origin" });
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { error?: string; detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (body.error) return body.error;
  } catch {
    /* not JSON */
  }
  return `Request failed (${res.status})`;
}

export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await apiFetch(path, signal ? { signal } : {});
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return (await res.json()) as T;
}

export async function fetchMe(): Promise<User | null> {
  const res = await apiFetch("/bff/me");
  if (res.status === 401) return null;
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return (await res.json()) as User;
}

export async function login(email: string, password: string): Promise<User> {
  const res = await apiFetch("/bff/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (res.status === 401) throw new ApiError(401, "Invalid email or password.");
  if (!res.ok) throw new ApiError(res.status, "The service is unavailable. Try again shortly.");
  return (await res.json()) as User;
}

export async function logout(): Promise<void> {
  await apiFetch("/bff/logout", { method: "POST" });
}

export async function openChatStream(
  body: { question: string; mode: string; store: string; top_k: number },
  signal: AbortSignal,
): Promise<Response> {
  const res = await apiFetch("/api/chat/stream", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  if (!res.body) throw new ApiError(502, "The response had no body.");
  return res;
}
