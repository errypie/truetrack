import type { Task } from '../lib/api';
import { GROUPS } from '../lib/tasks';
import { cx, Empty, Key, TypeBadge } from '../ui';

/** Доска по группам статусов. Точный статус СберТрека виден на карточке. */
export function BoardView({ tasks, onOpen, selected }: { tasks: Task[]; onOpen: (t: Task) => void; selected: string | null }) {
  if (!tasks.length) return <Empty title="Ничего не найдено" text="Измени поиск или сбрось фильтры." />;
  const columns = GROUPS.map((g) => ({ ...g, tasks: tasks.filter((t) => t.statusGroup === g.id) })).filter((c) => c.tasks.length || c.id !== 'other');
  return (
    <div className="-mx-4 overflow-x-auto px-4 pb-2 thin-bar sm:-mx-6 sm:px-6 lg:-mx-10 lg:px-10">
      <div className="grid auto-cols-[minmax(17rem,1fr)] grid-flow-col gap-3">
        {columns.map((c) => (
          <section key={c.id} className="flex min-h-40 flex-col rounded-card bg-card/60 p-2" aria-label={`${c.label}: ${c.tasks.length}`}>
            <h2 className="flex items-center gap-2 px-3 pt-2 pb-3 font-medium">
              <span className="size-2.5 rounded-full" style={{ background: c.color }} aria-hidden="true" />
              {c.label}<span className="text-[13px] font-normal text-muted">{c.tasks.length}</span>
            </h2>
            <ul className="space-y-2">
              {c.tasks.map((t) => (
                <li key={t.key}>
                  <button type="button" onClick={() => onOpen(t)} aria-current={t.key === selected || undefined}
                    className={cx('block w-full rounded-2xl bg-card p-3.5 text-left transition-colors hover:bg-raised', t.key === selected && 'ring-2 ring-accent')}>
                    <span className="flex items-center justify-between gap-2"><Key>{t.key}</Key><TypeBadge category={t.category} kind={t.kind} /></span>
                    <span className={cx('mt-2 line-clamp-3 block text-sm', t.missing && 'text-muted italic')}>{t.missing ? 'Карточка недоступна' : t.title || 'Без названия'}</span>
                    <span className="mt-3 flex items-center justify-between gap-2 text-xs">
                      <span className={cx('truncate', t.assignee ? 'text-muted' : 'text-late')}>{t.assignee || 'Без исполнителя'}</span>
                      <span className="shrink-0 text-fill">{t.status}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
