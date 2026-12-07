import { useEffect, useState } from 'react';
import { CloseIcon, SearchIcon } from '../icons';
import type { Task } from '../lib/api';
import { useParams } from '../lib/router';
import { SEVERITIES } from '../lib/severity';
import { assigneeOf, CATEGORIES, countBy, FILTER_KEYS, GROUPS, hasFilters, NO_PRIORITY, NO_SEVERITY, NO_STATUS, type Filters } from '../lib/tasks';
import { Button, Chip } from '../ui';

export function FilterBar({ tasks, filters, shown }: { tasks: Task[]; filters: Filters; shown: number }) {
  const { set } = useParams();
  const [q, setQ] = useState(filters.q);
  useEffect(() => { setQ(filters.q); }, [filters.q]);
  useEffect(() => {
    const id = setTimeout(() => q !== filters.q && set({ q }), 200);
    return () => clearTimeout(id);
  }, [q, filters.q, set]);

  const assignees = countBy(tasks, assigneeOf);
  const priorities = countBy(tasks, (t) => t.priority || NO_PRIORITY);
  const statuses = countBy(tasks, (t) => t.status || NO_STATUS);
  const favorites = tasks.filter((t) => t.favorite).length;
  const analysed = tasks.filter((t) => t.analysis).length;
  const types = CATEGORIES.map((c) => ({ ...c, n: tasks.filter((t) => t.category === c.id).length })).filter((c) => c.n);
  const select = (label: string, key: keyof Filters, items: [string, number][], all: string) => (
    <select className="field !min-h-10 min-w-36 flex-1 !bg-card !py-2 text-sm sm:max-w-56 sm:!w-auto sm:flex-none" aria-label={label} value={filters[key]}
      onChange={(e) => set({ [key]: e.target.value, task: null })}>
      <option value="">{all}</option>
      {items.map(([name, n]) => <option key={name} value={name}>{name} · {n}</option>)}
    </select>
  );

  return (
    <div className="mb-5 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative w-full sm:w-auto sm:min-w-60 sm:flex-1 sm:max-w-md">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-muted" />
          <input className="field !bg-card !pl-10" type="search" placeholder="Ключ, название, описание или Jira" aria-label="Поиск"
            value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        {select('Исполнитель', 'assignee', assignees, 'Все исполнители')}
        {select('Статус', 'status', statuses, 'Все статусы')}
        {select('Приоритет', 'priority', priorities, 'Все приоритеты')}
        {hasFilters(filters) && (
          <Button kind="ghost" onClick={() => set(Object.fromEntries(FILTER_KEYS.map((k) => [k, null])))}>
            <CloseIcon /> Сбросить
          </Button>
        )}
      </div>
      <div className="-mx-4 flex items-center gap-2 overflow-x-auto px-4 no-bar sm:mx-0 sm:flex-wrap sm:px-0">
        <Chip on={!filters.type} onClick={() => set({ type: null })} count={tasks.length}>Все</Chip>
        {types.map((c) => <Chip key={c.id} on={filters.type === c.id} dot={c.color} count={c.n} onClick={() => set({ type: filters.type === c.id ? null : c.id })}>{c.plural}</Chip>)}
        <span className="mx-1 h-5 w-px shrink-0 bg-line" aria-hidden="true" />
        {GROUPS.map((g) => {
          const n = tasks.filter((t) => t.statusGroup === g.id).length;
          return n ? <Chip key={g.id} on={filters.group === g.id} dot={g.color} count={n} onClick={() => set({ group: filters.group === g.id ? null : g.id })}>{g.label}</Chip> : null;
        })}
        {hasFilters(filters) && <span className="ml-auto shrink-0 text-sm text-muted">Показано {shown} из {tasks.length}</span>}
      </div>
      {(favorites > 0 || analysed > 0) && (
        <div className="-mx-4 flex items-center gap-2 overflow-x-auto px-4 no-bar sm:mx-0 sm:flex-wrap sm:px-0" role="group" aria-label="Избранное и оценка">
          {favorites > 0 && <Chip on={!!filters.fav} onClick={() => set({ fav: filters.fav ? null : '1' })} count={favorites} dot="var(--color-accent)">Избранное</Chip>}
          {analysed > 0 && <span className="mx-1 h-5 w-px shrink-0 bg-line" aria-hidden="true" />}
          {analysed > 0 && SEVERITIES.map((sv) => {
            const n = tasks.filter((t) => t.analysis?.severity === sv.id).length;
            return n ? <Chip key={sv.id} on={filters.sev === sv.id} dot={sv.color} count={n} onClick={() => set({ sev: filters.sev === sv.id ? null : sv.id })}>{sv.label}</Chip> : null;
          })}
          {analysed > 0 && analysed < tasks.length && (
            <Chip on={filters.sev === NO_SEVERITY} count={tasks.length - analysed} onClick={() => set({ sev: filters.sev === NO_SEVERITY ? null : NO_SEVERITY })}>Без оценки</Chip>
          )}
        </div>
      )}
    </div>
  );
}
