import { useMemo, useState } from 'react';
import { ArrowRight, ChevronDown } from '../icons';
import type { Category, Comparison, Snapshot, Task } from '../lib/api';
import { useCompare, useReleases } from '../lib/queries';
import { useParams } from '../lib/router';
import { categoryOf, formatWhen, groupOf } from '../lib/tasks';
import { diffLines, diffStats, hunks, type DiffLine, type Part } from '../lib/text';
import { CopyCode } from '../parts';
import { Chip, cx, Empty, Loaded, TypeBadge } from '../ui';

const FIELD_NAMES: Record<string, string> = { status: 'Статус', assignee: 'Исполнитель', title: 'Название', priority: 'Приоритет', kind: 'Тип' };

type Kind = 'added' | 'removed' | 'changed';
interface Entry { kind: Kind; key: string; title: string; category: Category; categoryKind: string; task?: Task; fields: [string, string, string][]; lines: DiffLine[] }

const MARK: Record<Kind, { letter: string; label: string; color: string }> = {
  added: { letter: 'A', label: 'Добавлена', color: 'var(--color-accent)' },
  changed: { letter: 'M', label: 'Изменена', color: 'var(--color-s-review)' },
  removed: { letter: 'D', label: 'Убрана', color: 'var(--color-late)' },
};

function entries(d: Comparison, current: Map<string, Task>): Entry[] {
  const all = (text: string, kind: 'add' | 'del'): DiffLine[] =>
    text ? text.split('\n').map((line, i) => ({ kind, text: line, [kind === 'add' ? 'new' : 'old']: i + 1 })) : [];
  return [
    ...d.added.map((t): Entry => ({ kind: 'added', key: t.key, title: t.title, category: t.category, categoryKind: t.kind, task: current.get(t.key) ?? t, fields: [], lines: all(t.description, 'add') })),
    ...d.changed.map((c): Entry => {
      const task = current.get(c.key);
      const { description, ...rest } = c.changes;
      return {
        kind: 'changed', key: c.key, title: c.title, category: task?.category ?? 'other', categoryKind: task?.kind ?? '', task,
        fields: Object.entries(rest).map(([f, [from, to]]) => [f, from, to]),
        lines: description ? diffLines(description[0], description[1]) : [],
      };
    }),
    ...d.removed.map((t): Entry => ({ kind: 'removed', key: t.key, title: t.title, category: t.category, categoryKind: t.kind, fields: [], lines: all(t.description, 'del') })),
  ];
}

function Words({ parts, kind }: { parts: Part[]; kind: 'add' | 'del' }) {
  return <>{parts.map((p, i) => p.kind === 'same' ? <span key={i}>{p.text}</span>
    : <mark key={i} className={cx('rounded-[3px] text-inherit', kind === 'add' ? 'bg-accent/30' : 'bg-late/35')}>{p.text}</mark>)}</>;
}

/** Описание как в git: номера строк, +/−, подсветка изменённых слов, свёрнутые неизменные участки. */
function DescriptionDiff({ lines }: { lines: DiffLine[] }) {
  const [expanded, setExpanded] = useState(false);
  const shown = hunks(lines, expanded ? Number.MAX_SAFE_INTEGER : 2);
  return (
    <div className="overflow-hidden rounded-xl border border-line font-mono text-[13px] leading-relaxed">
      {shown.map((h, i) => h.type === 'skip' ? (
        <button key={i} type="button" onClick={() => setExpanded(true)} className="block w-full bg-bg/60 px-3 py-1 text-left font-sans text-xs text-muted hover:text-text">
          ⋯ {h.count} без изменений — показать
        </button>
      ) : h.lines.map((l, j) => (
        <div key={`${i}-${j}`} className={cx('grid grid-cols-[2.5rem_2.5rem_1.25rem_1fr]',
          l.kind === 'add' && 'bg-accent/[0.08]', l.kind === 'del' && 'bg-late/[0.10]')}>
          <span className="pr-2 text-right text-muted/60 select-none">{l.old ?? ''}</span>
          <span className="pr-2 text-right text-muted/60 select-none">{l.new ?? ''}</span>
          <span className={cx('text-center select-none', l.kind === 'add' ? 'text-accent' : l.kind === 'del' ? 'text-late' : 'text-muted/50')}>
            {l.kind === 'add' ? '+' : l.kind === 'del' ? '−' : ' '}
          </span>
          <span className={cx('min-w-0 pr-3 break-words whitespace-pre-wrap', l.kind === 'same' ? 'text-fill' : 'text-text')}>
            {l.parts && l.kind !== 'same' ? <Words parts={l.parts} kind={l.kind} /> : l.text || ' '}
          </span>
        </div>
      )))}
    </div>
  );
}

