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
  /** 'jira' — задача релиза, загруженного из Jira. */
  source?: 'jira';
  /** Дополняются на клиенте из /insights и /favorites. */
  favorite?: boolean;
  analysis?: Analysis;
  summary?: StorySummary;
  /** Текст связанных карточек Jira по серверам — для поиска. */
  jiraTexts?: Record<string, string>;
}

export interface AuthStatus {
  configured: boolean;
  ready: boolean;
  mode: 'app' | 'keycloak' | 'helper';
  auto: boolean;
  keycloakHost: string | null;
  realm: string | null;
  clientId: string | null;
  redirectUri: string | null;
  appStartUrl: string | null;
  appMtls: boolean;
  helper: string | null;
  error: string | null;
  envFile: string;
}

export interface Status {
  mode: 'demo' | 'live';
  tracker: {
    origin: string;
    tenant: string;
    hasCookie: boolean;
    cookieSource: 'manual' | 'mtls' | 'helper' | null;
    cookieNames: string[];
    cookieUpdatedAt: string | null;
    caFile: string | null;
    caError: string | null;
  };
  auth: AuthStatus;
  demoRelease: string | null;
  gigacode: { base: string; hasToken: boolean };
  jira: JiraStatus;
}
export interface JiraServer {
  id: string; name: string; base: string; projects: string[]; releaseJql: string; caFile: string | null; hasToken: boolean; error: string | null;
}
export interface JiraStatus { servers: JiraServer[]; demo: boolean; envFile: string }
export interface JiraCheck { id: string; name: string; base: string; ok: boolean; user: string | null; error: string | null }
export interface JiraIssue {
  key: string; url: string; missing: boolean; fetchedAt?: string; server?: string;
  summary?: string; type?: string; status?: string; statusCategory?: string; priority?: string;
  assignee?: string; reporter?: string; created?: string; updated?: string; resolution?: string;
  fixVersions?: string[]; labels?: string[]; components?: string[]; description?: string;
  links?: { key: string; label: string; summary: string; status: string; type: string }[];
  comments?: { author: string; created: string; body: string }[]; commentCount?: number;
}
export interface JiraLink { release: string; snapshotId: number; key: string; title: string }
export interface JiraSearch {
  query: string;
  results: { server: string; issues: JiraIssue[]; error: string | null }[];
  links: Record<string, JiraLink[]>;
}
export interface JiraView {
  enabled: boolean; demo: boolean; servers: JiraServer[]; errors: string[]; keys: string[];
  issues: Record<string, JiraIssue>; release: { jql: string; keys: string[]; fetchedAt: string } | null;
}

export interface SnapshotInfo { id: number; fetchedAt: string; total: number; done: number; defects: number }
export type ReleaseSource = 'sbertrack' | 'jira';
export interface Release { release: string; source: ReleaseSource; jiraServer: string; snapshots: SnapshotInfo[] }
export interface Snapshot {
  id: number;
  release: string;
  source: ReleaseSource;
  fetchedAt: string;
  stats: { links: number; deleted: number; unique: number; missing: number };
  tasks: Task[];
}
export interface Comparison {
  base: { id: number; fetchedAt: string };
  target: { id: number; fetchedAt: string };
  added: Task[];
  removed: Task[];
  changed: { key: string; title: string; changes: Partial<Record<'status' | 'assignee' | 'title' | 'priority' | 'kind' | 'description', [string, string]>> }[];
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
export interface Analysis extends Assessment { runId: number }
export interface StorySummary { summary: string; changes: string[]; security: string; current: boolean; createdAt: string }
export interface SummaryJob { active: boolean; release?: string; total?: number; done?: number; errors?: number; current?: string | null; error?: string | null }
export interface Insights { analysis: Record<string, Analysis>; summaries: Record<string, StorySummary>; stories: number; job: SummaryJob }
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
  authTracker: (keycloakOnly?: boolean) =>
    request<Status>('POST', '/api/tracker/auth', keycloakOnly === undefined ? {} : { keycloakOnly }),
  releases: () => request<Release[]>('GET', '/api/releases'),
  /** source: sbertrack · jira (все серверы) · jira:<сервер>. */
  load: (release: string, refresh: boolean, source = 'sbertrack') =>
    request<{ snapshotId: number; cached: boolean; source?: ReleaseSource }>('POST', '/api/releases/load', { release, refresh, source }),
  deleteRelease: (release: string, source: ReleaseSource = 'sbertrack') =>
    request<unknown>('DELETE', `/api/releases/${encodeURIComponent(release)}?source=${source}`),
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
  favorites: () => request<string[]>('GET', '/api/favorites'),
  setFavorite: (key: string, on: boolean) => request<string[]>(on ? 'PUT' : 'DELETE', `/api/favorites/${encodeURIComponent(key)}`),
  systems: () => request<Record<string, string>>('GET', '/api/systems'),
  setSystem: (code: string, name: string) => request<Record<string, string>>('PUT', `/api/systems/${encodeURIComponent(code)}`, { name }),
  insights: (snapshotId: number) => request<Insights>('GET', `/api/snapshots/${snapshotId}/insights`),
  startSummaries: (snapshotId: number, keys?: string[], force = false) =>
    request<SummaryJob>('POST', '/api/summaries', { snapshotId, keys, force }),
  stopSummaries: () => request<unknown>('POST', '/api/summaries/stop'),
  resumeRun: (id: number) => request<RunReport>('POST', `/api/runs/${id}/resume`),
  stopRun: (id: number) => request<unknown>('POST', `/api/runs/${id}/stop`),
  searchJira: (q: string, server: string) =>
    request<JiraSearch>('GET', `/api/jira/search?${new URLSearchParams({ q, server })}`),
  checkJira: () => request<JiraCheck[]>('POST', '/api/jira/check'),
  jira: (snapshotId: number) => request<JiraView>('GET', `/api/snapshots/${snapshotId}/jira`),
  refreshJira: (snapshotId: number) => request<JiraView>('POST', `/api/snapshots/${snapshotId}/jira`),
  journal: (after: number) => request<JournalEvent[]>('GET', `/api/journal?after=${after}`),
};

export const errorText = (error: unknown) => (error instanceof Error ? error.message : 'Неизвестная ошибка');
