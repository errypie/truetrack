import { useState } from 'react';
import { ChevronDown } from '../icons';
import type { Task } from '../lib/api';
import { assigneeOf, CATEGORIES, countBy, GROUPS, NO_PRIORITY } from '../lib/tasks';
import { Card, cx, Empty, Key, Segmented, StatusPill, TypeBadge } from '../ui';

type GroupBy = 'status' | 'assignee' | 'type' | 'priority' | 'none';

function groups(tasks: Task[], by: GroupBy): { id: string; label: string; color?: string; tasks: Task[] }[] {
  if (by === 'none') return [{ id: 'all', label: 'Все задачи', tasks }];
  if (by === 'status') {
    return GROUPS.map((g) => ({ id: g.id, label: g.label, color: g.color, tasks: tasks.filter((t) => t.statusGroup === g.id) }));
  }
  if (by === 'type') {
    return CATEGORIES.map((c) => ({ id: c.id, label: c.plural, color: c.color, tasks: tasks.filter((t) => t.category === c.id) }));
  }
  const key = by === 'assignee' ? assigneeOf : (t: Task) => t.priority || NO_PRIORITY;
  return countBy(tasks, key).map(([label]) => ({ id: label, label, tasks: tasks.filter((t) => key(t) === label) }));
}

function Row({ task, onOpen, selected }: { task: Task; onOpen: (t: Task) => void; selected: boolean }) {
  return (
    <li className="border-b border-line last:border-0">
      <button type="button" onClick={() => onOpen(task)} aria-current={selected || undefined}
        className={cx('grid w-full grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1 px-5 py-3.5 text-left transition-colors hover:bg-raised md:grid-cols-[6.5rem_1fr_11rem_11rem_7rem]',
          selected && 'bg-raised')}>
        <Key>{task.key}</Key>
        <span className="col-span-2 min-w-0 md:col-span-1">
          <span className={cx('block truncate', task.missing && 'text-muted italic')}>{task.missing ? 'Карточка недоступна' : task.title || 'Без названия'}</span>
          <span className="mt-0.5 flex items-center gap-3 md:hidden">
            <StatusPill group={task.statusGroup} status={task.status} />
            <span className="truncate text-[13px] text-muted">{task.assignee || 'Без исполнителя'}</span>
          </span>
        </span>
        <span className="hidden min-w-0 md:block"><StatusPill group={task.statusGroup} status={task.status} /></span>
        <span className={cx('hidden truncate text-[13px] md:block', task.assignee ? 'text-fill' : 'text-late')}>{task.assignee || 'Без исполнителя'}</span>
        <span className="row-start-1 justify-self-end md:col-start-5"><TypeBadge category={task.category} kind={task.kind} /></span>
      </button>
    </li>
  );
}

export function ListView({ tasks, onOpen, selected }: { tasks: Task[]; onOpen: (t: Task) => void; selected: string | null }) {
  const [by, setBy] = useState<GroupBy>('status');
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setClosed((s) => {
    const next = new Set(s);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  if (!tasks.length) return <Empty title="Ничего не найдено" text="Измени поиск или сбрось фильтры." />;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <span className="text-sm text-muted">Группировать</span>
        <div className="max-w-full overflow-x-auto no-bar"><Segmented label="Группировка" value={by} onChange={(v) => { setBy(v); setClosed(new Set()); }} options={[
          { id: 'status', label: 'Статус' }, { id: 'assignee', label: 'Исполнитель' }, { id: 'type', label: 'Тип' },
          { id: 'priority', label: 'Приоритет' }, { id: 'none', label: 'Нет' },
        ]} /></div>
      </div>
      <div className="space-y-5">
        {groups(tasks, by).filter((g) => g.tasks.length).map((g) => {
          const open = !closed.has(g.id);
          return (
            <section key={g.id}>
              {by !== 'none' && (
                <h2 className="mb-2 px-1">
                  <button type="button" onClick={() => toggle(g.id)} aria-expanded={open} className="flex items-center gap-2 font-medium">
                    {g.color && <span className="size-2.5 rounded-full" style={{ background: g.color }} aria-hidden="true" />}
                    {g.label}<span className="text-[13px] font-normal text-muted">{g.tasks.length}</span>
                    <ChevronDown className={cx('text-muted transition-transform', !open && '-rotate-90')} />
                  </button>
                </h2>
              )}
              {open && (
                <Card className="overflow-hidden">
                  <ul>{g.tasks.map((t) => <Row key={t.key} task={t} onOpen={onOpen} selected={t.key === selected} />)}</ul>
                </Card>
              )}
            </section>
          );
        })}
      </div>
    </>
  );
}
