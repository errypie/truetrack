import { useEffect, useRef } from 'react';
import { ChevronLeft, ChevronRight, CloseIcon, ExternalIcon } from '../icons';
import type { Task } from '../lib/api';
import { formatDate } from '../lib/tasks';
import { Key, StatusPill, TypeBadge } from '../ui';

/** Боковая панель задачи. Стрелки ← → листают текущий список, Esc закрывает. */
export function TaskPanel({ task, list, onClose, onOpen }: { task: Task; list: Task[]; onClose: () => void; onOpen: (t: Task) => void }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const index = list.findIndex((t) => t.key === task.key);
  const prev = index > 0 ? list[index - 1] : undefined;
  const next = index >= 0 && index < list.length - 1 ? list[index + 1] : undefined;

  useEffect(() => { heading.current?.focus(); }, [task.key]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement) return;
      if (e.key === 'Escape') onClose();
      if (e.key === 'ArrowLeft' && prev) onOpen(prev);
      if (e.key === 'ArrowRight' && next) onOpen(next);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [prev, next, onClose, onOpen]);

  const attributes = Object.entries(task.attributes).filter(([code, a]) => a.value && !['assigned_to', 'premigration_author', 'fixversion', 'br_jira'].includes(code));
  const facts: [string, string][] = [
    ['Статус', task.status || '—'], ['Исполнитель', task.assignee || '—'], ['Приоритет', task.priority || '—'],
    ['Автор', task.author || '—'], ['Создана', task.created ? formatDate(task.created) : '—'], ['Fix version', task.fixVersion || '—'],
  ];

  return (
    <>
      <div className="fixed inset-0 z-30 bg-black/50 xl:bg-black/30" onClick={onClose} aria-hidden="true" />
      <aside role="dialog" aria-modal="true" aria-labelledby="task-title"
        className="slide-in fixed inset-y-0 right-0 z-40 flex w-full max-w-[560px] flex-col bg-raised shadow-2xl">
        <header className="flex items-center gap-2 border-b border-line px-5 py-3">
          <Key>{task.key}</Key>
          <TypeBadge category={task.category} kind={task.kind} />
          <span className="ml-auto text-xs text-muted">{index >= 0 ? `${index + 1} из ${list.length}` : ''}</span>
          <button type="button" aria-label="Предыдущая" disabled={!prev} onClick={() => prev && onOpen(prev)} className="grid size-9 place-items-center rounded-full text-fill hover:bg-line disabled:opacity-30"><ChevronLeft /></button>
          <button type="button" aria-label="Следующая" disabled={!next} onClick={() => next && onOpen(next)} className="grid size-9 place-items-center rounded-full text-fill hover:bg-line disabled:opacity-30"><ChevronRight /></button>
          <button type="button" aria-label="Закрыть" onClick={onClose} className="grid size-9 place-items-center rounded-full text-fill hover:bg-line"><CloseIcon /></button>
        </header>
        <div className="flex-1 overflow-y-auto px-6 py-5 thin-bar">
          <h2 id="task-title" ref={heading} tabIndex={-1} className="text-xl leading-snug font-semibold">
            {task.missing ? 'Карточка недоступна' : task.title || 'Без названия'}
          </h2>
          <div className="mt-2"><StatusPill group={task.statusGroup} status={task.status} /></div>
          {task.missing && <p className="mt-3 text-sm text-muted">Задача есть в связях релиза, но СберТрек не вернул её карточку. Ответ виден в журнале.</p>}
          <dl className="mt-5 grid grid-cols-2 gap-x-4 gap-y-3 rounded-2xl bg-card p-4 text-sm">
            {facts.map(([k, v]) => (
              <div key={k} className="min-w-0"><dt className="text-muted">{k}</dt><dd className="mt-0.5 truncate">{v}</dd></div>
            ))}
          </dl>
          {task.jiraKeys.length > 0 && (
            <div className="mt-4 text-sm">
              <span className="text-muted">Jira: </span>
              {task.jiraKeys.map((k) => <span key={k} className="mr-2 rounded-lg bg-card px-2 py-0.5 font-mono text-[13px]">{k}</span>)}
            </div>
          )}
          <h3 className="mt-6 mb-2 font-medium">Описание</h3>
          <p className="text-[15px] leading-relaxed whitespace-pre-wrap text-fill">{task.description || 'В краткой карточке описания нет.'}</p>
          {attributes.length > 0 && (
            <>
              <h3 className="mt-6 mb-2 font-medium">Атрибуты</h3>
              <dl className="space-y-2 text-sm">
                {attributes.map(([code, a]) => (
                  <div key={code} className="flex gap-3"><dt className="w-40 shrink-0 text-muted">{a.name}</dt><dd className="min-w-0">{a.value}</dd></div>
                ))}
              </dl>
            </>
          )}
        </div>
        {task.url && (
          <footer className="border-t border-line px-6 py-4">
            <a href={task.url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-2 rounded-[14px] bg-accent px-4 font-semibold text-ink">
              Открыть в СберТреке <ExternalIcon />
            </a>
          </footer>
        )}
      </aside>
    </>
  );
}
