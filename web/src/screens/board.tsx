import type { ReactNode } from 'react';
import { StarIcon } from '../icons';
import type { Task } from '../lib/api';
import { useParams } from '../lib/router';
import { SEVERITIES, severityOf } from '../lib/severity';
import { categoryOf } from '../lib/tasks';
import { FavoriteButton, SeverityBadge } from '../parts';
import { cx, Empty, Key, StatusPill, TypeBadge } from '../ui';

/** Сначала самое опасное по итогам анализа, потом без оценки, дальше по ключу. */
const rank = (t: Task) => (t.analysis ? SEVERITIES.findIndex((s) => s.id === t.analysis!.severity) : SEVERITIES.length);
const byAttention = (a: Task, b: Task) => rank(a) - rank(b) || a.key.localeCompare(b.key, 'ru', { numeric: true });

function BoardCard({ task, onOpen, selected, showType }: { task: Task; onOpen: (t: Task) => void; selected: boolean; showType?: boolean }) {
  const color = task.analysis ? severityOf(task.analysis.severity).color : undefined;
  return (
    <article className={cx('relative overflow-hidden rounded-2xl bg-card transition-colors hover:bg-raised', selected && 'ring-2 ring-accent')}
      style={color ? { boxShadow: `inset 4px 0 0 ${color}` } : undefined}>
      <button type="button" onClick={() => onOpen(task)} aria-current={selected || undefined}
        className="block w-full p-3.5 pr-11 text-left" aria-label={`${task.key} ${task.title}`}>
        <span className="flex flex-wrap items-center gap-2">
          <Key>{task.key}</Key>
          {showType && <TypeBadge category={task.category} kind={task.kind} />}
          {task.analysis && <SeverityBadge severity={task.analysis.severity} small />}
        </span>
        <span className={cx('mt-2 line-clamp-3 block text-[15px] leading-snug font-medium', task.missing && 'font-normal text-muted italic')}>
          {task.missing ? 'Карточка недоступна' : task.title || 'Без названия'}
        </span>
        {(task.summary?.summary || task.analysis?.summary) && (
          <span className="mt-1.5 line-clamp-2 block text-[13px] leading-snug text-muted">{task.summary?.summary ?? task.analysis?.summary}</span>
        )}
        <span className="mt-3 flex items-center justify-between gap-2 text-xs">
          <StatusPill group={task.statusGroup} status={task.status} />
          <span className={cx('truncate', task.assignee ? 'text-muted' : 'text-late')}>{task.assignee || 'Без исполнителя'}</span>
        </span>
      </button>
      <FavoriteButton task={task} className="absolute top-2 right-2" />
    </article>
  );
}

function Column({ title, color, icon, tasks, empty, children }: { title: string; color?: string; icon?: ReactNode; tasks: Task[]; empty: string; children: (t: Task) => ReactNode }) {
  const critical = tasks.filter((t) => t.analysis?.severity === 'critical' || t.analysis?.severity === 'high').length;
  return (
    <section className="flex min-h-40 flex-col rounded-card bg-card/50 p-2" aria-label={`${title}: ${tasks.length}`}>
      <h2 className="flex items-center gap-2 px-3 pt-2 pb-3 font-medium">
        {icon ?? <span className="size-2.5 rounded-full" style={{ background: color }} aria-hidden="true" />}
        {title}<span className="text-[13px] font-normal text-muted">{tasks.length}</span>
        {critical > 0 && <span className="ml-auto text-xs font-semibold" style={{ color: severityOf('critical').color }}>внимание: {critical}</span>}
      </h2>
      {tasks.length ? <ul className="space-y-2">{tasks.map((t) => <li key={t.key}>{children(t)}</li>)}</ul>
        : <p className="px-3 pb-3 text-sm text-muted">{empty}</p>}
    </section>
  );
}

/** Доска эксперта: истории, дефекты и своё избранное. Внутри колонки — по важности оценки. */
export function BoardView({ tasks, onOpen, selected }: { tasks: Task[]; onOpen: (t: Task) => void; selected: string | null }) {
  const { set } = useParams();
  if (!tasks.length) return <Empty title="Ничего не найдено" text="Измени поиск или сбрось фильтры." />;
  const stories = tasks.filter((t) => t.category === 'story').sort(byAttention);
  const defects = tasks.filter((t) => t.category === 'defect').sort(byAttention);
  const favorites = tasks.filter((t) => t.favorite).sort(byAttention);
  const rest = tasks.length - stories.length - defects.length;
  const card = (showType?: boolean) => (t: Task) => <BoardCard task={t} onOpen={onOpen} selected={t.key === selected} showType={showType} />;
  return (
    <>
      <div className="-mx-4 overflow-x-auto px-4 pb-2 thin-bar sm:-mx-6 sm:px-6 lg:-mx-10 lg:px-10">
        <div className="grid auto-cols-[minmax(18rem,1fr)] grid-flow-col gap-3">
          <Column title="Истории" color={categoryOf('story').color} tasks={stories} empty="Историй нет.">{card()}</Column>
          <Column title="Дефекты" color={categoryOf('defect').color} tasks={defects} empty="Дефектов нет.">{card()}</Column>
          <Column title="Избранное" icon={<StarIcon className="fill-current text-accent" />} tasks={favorites}
            empty="Отмечай звёздочкой истории и дефекты, к которым нужно вернуться.">{card(true)}</Column>
        </div>
      </div>
      {rest > 0 && (
        <p className="mt-3 text-sm text-muted">
          Ещё {rest} задач других типов — во вкладке <button type="button" className="text-accent" onClick={() => set({ view: 'list' })}>«Список»</button>.
        </p>
      )}
    </>
  );
}
