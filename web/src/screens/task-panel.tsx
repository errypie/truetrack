import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight, CloseIcon, ExternalIcon, SparkIcon } from '../icons';
import { api, errorText, type JiraView, type Task } from '../lib/api';
import { severityOf } from '../lib/severity';
import { formatDate, formatWhen } from '../lib/tasks';
import { CopyCode, FavoriteButton, RichText, SeverityBadge } from '../parts';
import { Button, cx, Notice, StatusPill, TypeBadge } from '../ui';
import { JiraSection } from './jira';

const HIDDEN_ATTRIBUTES = ['assigned_to', 'premigration_author', 'fixversion', 'br_jira'];

function Items({ title, items, accent }: { title: string; items: string[]; accent?: boolean }) {
  if (!items.length) return null;
  return (
    <div>
      <h4 className={cx('mb-1 text-xs font-semibold tracking-wide uppercase', accent ? 'text-accent' : 'text-muted')}>{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-[14px] text-fill marker:text-muted">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </div>
  );
}

/** Итог последнего анализа GigaCode по задаче — цветом оценки. */
function AnalysisBlock({ task }: { task: Task }) {
  // Свёрнуто до одной строки: главное в панели — описание; подробности по клику.
  const [open, setOpen] = useState(false);
  const a = task.analysis;
  if (!a) return null;
  const color = severityOf(a.severity).color;
  return (
    <section className="mt-5 rounded-2xl border-l-4 bg-card p-4" style={{ borderColor: color }} aria-label="Оценка анализа">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center gap-2 text-left">
        <SeverityBadge severity={a.severity} />
        <span className="min-w-0 flex-1 text-sm font-medium">На что обратить внимание</span>
        <ChevronDown className={cx('text-muted transition-transform', !open && '-rotate-90')} />
      </button>
      <p className="mt-2 text-[14px] text-text">{a.summary}</p>
      {open && (
        <div className="mt-3 space-y-3">
          <div>
            <h4 className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">Почему такая оценка</h4>
            <p className="text-[14px] whitespace-pre-wrap text-fill">{a.rationale}</p>
          </div>
          <Items title="Риски" items={a.risks} />
          <Items title="Рекомендации" items={a.recommendations} />
          <Items title="Вопросы команде" items={a.questions} accent />
          <a href={`#/runs/${a.runId}`} className="inline-block text-xs text-muted hover:text-text">Весь отчёт анализа →</a>
        </div>
      )}
    </section>
  );
}

/** Короткое саммари изменений — только для историй. */
function SummaryBlock({ task, snapshotId, busy }: { task: Task; snapshotId: number; busy: boolean }) {
  const client = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.startSummaries(snapshotId, [task.key], true),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['insights', snapshotId] }); },
  });
  const s = task.summary;
  const working = busy || run.isPending;
  return (
    <section className="mt-5 rounded-2xl bg-card p-4" aria-label="Саммари изменений">
      <div className="flex items-center gap-2">
        <SparkIcon className="text-accent" />
        <h3 className="flex-1 text-sm font-semibold">Кратко об изменениях</h3>
        <Button kind="ghost" className="!min-h-8 !px-2.5 !text-[13px]" onClick={() => run.mutate()} busy={working}>
          {working ? 'GigaCode думает…' : s ? 'Обновить' : 'Собрать'}
        </Button>
      </div>
      {s ? (
        <div className="mt-2 space-y-2 text-[14px]">
          {!s.current && <p className="text-xs text-s-review">Описание поменялось после саммари — стоит обновить.</p>}
          <p className="text-text">{s.summary}</p>
          {s.changes.length > 0 && <ul className="list-disc space-y-0.5 pl-5 text-fill marker:text-muted">{s.changes.map((c, i) => <li key={i}>{c}</li>)}</ul>}
          {s.security && <p className="rounded-xl bg-bg/60 px-3 py-2 text-fill"><span className="font-semibold text-accent">ИБ: </span>{s.security}</p>}
          <p className="text-xs text-muted">{formatWhen(s.createdAt)}</p>
        </div>
      ) : !working && <p className="mt-1 text-sm text-muted">Саммари ещё нет. GigaCode перескажет суть истории в 2–3 строках.</p>}
      {run.isError && <div className="mt-2"><Notice>{errorText(run.error)}</Notice></div>}
    </section>
  );
}

