import type { Session } from "./types";

export const API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
const MATCH = "/api/matches/demo";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; token?: string; signal?: AbortSignal } = {},
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method || "GET",
    headers: {
      "Content-Type": "application/json",
      ...(options.token ? { Authorization: `Bearer ${options.token}` } : {}),
    },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  });
  if (!response.ok) {
    let message = "Something went wrong. Please try again.";
    try {
      const data = await response.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail))
        message = data.detail
          .map((entry: { msg: string }) => entry.msg)
          .join(". ");
    } catch {
      /* the generic message is useful for non-JSON errors */
    }
    throw new ApiError(response.status, message);
  }
  return response.json() as Promise<T>;
}

export function matchRequest<T>(
  path = "",
  options?: Parameters<typeof request<T>>[1],
): Promise<T> {
  return request<T>(`${MATCH}${path}`, options);
}

export function socketUrl(since: number): string {
  const base = API_BASE || window.location.origin;
  const url = new URL("/ws", base);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.search = new URLSearchParams({
    matchId: "demo",
    since: String(since),
  }).toString();
  return url.href;
}

export function readSession(): Session | null {
  try {
    return JSON.parse(
      localStorage.getItem("krikbuzz-session") || "null",
    ) as Session | null;
  } catch {
    return null;
  }
}

export function saveSession(session: Session | null) {
  if (session)
    localStorage.setItem("krikbuzz-session", JSON.stringify(session));
  else localStorage.removeItem("krikbuzz-session");
}