function EntryCard({ e, open, onToggle, onOpen }: { e: Entry; open: boolean; onToggle: () => void; onOpen: (t: Task) => void }) {
  const mark = MARK[e.kind];
  const stats = diffStats(e.lines);
  const hasBody = e.fields.length > 0 || e.lines.length > 0;
  return (
    <li className="overflow-hidden rounded-card bg-card">
      <div className="flex items-center gap-3 px-4 py-3">
        <span className="grid size-6 shrink-0 place-items-center rounded-md font-mono text-xs font-bold" title={mark.label}
          style={{ color: mark.color, background: `color-mix(in srgb, ${mark.color} 15%, transparent)` }}>{mark.letter}</span>
        <CopyCode value={e.key} />
        <button type="button" disabled={!e.task} onClick={() => e.task && onOpen(e.task)}
          className={cx('min-w-0 flex-1 truncate text-left font-medium enabled:hover:text-accent', e.kind === 'removed' && 'text-muted line-through')}>
          {e.title || 'Без названия'}
        </button>
        <span className="hidden sm:inline-flex"><TypeBadge category={e.category} kind={e.categoryKind} /></span>
        {e.lines.length > 0 && (
          <span className="shrink-0 font-mono text-xs">
            {stats.added > 0 && <span className="text-accent">+{stats.added}</span>}{' '}
            {stats.removed > 0 && <span className="text-late">−{stats.removed}</span>}
          </span>
        )}
        {hasBody && (
          <button type="button" onClick={onToggle} aria-expanded={open} aria-label={open ? 'Свернуть' : 'Развернуть'}
            className="grid size-8 shrink-0 place-items-center rounded-full text-muted hover:bg-line hover:text-text">
            <ChevronDown className={cx('transition-transform', !open && '-rotate-90')} />
          </button>
        )}
      </div>
      {open && hasBody && (
        <div className="space-y-3 border-t border-line px-4 py-3">
          {e.fields.length > 0 && (
            <dl className="space-y-1 text-[13px]">
              {e.fields.map(([field, from, to]) => (
                <div key={field} className="flex flex-wrap items-center gap-2">
                  <dt className="w-24 text-muted">{FIELD_NAMES[field] ?? field}</dt>
                  <dd className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-late/10 px-1.5 text-fill line-through decoration-late/60">{from || '—'}</span>
                    <ArrowRight className="text-muted" />
                    <span className="rounded bg-accent/10 px-1.5 font-medium" style={field === 'status' && e.task ? { color: groupOf(e.task.statusGroup).color } : undefined}>{to || '—'}</span>
                  </dd>
                </div>
              ))}
            </dl>
          )}
          {e.lines.length > 0 && (
            <div>
              <p className="mb-1.5 text-xs font-semibold tracking-wide text-muted uppercase">Описание</p>
              <DescriptionDiff lines={e.lines} />
            </div>
          )}
        </div>
      )}
    </li>
  );
}

type Show = 'all' | 'story' | 'defect' | 'description';

