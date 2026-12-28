// Mirrors the pydantic models in src/api.py (also visible at /docs).

export type Kind = "semantic" | "episodic" | "procedural";
export type KindCounts = Record<Kind, number>;

export interface Memory {
  id: string;
  content: string;
  kind: Kind;
  scope: string;
  agent: string | null;
  created_at: string;
  score: number | null;
}

export interface Page<T, C> {
  items: T[];
  next_cursor: C | null;
}

export interface Project {
  scope: string;
  total: number;
  kinds: KindCounts;
  agents: string[];
  first_at: string;
  last_at: string;
}

export interface Integration {
  agent: string;
  memories: number;
  kinds: KindCounts;
  scopes: string[];
  tools: Record<string, number>;
  first_seen: string;
  last_seen: string;
}

export interface Activity {
  id: number;
  at: string;
  agent: string;
  tool: string;
  scope: string | null;
  detail: string | null;
  results: number | null;
}

export interface Overview {
  total: number;
  kinds: KindCounts;
  projects: number;
  integrations: number;
  recent_activity: Activity[];
}

export interface MemoryQuery {
  q?: string;
  scope?: string;
  kind?: Kind;
  agent?: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export interface User {
  id: string;
  email: string | null;
  name: string | null;
}

export interface Me {
  user: User;
  agent: string;
  auth: "none" | "token" | "oidc";
}

export interface AuthConfig {
  auth: Me["auth"];
  methods: ("oidc" | "token")[];
}

export interface ApiToken {
  id: string;
  name: string;
  agent: string;
  prefix: string;
  read_only: boolean;
  created_at: string;
  last_used_at: string | null;
}

async function request<T>(path: string, params: Record<string, unknown> = {}, init: RequestInit = {}): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  }
  const res = await fetch(query.size ? `${path}?${query}` : path, {
    ...init,
    // The server refuses cookie-authenticated writes without this header;
    // cross-site pages can't add it, so they can't act as you.
    headers: { "Content-Type": "application/json", "X-PM-CSRF": "1", ...init.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, body?.detail ?? res.statusText);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export const api = {
  overview: () => request<Overview>("/api/overview"),
  projects: () => request<Project[]>("/api/projects"),
  integrations: () => request<Integration[]>("/api/integrations"),
  memories: (query: MemoryQuery, cursor?: string | null, limit = 50) =>
    request<Page<Memory, string>>("/api/memories", { ...query, cursor, limit }),
  activity: (agent?: string, before?: number | null, limit = 50) =>
    request<Page<Activity, number>>("/api/activity", { agent, before, limit }),
  forget: (id: string) => request<void>(`/api/memories/${encodeURIComponent(id)}`, {}, { method: "DELETE" }),

  authConfig: () => request<AuthConfig>("/auth/config"),
  me: () => request<Me>("/api/me"),
  tokenLogin: (token: string) => request<void>("/auth/token-login", {}, { method: "POST", body: JSON.stringify({ token }) }),
  logout: () => request<void>("/auth/logout", {}, { method: "POST" }),

  tokens: () => request<ApiToken[]>("/api/tokens"),
  createToken: (body: { name: string; agent: string; read_only: boolean }) =>
    request<{ token: string; record: ApiToken }>("/api/tokens", {}, { method: "POST", body: JSON.stringify(body) }),
  revokeToken: (id: string) => request<void>(`/api/tokens/${encodeURIComponent(id)}`, {}, { method: "DELETE" }),
};
