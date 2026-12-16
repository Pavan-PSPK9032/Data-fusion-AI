import type {
  AdminOverview,
  AnalysisSummary,
  AnalyticsResult,
  ColumnProfile,
  Dataset,
  DatasetDetail,
  ETLJob,
  ForecastResult,
  InsightsResult,
  InspectResult,
  IntegrationSuggestion,
  Paginated,
  QualityReport,
  ReportItem,
  VisualizationBundle,
} from "./types";

const TOKEN_KEY = "datafusion_token";
const USER_KEY = "datafusion_user";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}
export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}
export function getStoredUser(): any | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}
export function setStoredUser(user: any | null) {
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  else localStorage.removeItem(USER_KEY);
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

type Options = {
  method?: string;
  body?: any;
  formData?: FormData;
  auth?: boolean;
  signal?: AbortSignal;
};

async function request<T>(path: string, options: Options = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (options.auth !== false && token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  const res = await fetch(path, {
    method: options.method || (body ? "POST" : "GET"),
    headers,
    body,
    signal: options.signal,
  });
  if (res.status === 204) return undefined as T;
  let payload: any = null;
  const text = await res.text();
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = text;
  }
  if (!res.ok) {
    let detail = payload?.detail ?? payload?.message ?? `Request failed (${res.status})`;
    if (Array.isArray(detail)) detail = detail.map((d: any) => d.msg || JSON.stringify(d)).join("; ");
    if (typeof detail !== "string") detail = JSON.stringify(detail);
    if (res.status === 401 && options.auth !== false) {
      setToken(null);
      setStoredUser(null);
      window.dispatchEvent(new Event("datafusion:unauthorized"));
    }
    throw new ApiError(detail, res.status);
  }
  return payload as T;
}

function qs(params: Record<string, any>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") search.set(k, String(v));
  });
  const s = search.toString();
  return s ? `?${s}` : "";
}