/** Боковая панель задачи. Стрелки ← → листают текущий список, Esc закрывает. Главное — описание. */
export function TaskPanel({ task, list, all, snapshotId, jira, summarizing, onClose, onOpen }: {
  task: Task; list: Task[]; all: Task[]; snapshotId: number; jira: JiraView | undefined; summarizing: string | null | undefined;
  onClose: () => void; onOpen: (t: Task) => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [facts, setFacts] = useState(false);
  const index = list.findIndex((t) => t.key === task.key);
  const prev = index > 0 ? list[index - 1] : undefined;
  const next = index >= 0 && index < list.length - 1 ? list[index + 1] : undefined;
  const known = useMemo(() => new Set(all.map((t) => t.key)), [all]);
  const openKey = (key: string) => { const t = all.find((x) => x.key === key); if (t) onOpen(t); };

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

  const attributes = Object.entries(task.attributes).filter(([code, a]) => a.value && !HIDDEN_ATTRIBUTES.includes(code));
  const details: [string, string][] = [
    ['Исполнитель', task.assignee || '—'], ['Приоритет', task.priority || '—'], ['Автор', task.author || '—'],
    ['Создана', task.created ? formatDate(task.created) : '—'], ['Fix version', task.fixVersion || '—'],
  ];
  const stripe = task.analysis ? severityOf(task.analysis.severity).color : undefined;

  return (
    <>
      <div className="fixed inset-0 z-30 bg-black/50 xl:bg-black/30" onClick={onClose} aria-hidden="true" />
      <aside role="dialog" aria-modal="true" aria-labelledby="task-title"
        className="slide-in fixed inset-y-0 right-0 z-40 flex w-full max-w-[720px] flex-col bg-raised shadow-2xl">
        {stripe && <div className="h-1 shrink-0" style={{ background: stripe }} aria-hidden="true" />}
        <header className="flex items-center gap-1.5 border-b border-line px-4 py-2.5 sm:px-5">
          <CopyCode value={task.key} className="!text-[15px] !text-text" />
          <TypeBadge category={task.category} kind={task.kind} />
          {task.analysis && <span className="hidden sm:inline-flex"><SeverityBadge severity={task.analysis.severity} small /></span>}
          <span className="ml-auto hidden text-xs text-muted sm:inline">{index >= 0 ? `${index + 1} из ${list.length}` : ''}</span>
          <FavoriteButton task={task} className="ml-auto size-9 sm:ml-1" />
          <button type="button" aria-label="Предыдущая" disabled={!prev} onClick={() => prev && onOpen(prev)} className="grid size-9 place-items-center rounded-full text-fill hover:bg-line disabled:opacity-30"><ChevronLeft /></button>
          <button type="button" aria-label="Следующая" disabled={!next} onClick={() => next && onOpen(next)} className="grid size-9 place-items-center rounded-full text-fill hover:bg-line disabled:opacity-30"><ChevronRight /></button>
          <button type="button" aria-label="Закрыть" onClick={onClose} className="grid size-9 place-items-center rounded-full text-fill hover:bg-line"><CloseIcon /></button>
        </header>
        <div className="flex-1 overflow-y-auto px-5 pt-5 pb-8 thin-bar sm:px-7">
          <h2 id="task-title" ref={heading} tabIndex={-1} className="text-[22px] leading-snug font-semibold focus:outline-none">
            {task.missing ? 'Карточка недоступна' : task.title || 'Без названия'}
          </h2>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <StatusPill group={task.statusGroup} status={task.status} />
            <span className={task.assignee ? 'text-fill' : 'text-late'}>{task.assignee || 'Без исполнителя'}</span>
            {task.jiraKeys.map((k) => <CopyCode key={k} value={k} />)}
          </div>
          {task.missing && <p className="mt-3 text-sm text-muted">{task.source === 'jira' ? 'Задача связана с релизом, но Jira её не вернула: ключа нет или у токена нет доступа.' : 'Задача есть в связях релиза, но СберТрек не вернул её карточку.'} Ответ виден в журнале.</p>}

          <AnalysisBlock key={`a-${task.key}`} task={task} />
          {task.category === 'story' && !task.missing && <SummaryBlock task={task} snapshotId={snapshotId} busy={summarizing === task.key} />}

          <section className="mt-5 rounded-2xl border border-line bg-bg/50 px-5 py-5 sm:px-6" aria-labelledby="desc-title">
            <h3 id="desc-title" className="mb-3 text-xs font-semibold tracking-wide text-muted uppercase">Описание</h3>
            {task.description
              ? <RichText text={task.description} known={known} onKey={openKey}
                  className="font-read text-[17px] leading-[1.75] text-text" />
              : <p className="text-muted">В карточке описания нет.</p>}
          </section>

          <JiraSection task={task} view={jira} snapshotId={snapshotId} known={known} onKey={openKey} />

          <button type="button" onClick={() => setFacts(!facts)} aria-expanded={facts} className="mt-5 flex items-center gap-2 text-sm font-medium text-fill hover:text-text">
            Поля задачи <ChevronDown className={cx('transition-transform', !facts && '-rotate-90')} />
          </button>
          {facts && (
            <dl className="mt-2 space-y-2 rounded-2xl bg-card p-4 text-sm">
              {[...details, ...attributes.map(([, a]) => [a.name, a.value] as [string, string])].map(([k, v], i) => (
                <div key={`${k}-${i}`} className="flex gap-3"><dt className="w-36 shrink-0 text-muted">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>
              ))}
            </dl>
          )}
        </div>
        {task.url && (
          <footer className="border-t border-line px-5 py-3 sm:px-7">
            <a href={task.url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-2 rounded-[14px] bg-accent px-4 font-semibold text-ink">
              Открыть в {task.source === 'jira' ? 'Jira' : 'СберТреке'} <ExternalIcon />
            </a>
          </footer>
        )}
      </aside>
    </>
  );
}
