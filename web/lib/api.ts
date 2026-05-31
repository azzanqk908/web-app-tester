// Client-side helpers that hit the FastAPI backend through Next.js rewrites.
// The Anthropic API key is stored in localStorage and forwarded as a header
// on every request that needs it. The server never persists it (except, for
// queued jobs, encrypted on the job row until the job finishes).

export const API_KEY_STORAGE = "anthropic_api_key";
export const ACCESS_TOKEN_STORAGE = "access_token";
const HEADER_NAME = "X-Anthropic-API-Key";
const ACCESS_HEADER_NAME = "X-Access-Token";

export function getStoredApiKey(): string | null {
  if (typeof window === "undefined") return null;
  const v = window.localStorage.getItem(API_KEY_STORAGE);
  return v ? v.trim() : null;
}

export function setStoredApiKey(key: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(API_KEY_STORAGE, key.trim());
}

export function clearStoredApiKey(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(API_KEY_STORAGE);
}

export function getStoredAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  const v = window.localStorage.getItem(ACCESS_TOKEN_STORAGE);
  return v ? v.trim() : null;
}

export function setStoredAccessToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(ACCESS_TOKEN_STORAGE, token.trim());
}

export function clearStoredAccessToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(ACCESS_TOKEN_STORAGE);
}

function authHeaders(extra?: HeadersInit): HeadersInit {
  const key = getStoredApiKey();
  const token = getStoredAccessToken();
  const base: Record<string, string> = {};
  if (key) base[HEADER_NAME] = key;
  if (token) base[ACCESS_HEADER_NAME] = token;
  return { ...base, ...(extra as Record<string, string> | undefined) };
}

// Direct browser navigations (PDF download, SSE stream, screenshots) can't
// carry the access-token header, so the token rides as a query param instead.
function withAccessToken(path: string): string {
  const token = getStoredAccessToken();
  if (!token) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}access_token=${encodeURIComponent(token)}`;
}

export type JobSummary = {
  id: string;
  title: string;
  target_url: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress_pct: number;
  created_at: string;
  finished_at: string | null;
  error: string | null;
  has_pdf: boolean;
  cost_usd: number | null;
  model?: string | null;
};

export type ChatMessage = {
  id: number;
  role: "user" | "assistant";
  content: string;
  cost_usd: number | null;
  created_at: string;
};

export type RoleSpec = {
  label: string;
  username: string;
  password: string;
};

export type JobDetail = JobSummary & {
  brief: string | null;
  test_notes: string | null;
  roles: RoleSpec[];
  docs: string[];
};

export type JobEvent = {
  id: number;
  ts: string;
  kind: string;
  payload: Record<string, unknown>;
};

export type ApplicationRole = {
  id: number;
  label: string;
  username: string;
  sort_order: number;
};

export type ApplicationDoc = {
  id: number;
  filename: string;
  size_bytes: number;
  uploaded_at: string;
};

export type LastJobBrief = {
  id: string;
  status: JobSummary["status"];
  created_at: string;
  finished_at: string | null;
  has_pdf: boolean;
};

export type ApplicationSummary = {
  id: string;
  name: string;
  target_url: string;
  brief: string | null;
  created_at: string;
  updated_at: string;
  role_count: number;
  doc_count: number;
  last_job: LastJobBrief | null;
};

export type ApplicationDetail = ApplicationSummary & {
  roles: ApplicationRole[];
  docs: ApplicationDoc[];
};

async function asJson<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = body.detail || body.error || JSON.stringify(body);
    } catch {}
    throw new Error(`${resp.status}: ${detail}`);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  async listJobs() {
    return asJson<JobSummary[]>(
      await fetch("/api/jobs", { headers: authHeaders() })
    );
  },
  async getJob(id: string) {
    return asJson<JobDetail>(
      await fetch(`/api/jobs/${id}`, { headers: authHeaders() })
    );
  },
  async submitJob(formData: FormData) {
    return asJson<JobSummary>(
      await fetch("/api/jobs", {
        method: "POST",
        headers: authHeaders(),
        body: formData,
      })
    );
  },
  pdfUrl(jobId: string) {
    return withAccessToken(`/api/jobs/${jobId}/pdf`);
  },
  streamUrl(jobId: string) {
    return withAccessToken(`/api/jobs/${jobId}/stream`);
  },
  async listEvents(jobId: string, afterId = 0) {
    return asJson<JobEvent[]>(
      await fetch(`/api/jobs/${jobId}/events?after_id=${afterId}`, {
        headers: authHeaders(),
      })
    );
  },

  // applications
  async listApplications() {
    return asJson<ApplicationSummary[]>(
      await fetch("/api/applications", { headers: authHeaders() })
    );
  },
  async getApplication(id: string) {
    return asJson<ApplicationDetail>(
      await fetch(`/api/applications/${id}`, { headers: authHeaders() })
    );
  },
  async createApplication(form: FormData) {
    return asJson<ApplicationDetail>(
      await fetch("/api/applications", {
        method: "POST",
        headers: authHeaders(),
        body: form,
      })
    );
  },
  async updateApplication(id: string, form: FormData) {
    return asJson<ApplicationDetail>(
      await fetch(`/api/applications/${id}`, {
        method: "PATCH",
        headers: authHeaders(),
        body: form,
      })
    );
  },
  async deleteApplication(id: string) {
    return asJson<{ ok: boolean }>(
      await fetch(`/api/applications/${id}`, {
        method: "DELETE",
        headers: authHeaders(),
      })
    );
  },
  async listAppJobs(id: string) {
    return asJson<JobSummary[]>(
      await fetch(`/api/applications/${id}/jobs`, { headers: authHeaders() })
    );
  },
  async runFromApplication(id: string, body: { title?: string; test_notes?: string; model?: string }) {
    return asJson<JobSummary>(
      await fetch(`/api/jobs/from-application/${id}`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(body),
      })
    );
  },
  async retryAnalysis(jobId: string) {
    return asJson<JobSummary>(
      await fetch(`/api/jobs/${jobId}/retry-analysis`, {
        method: "POST",
        headers: authHeaders(),
      })
    );
  },
  async rebuildPdf(jobId: string) {
    return asJson<JobSummary>(
      await fetch(`/api/jobs/${jobId}/rebuild-pdf`, {
        method: "POST",
        headers: authHeaders(),
      })
    );
  },

  // chat
  async listChat(jobId: string) {
    return asJson<ChatMessage[]>(
      await fetch(`/api/jobs/${jobId}/chat`, { headers: authHeaders() })
    );
  },
  async sendChat(jobId: string, message: string) {
    return asJson<ChatMessage>(
      await fetch(`/api/jobs/${jobId}/chat`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ message }),
      })
    );
  },
};