export const api = {
  // Auth
  register: (body: { email: string; password: string; full_name: string; organization?: string }) =>
    request<{ access_token: string; user: any }>("/api/auth/register", { method: "POST", body, auth: false }),
  login: (body: { email: string; password: string }) =>
    request<{ access_token: string; user: any }>("/api/auth/login", { method: "POST", body, auth: false }),
  me: () => request<any>("/api/auth/me"),
  updateMe: (body: { full_name?: string; organization?: string }) => request<any>("/api/auth/me", { method: "PATCH", body }),
  changePassword: (body: { current_password: string; new_password: string }) =>
    request<{ message: string }>("/api/auth/change-password", { method: "POST", body }),

  // Files & datasets
  inspect: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<InspectResult>("/api/files/inspect", { method: "POST", formData: fd });
  },
  upload: (file: File, fields: { name?: string; sheet_name?: string; table_index?: string; table_name?: string }, onProgress?: (pct: number) => void) =>
    new Promise<{ dataset: any; job: ETLJob; warnings: string[] }>((resolve, reject) => {
      const fd = new FormData();
      fd.append("file", file);
      Object.entries(fields).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "") fd.append(k, v);
      });
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/datasets/upload");
      const token = getToken();
      if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onProgress) onProgress(Math.round((ev.loaded / ev.total) * 100));
      };
      xhr.onload = () => {
        let payload: any = null;
        try {
          payload = xhr.responseText ? JSON.parse(xhr.responseText) : null;
        } catch {
          payload = xhr.responseText;
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(payload);
        else {
          let detail = payload?.detail ?? `Upload failed (${xhr.status})`;
          if (Array.isArray(detail)) detail = detail.map((d: any) => d.msg || JSON.stringify(d)).join("; ");
          if (xhr.status === 401) window.dispatchEvent(new Event("datafusion:unauthorized"));
          reject(new ApiError(String(detail), xhr.status));
        }
      };
      xhr.onerror = () => reject(new ApiError("Network error during upload.", 0));
      xhr.send(fd);
    }),
  listDatasets: (params: Record<string, any> = {}) => request<Paginated<Dataset>>(`/api/datasets${qs(params)}`),
  getDataset: (id: string) => request<DatasetDetail>(`/api/datasets/${id}`),
  deleteDataset: (id: string) => request<void>(`/api/datasets/${id}`, { method: "DELETE" }),
  reprocess: (id: string, body: { sheet_name?: string | null; table_index?: number | null }) =>
    request<{ dataset: Dataset; job: ETLJob }>(`/api/datasets/${id}/reprocess`, { method: "POST", body }),
  rows: (id: string, params: Record<string, any>) =>
    request<{ columns: { name: string; label: string; dtype: string; role: string; semantic: string }[]; rows: Record<string, any>[]; total: number; filtered_total: number; limit: number; offset: number }>(
      `/api/datasets/${id}/rows${qs(params)}`,
    ),
  quality: (id: string) =>
    request<{ dataset_id: string; dataset_name: string; quality: QualityReport; columns: any[]; transform_version: string | null; transform_log: any[]; extraction_meta: Record<string, any> }>(
      `/api/datasets/${id}/quality`,
    ),
  profile: (id: string) => request<{ dataset_id: string; columns: ColumnProfile[]; raw_columns: any; extraction_meta: any; transform_version: string | null }>(`/api/datasets/${id}/profile`),
  updateSchema: (id: string, overrides: Record<string, { semantic?: string; role?: string; confirmed?: boolean }>) =>
    request<DatasetDetail>(`/api/datasets/${id}/schema`, { method: "PATCH", body: { overrides } }),

  // Jobs
  listJobs: (params: Record<string, any> = {}) => request<Paginated<ETLJob>>(`/api/jobs${qs(params)}`),
  getJob: (id: string) => request<ETLJob>(`/api/jobs/${id}`),
  cancelJob: (id: string) => request<{ message: string; job: ETLJob }>(`/api/jobs/${id}/cancel`, { method: "POST" }),
  retryJob: (id: string) => request<{ dataset: Dataset; job: ETLJob }>(`/api/jobs/${id}/retry`, { method: "POST" }),

  // Analytics
  analytics: (id: string) => request<AnalyticsResult>(`/api/datasets/${id}/analytics`),
  visualizations: (id: string) => request<VisualizationBundle>(`/api/datasets/${id}/visualizations`),
  insights: (id: string, useLlm = false) => request<InsightsResult>(`/api/datasets/${id}/insights`, { method: "POST", body: { use_llm: useLlm } }),
  forecast: (id: string, body: { measure?: string | null; horizon: number; model: string }) =>
    request<ForecastResult>(`/api/datasets/${id}/forecast`, { method: "POST", body }),
  history: (params: Record<string, any> = {}) => request<Paginated<AnalysisSummary>>(`/api/history${qs(params)}`),
  historyItem: (id: string) => request<AnalysisSummary>(`/api/history/${id}`),
  deleteHistory: (id: string) => request<void>(`/api/history/${id}`, { method: "DELETE" }),

  // Reports
  createReport: (id: string, body: { format: string; title?: string }) => request<ReportItem>(`/api/datasets/${id}/reports`, { method: "POST", body }),
  listReports: (params: Record<string, any> = {}) => request<Paginated<ReportItem>>(`/api/reports${qs(params)}`),
  deleteReport: (id: string) => request<void>(`/api/reports/${id}`, { method: "DELETE" }),
  downloadReport: async (id: string, filename: string) => {
    const token = getToken();
    const res = await fetch(`/api/reports/${id}/download`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
    if (!res.ok) {
      let detail = `Download failed (${res.status})`;
      try {
        const data = await res.json();
        detail = data.detail || detail;
      } catch {
        /* ignore */
      }
      throw new ApiError(detail, res.status);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  // Integrations
  integrationSuggestions: () => request<{ suggestions: IntegrationSuggestion[]; dataset_count: number }>("/api/integrations/suggestions"),
  integrations: () => request<{ items: any[] }>("/api/integrations"),
  integrationPreview: (body: Record<string, any>) => request<any>("/api/integrations/preview", { method: "POST", body }),
  createIntegration: (body: Record<string, any>) => request<{ integration: any; dataset: Dataset }>("/api/integrations", { method: "POST", body }),

  // Admin
  adminOverview: () => request<AdminOverview>("/api/admin/overview"),
  adminUsers: (params: Record<string, any> = {}) => request<Paginated<any>>(`/api/admin/users${qs(params)}`),
  adminUpdateUser: (id: string, body: { is_active?: boolean; role?: string }) => request<any>(`/api/admin/users/${id}`, { method: "PATCH", body }),
  adminJobs: (params: Record<string, any> = {}) => request<Paginated<ETLJob>>(`/api/admin/jobs${qs(params)}`),
  adminErrors: (params: Record<string, any> = {}) => request<Paginated<any>>(`/api/admin/errors${qs(params)}`),
  adminApiUsage: () => request<any>("/api/admin/api-usage"),
  adminConfig: () => request<any>("/api/admin/config"),
};

