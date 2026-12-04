export type Category = 'story' | 'defect' | 'task' | 'other';
export type StatusGroup = 'todo' | 'progress' | 'review' | 'done' | 'other';

export interface Task {
  key: string;
  title: string;
  kind: string;
  category: Category;
  status: string;
  statusGroup: StatusGroup;
  priority: string;
  assignee: string;
  author: string;
  created: string;
  description: string;
  attributes: Record<string, { name: string; value: string }>;
  fixVersion: string;
  jiraKeys: string[];
  missing: boolean;
  url: string | null;
}

export interface Status {
  mode: 'demo' | 'live';
  tracker: { origin: string; tenant: string; hasCookie: boolean; caFile: string | null; caError: string | null };
  demoRelease: string | null;
  gigacode: { base: string; hasToken: boolean };
}

export interface SnapshotInfo { id: number; fetchedAt: string; total: number; done: number; defects: number }
export interface Release { release: string; snapshots: SnapshotInfo[] }
export interface Snapshot {
  id: number;
  release: string;
  fetchedAt: string;
  stats: { links: number; deleted: number; unique: number; missing: number };
  tasks: Task[];
}
export interface Comparison {
  base: { id: number; fetchedAt: string };
  target: { id: number; fetchedAt: string };
  added: Task[];
  removed: Task[];
  changed: { key: string; title: string; changes: Partial<Record<'status' | 'assignee' | 'title' | 'priority' | 'kind', [string, string]>> }[];
}
export interface Prompt { name: string; body: string }
export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';
export type RunState = 'running' | 'done' | 'paused' | 'stopped' | 'failed';
export interface Run {
  id: number; snapshotId: number; release: string; prompt: string; total: number; done: number; errors: number;
  state: RunState; error: string | null; createdAt: string; severity: Partial<Record<Severity, number>>;
}
export interface Assessment {
  severity: Severity; summary: string; rationale: string; risks: string[]; recommendations: string[]; questions: string[];
}
export interface Answer {
  key: string; title: string; status: 'done' | 'error'; raw: string; error: string | null; result: Assessment | null;
}
export interface RunReport extends Run { active: boolean; answers: Answer[] }
export interface JournalEvent {
  id: number; time: string; source: string; message: string; body: string | null; note: string | null; failed: boolean;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-TrueTrack': '1' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'Нет связи с локальным сервером TrueTrack. Он запущен?');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const message = data?.error?.message ?? (Array.isArray(data?.detail) ? 'Проверь заполнение полей.' : `Ошибка ${response.status}`);
    throw new ApiError(response.status, message);
  }
  return data as T;
}

export const api = {
  status: () => request<Status>('GET', '/api/status'),
  setTracker: (origin: string, tenant: string, caFile: string) => request<Status>('PUT', '/api/tracker', { origin, tenant, caFile }),
  useDemo: () => request<Status>('DELETE', '/api/tracker'),
  setCookie: (cookie: string) => request<Status>('PUT', '/api/tracker/cookie', { cookie }),
  clearCookie: () => request<Status>('DELETE', '/api/tracker/cookie'),
  releases: () => request<Release[]>('GET', '/api/releases'),
  load: (release: string, refresh: boolean) =>
    request<{ snapshotId: number; cached: boolean }>('POST', '/api/releases/load', { release, refresh }),
  deleteRelease: (release: string) => request<unknown>('DELETE', `/api/releases/${encodeURIComponent(release)}`),
  snapshot: (id: number) => request<Snapshot>('GET', `/api/snapshots/${id}`),
  compare: (base: number, target: number) => request<Comparison>('GET', `/api/compare?base=${base}&target=${target}`),
  prompts: () => request<Prompt[]>('GET', '/api/prompts'),
  savePrompt: (p: Prompt & { original?: string }) => request<Prompt[]>('PUT', '/api/prompts', p),
  deletePrompt: (name: string) => request<Prompt[]>('DELETE', `/api/prompts/${encodeURIComponent(name)}`),
  setGigacode: (base: string, token?: string, clearToken = false) =>
    request<Status>('PUT', '/api/gigacode', { base, token, clearToken }),
  startRun: (snapshotId: number, prompt: string, keys?: string[]) =>
    request<{ runId: number }>('POST', '/api/runs', { snapshotId, prompt, keys }),
  runs: () => request<Run[]>('GET', '/api/runs'),
  run: (id: number) => request<RunReport>('GET', `/api/runs/${id}`),
  resumeRun: (id: number) => request<RunReport>('POST', `/api/runs/${id}/resume`),
  stopRun: (id: number) => request<unknown>('POST', `/api/runs/${id}/stop`),
  journal: (after: number) => request<JournalEvent[]>('GET', `/api/journal?after=${after}`),
};

export const errorText = (error: unknown) => (error instanceof Error ? error.message : 'Неизвестная ошибка');
