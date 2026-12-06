// A small client for the pooltrace HTTP API (doc/reference/http-api.md). Request bodies are
// typed from the generated OpenAPI types; most responses are free-form JSON in the schema,
// so their shapes are described in types.ts.
import type { components } from "./api-types";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export class Api {
  constructor(
    readonly token: string,
    readonly base = "",
    private readonly fetcher: typeof fetch = (...args) => fetch(...args),
  ) {}

  /** A URL with the token as a query parameter, for <img> and WebSocket. */
  url(path: string, query: Record<string, string | number | undefined> = {}): string {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined) params.set(key, String(value));
    }
    params.set("token", this.token);
    return `${this.base}${path}?${params.toString()}`;
  }

  /** The WebSocket address of a path, on the page's own host. */
  socketUrl(path: string, location: Location): string {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    return `${scheme}//${location.host}${this.url(path)}`;
  }

  get<T>(path: string): Promise<T> {
    return this.request<T>("GET", path);
  }

  put<T>(path: string, body?: unknown): Promise<T> {
    return this.request<T>("PUT", path, body);
  }

  post<T>(path: string, body?: unknown): Promise<T> {
    return this.request<T>("POST", path, body);
  }

  delete<T>(path: string): Promise<T> {
    return this.request<T>("DELETE", path);
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.token}` };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await this.fetcher(`${this.base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      let detail = response.statusText;
      try {
        const parsed = (await response.json()) as { detail?: unknown };
        if (typeof parsed.detail === "string") detail = parsed.detail;
        else if (parsed.detail !== undefined) detail = JSON.stringify(parsed.detail);
      } catch {
        // Not JSON.
      }
      throw new ApiError(response.status, detail);
    }
    return (await response.json()) as T;
  }
}

/** Whether the server accepts the token: true, false (401), or an error for anything else. */
export async function tokenAccepted(api: Api): Promise<boolean> {
  try {
    await api.get("/api/status");
    return true;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return false;
    throw error;
  }
}
