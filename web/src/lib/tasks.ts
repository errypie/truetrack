import type { Category, StatusGroup, Task } from './api';

export const GROUPS: { id: StatusGroup; label: string; color: string }[] = [
  { id: 'todo', label: 'К работе', color: 'var(--color-s-todo)' },
  { id: 'progress', label: 'В работе', color: 'var(--color-s-progress)' },
  { id: 'review', label: 'Проверка', color: 'var(--color-s-review)' },
  { id: 'done', label: 'Готово', color: 'var(--color-s-done)' },
  { id: 'other', label: 'Другое', color: 'var(--color-s-other)' },
];
export const groupOf = (id: StatusGroup) => GROUPS.find((g) => g.id === id)!;

export const CATEGORIES: { id: Category; label: string; plural: string; color: string }[] = [
  { id: 'story', label: 'История', plural: 'Истории', color: 'var(--color-t-story)' },
  { id: 'defect', label: 'Дефект', plural: 'Дефекты', color: 'var(--color-t-defect)' },
  { id: 'task', label: 'Задача', plural: 'Задачи', color: 'var(--color-t-task)' },
  { id: 'other', label: 'Прочее', plural: 'Прочие', color: 'var(--color-t-other)' },
];
export const categoryOf = (id: Category) => CATEGORIES.find((c) => c.id === id)!;

export const NO_ASSIGNEE = 'Без исполнителя';
export const NO_PRIORITY = 'Без приоритета';
export const NO_STATUS = 'Без статуса';
export const assigneeOf = (t: Task) => t.assignee || NO_ASSIGNEE;

export interface Filters { q: string; type: string; group: string; assignee: string; priority: string; status: string; sev: string; fav: string }
export const FILTER_KEYS = ['q', 'type', 'group', 'assignee', 'priority', 'status', 'sev', 'fav'] as const;
export const NO_SEVERITY = 'none';

export function readFilters(params: URLSearchParams): Filters {
  const get = (k: string) => params.get(k) ?? '';
  return { q: get('q'), type: get('type'), group: get('group'), assignee: get('assignee'), priority: get('priority'), status: get('status'), sev: get('sev'), fav: get('fav') };
}

export const hasFilters = (f: Filters) => Object.values(f).some(Boolean);

export function applyFilters(tasks: Task[], f: Filters): Task[] {
  const q = f.q.trim().toLocaleLowerCase('ru');
  return tasks.filter((t) =>
    (!f.type || t.category === f.type)
    && (!f.group || t.statusGroup === f.group)
    && (!f.status || (t.status || NO_STATUS) === f.status)
    && (!f.assignee || assigneeOf(t) === f.assignee)
    && (!f.priority || (t.priority || NO_PRIORITY) === f.priority)
    && (!f.sev || (f.sev === NO_SEVERITY ? !t.analysis : t.analysis?.severity === f.sev))
    && (!f.fav || !!t.favorite)
    && (!q || `${t.key} ${t.title} ${t.description} ${t.jiraKeys.join(' ')} ${t.jiraText ?? ''}`.toLocaleLowerCase('ru').includes(q)));
}

export function countBy<T>(items: T[], key: (item: T) => string): [string, number][] {
  const map = new Map<string, number>();
  for (const item of items) map.set(key(item), (map.get(key(item)) ?? 0) + 1);
  return [...map.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ru'));
}

export const sortByGroup = (a: Task, b: Task) =>
  GROUPS.findIndex((g) => g.id === a.statusGroup) - GROUPS.findIndex((g) => g.id === b.statusGroup)
  || a.key.localeCompare(b.key, 'ru', { numeric: true });

export const percent = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) : 0);

export function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}
export const tasksWord = (n: number) => `${n} ${plural(n, 'задача', 'задачи', 'задач')}`;

export function formatWhen(iso: string) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const now = new Date();
  const time = date.toLocaleTimeString('ru', { hour: '2-digit', minute: '2-digit' });
  if (date.toDateString() === now.toDateString()) return `сегодня, ${time}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (date.toDateString() === yesterday.toDateString()) return `вчера, ${time}`;
  const sameYear = date.getFullYear() === now.getFullYear();
  return `${date.toLocaleDateString('ru', { day: 'numeric', month: 'long', ...(sameYear ? {} : { year: 'numeric' }) })}, ${time}`;
}

export function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString('ru', { day: 'numeric', month: 'long', year: 'numeric' });
}
