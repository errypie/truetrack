import type { ReactNode } from 'react';
import { ArrowRight } from '../icons';
import type { Snapshot, Task } from '../lib/api';
import { useCompare } from '../lib/queries';
import { useParams } from '../lib/router';
import { assigneeOf, CATEGORIES, countBy, GROUPS, NO_ASSIGNEE, NO_PRIORITY, percent, plural, sortByGroup } from '../lib/tasks';
import { Card, cx, Key, Ring, StatusPill, TypeBadge } from '../ui';

type Patch = Record<string, string | null>;

function Panel({ title, children, className, action }: { title: string; children: ReactNode; className?: string; action?: ReactNode }) {
  return (
    <Card as="section" className={cx('p-5', className)}>
      <div className="mb-4 flex items-baseline justify-between gap-3">
        <h2 className="font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </Card>
  );
}

function Stat({ label, value, sub, onClick, tone }: { label: string; value: ReactNode; sub?: ReactNode; onClick?: () => void; tone?: 'late' }) {
  const body = (
    <>
      <span className="text-sm text-muted">{label}</span>
      <span className={cx('mt-2 block text-[28px] leading-none font-semibold', tone === 'late' && 'text-late')}>{value}</span>
      {sub && <span className="mt-2 block text-xs text-muted">{sub}</span>}
    </>
  );
  return onClick
    ? <button type="button" onClick={onClick} className="block rounded-card bg-card p-5 text-left transition-colors hover:bg-raised">{body}</button>
    : <div className="rounded-card bg-card p-5">{body}</div>;
}