export function CompareView({ snapshot, snapshots, onOpen }: { snapshot: Snapshot; snapshots: number[]; onOpen: (t: Task) => void }) {
  const { params, set } = useParams();
  const entry = useReleases().data?.find((r) => r.release === snapshot.release && r.source === snapshot.source);
  const older = snapshots.filter((id) => id < snapshot.id);
  const requested = Number(params.get('base'));
  const base = older.includes(requested) ? requested : older[0] ?? null;
  const diff = useCompare(base, base === null ? null : snapshot.id);
  const byId = new Map(entry?.snapshots.map((s) => [s.id, s]));
  const current = useMemo(() => new Map(snapshot.tasks.map((t) => [t.key, t])), [snapshot]);
  const [show, setShow] = useState<Show>('all');
  const [toggled, setToggled] = useState<Set<string>>(new Set());
  const [allOpen, setAllOpen] = useState<boolean | null>(null);
  const list = useMemo(() => (diff.data ? entries(diff.data, current) : []), [diff.data, current]);

  if (base === null) {
    return <Empty title="Сравнивать не с чем" text="Это самый ранний снимок релиза. Обнови релиз из СберТрека или выбери более поздний снимок — появится сравнение." />;
  }
  // По умолчанию раскрыты изменения описаний и полей, а добавленные/убранные задачи свёрнуты.
  const isOpen = (e: Entry) => {
    const byDefault = allOpen ?? e.kind === 'changed';
    return toggled.has(e.key) ? !byDefault : byDefault;
  };
  const toggle = (key: string) => setToggled((s) => {
    const next = new Set(s);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const shown = list.filter((e) => show === 'all' || (show === 'description' ? e.kind === 'changed' && e.lines.length > 0 : e.category === show));
  const count = (k: Kind) => list.filter((e) => e.kind === k).length;
  const described = list.filter((e) => e.kind === 'changed' && e.lines.length).length;

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted">Было</span>
        <select className="field !min-h-10 !w-auto !bg-card !py-2" aria-label="Снимок для сравнения" value={base}
          onChange={(e) => set({ base: e.target.value })}>
          {older.map((id) => <option key={id} value={id}>{formatWhen(byId.get(id)?.fetchedAt ?? '')}</option>)}
        </select>
        <ArrowRight className="text-muted" />
        <span className="text-muted">стало</span>
        <span className="font-medium">{formatWhen(snapshot.fetchedAt)}</span>
      </div>
      <Loaded query={diff} heights={[80, 200, 200]}>
        {() => {
          if (!list.length) return <Empty title="Изменений нет" text="Состав, поля и описания задач совпадают." />;
          return (
            <>
              <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-2 rounded-card bg-card px-4 py-3 font-mono text-sm">
                <span className="text-accent">+{count('added')} добавлено</span>
                <span className="text-late">−{count('removed')} убрано</span>
                <span className="text-s-review">~{count('changed')} изменено</span>
                <span className="font-sans text-muted">описание поменялось у {described}</span>
                <button type="button" className="ml-auto font-sans text-fill hover:text-text" onClick={() => { setAllOpen(!(allOpen ?? false)); setToggled(new Set()); }}>
                  {allOpen ? 'Свернуть все' : 'Развернуть все'}
                </button>
              </div>
              <div className="-mx-4 mb-4 flex gap-2 overflow-x-auto px-4 no-bar sm:mx-0 sm:flex-wrap sm:px-0">
                <Chip on={show === 'all'} onClick={() => setShow('all')} count={list.length}>Все</Chip>
                <Chip on={show === 'story'} onClick={() => setShow('story')} dot={categoryOf('story').color} count={list.filter((e) => e.category === 'story').length}>Истории</Chip>
                <Chip on={show === 'defect'} onClick={() => setShow('defect')} dot={categoryOf('defect').color} count={list.filter((e) => e.category === 'defect').length}>Дефекты</Chip>
                <Chip on={show === 'description'} onClick={() => setShow('description')} count={described}>Изменено описание</Chip>
              </div>
              {shown.length
                ? <ul className="max-w-5xl space-y-2">{shown.map((e) => <EntryCard key={e.key} e={e} open={isOpen(e)} onToggle={() => toggle(e.key)} onOpen={onOpen} />)}</ul>
                : <Empty title="Нет таких изменений" />}
            </>
          );
        }}
      </Loaded>
    </>
  );
}
