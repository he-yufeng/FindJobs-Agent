export interface TrackedApplication {
  job_id: string;
  status: string;
  note: string;
  updated_at: string;
  follow_up_at: string | null;
  job_title: string;
  company_name: string;
}

export interface ApplicationHistoryEvent {
  id: number;
  job_id: string;
  status: string;
  note: string;
  follow_up_at: string | null;
  recorded_at: string;
}

interface ApplicationListResponse {
  success: boolean;
  applications: TrackedApplication[];
  statuses: string[];
  error?: string;
}

interface ApplicationHistoryResponse {
  success: boolean;
  job_id: string;
  history: ApplicationHistoryEvent[];
  error?: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data.success === false) {
    throw new Error(data.error || `请求失败 (${resp.status})`);
  }
  return data as T;
}

export function getApplications(due = ''): Promise<ApplicationListResponse> {
  const query = due ? `?due=${encodeURIComponent(due)}` : '';
  return request<ApplicationListResponse>(`/api/applications${query}`);
}

export function setApplicationStatus(
  jobId: string,
  status: string,
  note: string,
  followUpAt?: string | null,
): Promise<void> {
  const payload: { status: string; note: string; follow_up_at?: string | null } = { status, note };
  if (followUpAt !== undefined) payload.follow_up_at = followUpAt;
  return request<void>(`/api/applications/${encodeURIComponent(jobId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export function removeApplication(jobId: string): Promise<void> {
  return request<void>(`/api/applications/${encodeURIComponent(jobId)}`, { method: 'DELETE' });
}

export function getApplicationHistory(jobId: string): Promise<ApplicationHistoryResponse> {
  return request<ApplicationHistoryResponse>(
    `/api/applications/${encodeURIComponent(jobId)}/history`,
  );
}

export function applicationsExportCsvUrl(): string {
  return '/api/applications/export.csv';
}

export function applicationsExportIcsUrl(): string {
  return '/api/applications/calendar.ics';
}

export interface ApplicationImportResult {
  success: boolean;
  rows: number;
  imported: number;
  created: number;
  updated: number;
  unchanged: number;
}

export async function importApplicationsCsv(file: File): Promise<ApplicationImportResult> {
  const form = new FormData();
  form.append('file', file);
  const resp = await fetch('/api/applications/import.csv', { method: 'POST', body: form });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data.success === false) {
    throw new Error(data.error || `导入失败 (${resp.status})`);
  }
  return data as ApplicationImportResult;
}