/** Полоса из сегментов по группам статусов. */
function StatusStrip({ tasks, go }: { tasks: Task[]; go: (p: Patch) => void }) {
  const total = tasks.length;
  const parts = GROUPS.map((g) => ({ ...g, n: tasks.filter((t) => t.statusGroup === g.id).length })).filter((g) => g.n);
  return (
    <>
      <div className="flex h-4 gap-1 overflow-hidden rounded-full" role="img"
        aria-label={parts.map((p) => `${p.label}: ${p.n}`).join(', ')}>
        {parts.map((p) => (
          <button key={p.id} type="button" title={`${p.label}: ${p.n}`} onClick={() => go({ group: p.id })}
            className="h-full min-w-2 transition-opacity first:rounded-l-full last:rounded-r-full hover:opacity-80"
            style={{ flexGrow: p.n, background: p.color }} aria-label={`${p.label}: ${p.n}`} />
        ))}
      </div>
      <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {parts.map((p) => (
          <li key={p.id}>
            <button type="button" onClick={() => go({ group: p.id })} className="w-full rounded-[14px] bg-bg/60 px-3.5 py-3 text-left hover:bg-line">
              <span className="flex items-center gap-2 text-sm text-fill">
                <span className="size-2.5 rounded-full" style={{ background: p.color }} aria-hidden="true" />{p.label}
              </span>
              <span className="mt-1 flex items-baseline gap-2">
                <span className="text-xl font-semibold">{p.n}</span>
                <span className="text-xs text-muted">{percent(p.n, total)}%</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

/** Горизонтальные полосы, каждая разбита на группы статусов. */
function StackedRows({ rows, total, onPick, limit = 12 }: {
  rows: { label: string; tasks: Task[] }[]; total: number; onPick: (label: string) => void; limit?: number;
}) {
  const max = Math.max(1, ...rows.map((r) => r.tasks.length));
  return (
    <ul className="space-y-2.5">
      {rows.slice(0, limit).map((r) => {
        const done = r.tasks.filter((t) => t.statusGroup === 'done').length;
        return (
          <li key={r.label}>
            <button type="button" onClick={() => onPick(r.label)} className="group grid w-full grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-3 text-left text-sm">
              <span className={cx('truncate group-hover:text-text', r.label === NO_ASSIGNEE ? 'text-late' : 'text-fill')}>{r.label}</span>
              <span className="flex h-2.5 overflow-hidden rounded-full bg-line" style={{ width: `${Math.max(4, (r.tasks.length / max) * 100)}%` }} aria-hidden="true">
                {GROUPS.map((g) => {
                  const n = r.tasks.filter((t) => t.statusGroup === g.id).length;
                  return n ? <span key={g.id} className="h-full" style={{ flexGrow: n, background: g.color }} /> : null;
                })}
              </span>
              <span className="w-16 text-right text-muted"><span className="font-semibold text-text">{r.tasks.length}</span> · {percent(done, r.tasks.length)}%</span>
            </button>
          </li>
        );
      })}
      {rows.length > limit && <li className="text-xs text-muted">И ещё {rows.length - limit}</li>}
      <li className="sr-only">Всего {total}</li>
    </ul>
  );
}

function Columns({ items, onPick }: { items: { id: string; label: string; n: number; color: string }[]; onPick: (id: string) => void }) {
  const max = Math.max(1, ...items.map((i) => i.n));
  return (
    <ul className="flex h-40 items-end gap-3">
      {items.map((i) => (
        <li key={i.id} className="flex min-w-0 flex-1 flex-col items-center">
          <button type="button" onClick={() => onPick(i.id)} className="flex w-full flex-col items-center hover:opacity-85" aria-label={`${i.label}: ${i.n}`}>
            <span className="mb-1 text-sm font-semibold">{i.n}</span>
            <span className="w-full max-w-14 rounded-t-lg" style={{ height: i.n ? Math.max(6, (i.n / max) * 100) : 4, background: i.n ? i.color : 'var(--color-line)' }} />
            <span className="mt-2 w-full truncate text-center text-xs text-muted">{i.label}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function ChangesTeaser({ base, target }: { base: number; target: number }) {
  const { set } = useParams();
  const diff = useCompare(base, target).data;
  if (!diff) return <div className="skeleton h-20 rounded-[14px] bg-line/50" />;
  const items = [
    { label: 'Добавлено', n: diff.added.length, cls: 'text-accent', sign: '+' },
    { label: 'Убрано', n: diff.removed.length, cls: 'text-late', sign: '−' },
    { label: 'Изменено', n: diff.changed.length, cls: 'text-s-progress', sign: '~' },
  ];
  const moved = diff.changed.filter((c) => c.changes.status).length;
  return (
    <>
      <dl className="grid grid-cols-3 gap-3">
        {items.map((i) => (
          <div key={i.label} className="rounded-[14px] bg-bg/60 px-3.5 py-3">
            <dt className="text-sm text-muted">{i.label}</dt>
            <dd className={cx('mt-1 text-xl font-semibold', i.n ? i.cls : 'text-muted')}>{i.n ? i.sign : ''}{i.n}</dd>
          </div>
        ))}
      </dl>
      <button type="button" onClick={() => set({ view: 'compare' })} className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-accent">
        {moved ? `Сменили статус: ${moved}. ` : ''}Подробнее <ArrowRight />
      </button>
    </>
  );
}

function AttentionList({ tasks, onOpen }: { tasks: Task[]; onOpen: (t: Task) => void }) {
  if (!tasks.length) return <p className="text-sm text-muted">Открытых дефектов с высоким приоритетом и задач без исполнителя нет.</p>;
  return (
    <ul className="-mx-2">
      {tasks.slice(0, 8).map((t) => (
        <li key={t.key}>
          <button type="button" onClick={() => onOpen(t)} className="flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-line">
            <TypeBadge category={t.category} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm">{t.title || 'Без названия'}</span>
              <span className="flex gap-2"><Key>{t.key}</Key><StatusPill group={t.statusGroup} status={t.status} /></span>
            </span>
            <span className={cx('shrink-0 text-xs', t.assignee ? 'text-muted' : 'text-late')}>{t.assignee || 'нет исполнителя'}</span>
          </button>
        </li>
      ))}
      {tasks.length > 8 && <li className="px-2 pt-1 text-xs text-muted">И ещё {tasks.length - 8}</li>}
    </ul>
  );
}

export function Dashboard({ snapshot, previous }: { snapshot: Snapshot; previous: number | null }) {
  const { set } = useParams();
  const tasks = snapshot.tasks;
  const total = tasks.length;
  const go = (patch: Patch) => set({ view: 'list', task: null, ...patch });
  const by = (group: string) => tasks.filter((t) => t.statusGroup === group).length;
  const done = by('done');
  const defects = tasks.filter((t) => t.category === 'defect');
  const openDefects = defects.filter((t) => t.statusGroup !== 'done');
  const unassigned = tasks.filter((t) => !t.assignee && t.statusGroup !== 'done');
  const high = /высок|крит|блок|high|critical|blocker/i;
  const attention = tasks
    .filter((t) => t.statusGroup !== 'done' && ((t.category === 'defect' && high.test(t.priority)) || !t.assignee))
    .sort(sortByGroup);

  const people = countBy(tasks, assigneeOf).map(([label]) => ({ label, tasks: tasks.filter((t) => assigneeOf(t) === label) }));
  const types = CATEGORIES.map((c) => ({ id: c.id, label: c.plural, color: c.color, n: tasks.filter((t) => t.category === c.id).length })).filter((c) => c.n);
  const priorities = countBy(tasks, (t) => t.priority || NO_PRIORITY).map(([label, n]) => ({
    id: label, label, n, color: high.test(label) ? 'var(--color-late)' : label === NO_PRIORITY ? 'var(--color-s-other)' : 'var(--color-fill)',
  }));
  const statuses = countBy(tasks, (t) => t.status || 'Без статуса');

  if (!total) {
    return <Card className="p-8 text-center text-muted">СберТрек не вернул связанных задач для этого релиза.</Card>;
  }

  return (
    <div className="grid gap-3 lg:grid-cols-4">
      <Card as="section" className="flex items-center gap-6 p-6 lg:col-span-2">
        <Ring part={done} whole={total} size={124}>
          <span><span className="block text-2xl font-semibold">{percent(done, total)}%</span><span className="text-xs text-muted">готово</span></span>
        </Ring>
        <div className="min-w-0">
          <p className="text-sm text-muted">Готовность релиза</p>
          <p className="mt-1 text-2xl font-semibold">{done} из {total}</p>
          <p className="mt-2 text-sm text-muted">
            В работе {by('progress')} · на проверке {by('review')} · ждут {by('todo')}
            {by('other') ? ` · прочие ${by('other')}` : ''}
          </p>
        </div>
      </Card>
      <Stat label="Открытые дефекты" value={openDefects.length} tone={openDefects.length ? 'late' : undefined}
        sub={`всего дефектов ${defects.length}`} onClick={() => go({ type: 'defect' })} />
      <Stat label="Без исполнителя" value={unassigned.length} tone={unassigned.length ? 'late' : undefined}
        sub="среди незакрытых" onClick={() => go({ assignee: NO_ASSIGNEE })} />

      <Panel title="Статусы" className="lg:col-span-4">
        <StatusStrip tasks={tasks} go={go} />
      </Panel>

      <Panel title="Исполнители" className="lg:col-span-2 lg:row-span-2"
        action={<span className="text-xs text-muted">задач · готово</span>}>
        <StackedRows rows={people} total={total} onPick={(assignee) => go({ assignee })} />
      </Panel>
      <Panel title="Типы" className="lg:col-span-1">
        <Columns items={types} onPick={(type) => go({ type })} />
      </Panel>
      <Panel title="Приоритеты" className="lg:col-span-1">
        <Columns items={priorities} onPick={(priority) => go({ priority })} />
      </Panel>
      <Panel title="Требуют внимания" className="lg:col-span-2" action={<span className="text-xs text-muted">{attention.length}</span>}>
        <AttentionList tasks={attention} onOpen={(t) => set({ task: t.key })} />
      </Panel>

      <Panel title={previous ? 'С прошлого снимка' : 'Изменения'} className="lg:col-span-2">
        {previous ? <ChangesTeaser base={previous} target={snapshot.id} />
          : <p className="text-sm text-muted">Это первый снимок релиза. Нажми «Обновить из СберТрека» позже — здесь появятся изменения.</p>}
      </Panel>
      <Panel title="Точные статусы" className="lg:col-span-2" action={<span className="text-xs text-muted">{statuses.length} {plural(statuses.length, 'статус', 'статуса', 'статусов')}</span>}>
        <ul className="flex flex-wrap gap-2">
          {statuses.map(([name, n]) => {
            const group = tasks.find((t) => (t.status || 'Без статуса') === name)!.statusGroup;
            return (
              <li key={name}>
                <button type="button" onClick={() => go({ status: name })} className="inline-flex items-center gap-2 rounded-xl bg-bg/60 px-3 py-2 text-sm hover:bg-line">
                  <StatusPill group={group} status={name} /><span className="font-semibold">{n}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </Panel>
    </div>
  );
}
