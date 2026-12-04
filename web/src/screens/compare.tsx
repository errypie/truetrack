import { ArrowRight } from '../icons';
import type { Snapshot, Task } from '../lib/api';
import { useCompare, useReleases } from '../lib/queries';
import { useParams } from '../lib/router';
import { formatWhen, groupOf } from '../lib/tasks';
import { Card, cx, Empty, Key, Loaded, SectionTitle, StatusPill, TypeBadge } from '../ui';

const FIELD_NAMES: Record<string, string> = { status: 'Статус', assignee: 'Исполнитель', title: 'Название', priority: 'Приоритет', kind: 'Тип' };

function TaskRow({ task, onOpen, tone }: { task: Task; onOpen?: (t: Task) => void; tone: 'add' | 'remove' }) {
  const body = (
    <>
      <span className={cx('w-4 text-center font-semibold', tone === 'add' ? 'text-accent' : 'text-late')}>{tone === 'add' ? '+' : '−'}</span>
      <Key>{task.key}</Key>
      <span className={cx('min-w-0 flex-1 truncate', tone === 'remove' && 'text-muted line-through')}>{task.title || 'Без названия'}</span>
      <StatusPill group={task.statusGroup} status={task.status} />
      <TypeBadge category={task.category} kind={task.kind} />
    </>
  );
  return (
    <li className="border-b border-line last:border-0">
      {onOpen
        ? <button type="button" onClick={() => onOpen(task)} className="flex w-full items-center gap-3 px-5 py-3 text-left hover:bg-raised">{body}</button>
        : <div className="flex items-center gap-3 px-5 py-3">{body}</div>}
    </li>
  );
}

export function CompareView({ snapshot, snapshots, onOpen }: { snapshot: Snapshot; snapshots: number[]; onOpen: (t: Task) => void }) {
  const { params, set } = useParams();
  const entry = useReleases().data?.find((r) => r.release === snapshot.release);
  const older = snapshots.filter((id) => id < snapshot.id);
  const requested = Number(params.get('base'));
  const base = older.includes(requested) ? requested : older[0] ?? null;
  const diff = useCompare(base, base === null ? null : snapshot.id);
  const byId = new Map(entry?.snapshots.map((s) => [s.id, s]));
  const tasks = new Map(snapshot.tasks.map((t) => [t.key, t]));

  if (base === null) {
    return <Empty title="Сравнивать не с чем" text="Это самый ранний снимок релиза. Обнови релиз из СберТрека или выбери более поздний снимок — появится сравнение." />;
  }

  return (
    <>
      <div className="mb-5 flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted">Сравнить со снимком</span>
        <select className="field !min-h-10 !w-auto !bg-card !py-2" aria-label="Снимок для сравнения" value={base}
          onChange={(e) => set({ base: e.target.value })}>
          {older.map((id) => <option key={id} value={id}>{formatWhen(byId.get(id)?.fetchedAt ?? '')}</option>)}
        </select>
        <ArrowRight className="text-muted" />
        <span className="font-medium">{formatWhen(snapshot.fetchedAt)}</span>
      </div>
      <Loaded query={diff} heights={[120, 200]}>
        {(d) => {
          if (!d.added.length && !d.removed.length && !d.changed.length) {
            return <Empty title="Изменений нет" text="Состав и поля задач совпадают." />;
          }
          const moves = d.changed.filter((c) => c.changes.status);
          return (
            <div className="grid gap-x-6 xl:grid-cols-2">
              <div>
                {d.added.length > 0 && (<>
                  <SectionTitle count={d.added.length}>Добавлены в релиз</SectionTitle>
                  <Card className="overflow-hidden"><ul>{d.added.map((t) => <TaskRow key={t.key} task={tasks.get(t.key) ?? t} tone="add" onOpen={onOpen} />)}</ul></Card>
                </>)}
                {d.removed.length > 0 && (<>
                  <SectionTitle count={d.removed.length}>Убраны из релиза</SectionTitle>
                  <Card className="overflow-hidden"><ul>{d.removed.map((t) => <TaskRow key={t.key} task={t} tone="remove" />)}</ul></Card>
                </>)}
              </div>
              <div>
                {d.changed.length > 0 && (<>
                  <SectionTitle count={d.changed.length} right={moves.length ? `сменили статус: ${moves.length}` : undefined}>Изменились</SectionTitle>
                  <Card className="overflow-hidden">
                    <ul>
                      {d.changed.map((c) => {
                        const task = tasks.get(c.key);
                        return (
                          <li key={c.key} className="border-b border-line last:border-0">
                            <button type="button" disabled={!task} onClick={() => task && onOpen(task)} className="block w-full px-5 py-3 text-left hover:bg-raised">
                              <span className="flex items-center gap-3"><Key>{c.key}</Key><span className="min-w-0 truncate">{c.title}</span></span>
                              <span className="mt-1.5 block space-y-1">
                                {Object.entries(c.changes).map(([field, [from, to]]) => (
                                  <span key={field} className="flex flex-wrap items-center gap-2 text-[13px]">
                                    <span className="w-24 text-muted">{FIELD_NAMES[field] ?? field}</span>
                                    <span className="text-fill line-through decoration-muted">{from || '—'}</span>
                                    <ArrowRight className="text-muted" />
                                    <span className="font-medium" style={field === 'status' && task ? { color: groupOf(task.statusGroup).color } : undefined}>{to || '—'}</span>
                                  </span>
                                ))}
                              </span>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </Card>
                </>)}
              </div>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
