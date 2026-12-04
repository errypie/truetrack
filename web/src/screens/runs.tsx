import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { ChevronDown } from '../icons';
import { api, errorText, type Answer, type Run, type RunReport, type RunState, type Severity } from '../lib/api';
import { useRun, useRuns } from '../lib/queries';
import { href } from '../lib/router';
import { questionsMarkdown, SEVERITIES, severityOf, severityRank } from '../lib/severity';
import { formatWhen } from '../lib/tasks';
import { Button, Card, Chip, cx, Empty, Key, Loaded, Notice, PageHeader, Progress } from '../ui';

const STATE: Record<RunState, { label: string; cls: string }> = {
  running: { label: 'Идёт', cls: 'text-s-progress' },
  done: { label: 'Готово', cls: 'text-accent' },
  paused: { label: 'На паузе', cls: 'text-s-review' },
  stopped: { label: 'Остановлен', cls: 'text-muted' },
  failed: { label: 'Ошибка', cls: 'text-late' },
};
const stateOf = (s: RunState) => STATE[s] ?? { label: s, cls: 'text-muted' };

function SeverityBar({ run }: { run: Run }) {
  return (
    <span className="flex h-1.5 overflow-hidden rounded-full bg-line" aria-hidden="true">
      {SEVERITIES.map((s) => run.severity[s.id]
        ? <span key={s.id} style={{ width: `${(run.severity[s.id]! / run.total) * 100}%`, background: s.color }} /> : null)}
      {run.errors > 0 && <span style={{ width: `${(run.errors / run.total) * 100}%`, background: 'var(--color-s-other)' }} />}
    </span>
  );
}

export function RunList({ runs }: { runs: Run[] }) {
  return (
    <Card className="overflow-hidden">
      <ul>
        {runs.map((r) => (
          <li key={r.id} className="border-b border-line last:border-0">
            <a href={href(`/runs/${r.id}`)} className="block px-5 py-3.5 hover:bg-raised">
              <span className="flex items-center gap-3">
                <span className="min-w-0 flex-1 truncate font-medium">{r.prompt}</span>
                <span className={cx('text-sm font-medium', stateOf(r.state).cls)}>{stateOf(r.state).label}</span>
              </span>
              <span className="mt-1 flex flex-wrap items-center gap-x-3 text-[13px] text-muted">
                <span className="font-mono">{r.release}</span><span>{formatWhen(r.createdAt)}</span>
                {(r.severity.critical ?? 0) > 0 && <span style={{ color: severityOf('critical').color }}>критических {r.severity.critical}</span>}
                {r.errors > 0 && <span className="text-late">с ошибкой {r.errors}</span>}
                <span className="ml-auto">{r.done} из {r.total}</span>
              </span>
              <span className="mt-2 block"><SeverityBar run={r} /></span>
            </a>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function RunsScreen() {
  const runs = useRuns();
  return (
    <>
      <PageHeader title="Анализ" sub="Запуски GigaCode по всем релизам текущего подключения" />
      <Loaded query={runs} heights={[80, 80, 80]}>
        {(list) => list.length ? <div className="max-w-3xl"><RunList runs={list} /></div>
          : <Empty title="Запусков нет" text="Открой релиз и перейди на вкладку «Анализ»." />}
      </Loaded>
    </>
  );
}

function RunControls({ run }: { run: RunReport }) {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ['run', run.id] });
    void client.invalidateQueries({ queryKey: ['runs'] });
  };
  const resume = useMutation({ mutationFn: () => api.resumeRun(run.id), onSuccess: refresh });
  const stop = useMutation({ mutationFn: () => api.stopRun(run.id), onSuccess: refresh });
  const left = run.total - run.done;
  const failure = resume.error ?? stop.error;
  if (!run.active && left <= 0 && !failure) return null;
  return (
    <div className="mt-4 flex flex-wrap items-center gap-3">
      {run.active
        ? <Button kind="danger" onClick={() => stop.mutate()} busy={stop.isPending}>Остановить</Button>
        : left > 0 && <>
            <Button onClick={() => resume.mutate()} busy={resume.isPending}>Продолжить · осталось {left}</Button>
            <span className="text-sm text-muted">
              Готовые ответы сохранены — отправятся только оставшиеся карточки{run.errors ? ', включая карточки с ошибкой' : ''}.
            </span>
          </>}
      {failure && <div className="w-full"><Notice>{errorText(failure)}</Notice></div>}
    </div>
  );
}

function Section({ title, children, accent }: { title: string; children: React.ReactNode; accent?: boolean }) {
  return (
    <div>
      <h4 className={cx('mb-1.5 text-[13px] font-semibold tracking-wide uppercase', accent ? 'text-accent' : 'text-muted')}>{title}</h4>
      {children}
    </div>
  );
}

function Items({ title, items, accent }: { title: string; items: string[]; accent?: boolean }) {
  if (!items.length) return null;
  return (
    <Section title={title} accent={accent}>
      <ul className="list-disc space-y-1 pl-5 text-fill marker:text-muted">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </Section>
  );
}

function SeverityBadge({ severity }: { severity: Severity }) {
  const s = severityOf(severity);
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[13px] font-semibold"
      style={{ color: s.color, background: `color-mix(in srgb, ${s.color} 14%, transparent)` }}>
      <span className="size-1.5 rounded-full" style={{ background: s.color }} aria-hidden="true" />{s.label}
    </span>
  );
}

function Raw({ text }: { text: string }) {
  if (!text) return null;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted hover:text-text">Ответ GigaCode как есть</summary>
      <pre className="mt-2 max-h-80 overflow-auto rounded-[12px] bg-bg/60 p-3 text-[13px] whitespace-pre-wrap text-fill">{text}</pre>
    </details>
  );
}

function AnswerBody({ a }: { a: Answer }) {
  if (a.status === 'error') return <div className="space-y-3"><Notice>{a.error}</Notice><Raw text={a.raw} /></div>;
  if (!a.result) return <div className="whitespace-pre-wrap text-fill">{a.raw}</div>;
  const r = a.result;
  return (
    <div className="space-y-4">
      <p className="text-text">{r.summary}</p>
      <Section title="Почему такая оценка"><p className="whitespace-pre-wrap text-fill">{r.rationale}</p></Section>
      <Items title="Риски" items={r.risks} />
      <Items title="Рекомендации" items={r.recommendations} />
      <Items title="Вопросы команде" items={r.questions} accent />
      <Raw text={a.raw} />
    </div>
  );
}

type Filter = Severity | 'error' | 'all';

export function RunScreen({ id }: { id: number }) {
  const run = useRun(id);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [all, setAll] = useState(false);
  const [filter, setFilter] = useState<Filter>('all');
  const [copied, setCopied] = useState(false);
  const isOpen = (key: string) => (all ? !open.has(key) : open.has(key));
  const toggle = (key: string) => setOpen((s) => {
    const next = new Set(s);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  return (
    <Loaded query={run} heights={[120, 200, 200]}>
      {(r) => {
        const shown = r.answers
          .filter((a) => filter === 'all' || (filter === 'error' ? a.status === 'error' : a.result?.severity === filter))
          .sort((x, y) => severityRank(x) - severityRank(y));
        const questions = r.answers.reduce((n, a) => n + (a.result?.questions.length ?? 0), 0);
        const copy = () => {
          void navigator.clipboard?.writeText(questionsMarkdown(r.release, r.answers)).then(() => {
            setCopied(true);
            setTimeout(() => { setCopied(false); }, 1500);
          });
        };
        return (
          <>
            <PageHeader title={r.prompt} sub={<>
              <a className="font-mono text-accent" href={href(`/r/${encodeURIComponent(r.release)}`, { s: r.snapshotId, view: 'analysis' })}>{r.release}</a>
              {' · '}{formatWhen(r.createdAt)}
            </>}>
              {questions > 0 && <button type="button" className="text-sm text-fill hover:text-text" onClick={copy}>
                {copied ? 'Скопировано' : `Скопировать вопросы · ${questions}`}
              </button>}
              <button type="button" className="text-sm text-fill hover:text-text" onClick={() => { setAll(!all); setOpen(new Set()); }}>
                {all ? 'Свернуть все' : 'Развернуть все'}
              </button>
            </PageHeader>
            <Card className="mb-5 p-5">
              <div className="mb-3 flex items-baseline justify-between gap-3">
                <span className={cx('font-medium', stateOf(r.state).cls)}>{stateOf(r.state).label}</span>
                <span className="text-sm text-muted">разобрано {r.done} из {r.total}{r.errors ? ` · с ошибкой ${r.errors}` : ''}</span>
              </div>
              <Progress part={r.done} whole={r.total} />
              {r.active && <p className="mt-3 text-sm text-muted" role="status">Отчёт обновляется по мере ответов GigaCode.</p>}
              {r.error && <div className="mt-3"><Notice tone={r.state === 'failed' ? 'error' : 'info'}>{r.error}</Notice></div>}
              <RunControls run={r} />
            </Card>
            {r.answers.length > 0 && (
              <div className="mb-4 flex gap-2 overflow-x-auto pb-1" role="group" aria-label="Фильтр по оценке">
                <Chip on={filter === 'all'} onClick={() => setFilter('all')} count={r.answers.length}>Все</Chip>
                {SEVERITIES.filter((s) => r.severity[s.id]).map((s) => (
                  <Chip key={s.id} on={filter === s.id} onClick={() => setFilter(s.id)} count={r.severity[s.id]} dot={s.color}>{s.label}</Chip>
                ))}
                {r.errors > 0 && <Chip on={filter === 'error'} onClick={() => setFilter('error')} count={r.errors} dot="var(--color-late)">Ошибки</Chip>}
              </div>
            )}
            <ul className="max-w-4xl space-y-3">
              {shown.map((a) => (
                <li key={a.key}>
                  <Card>
                    <button type="button" aria-expanded={isOpen(a.key)} onClick={() => toggle(a.key)} className="flex w-full items-start gap-3 px-5 py-4 text-left">
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-3">
                          <Key>{a.key}</Key>
                          {a.result ? <SeverityBadge severity={a.result.severity} />
                            : a.status === 'error' && <span className="text-[13px] font-semibold text-late">Ошибка</span>}
                        </span>
                        <span className="mt-1.5 line-clamp-2 block font-medium">{a.title}</span>
                        {!isOpen(a.key) && (a.result?.summary || a.error) && (
                          <span className={cx('mt-1 line-clamp-2 block text-sm', a.result ? 'text-muted' : 'text-late')}>{a.result?.summary ?? a.error}</span>
                        )}
                      </span>
                      <ChevronDown className={cx('mt-0.5 shrink-0 text-muted transition-transform', !isOpen(a.key) && '-rotate-90')} />
                    </button>
                    {isOpen(a.key) && <div className="border-t border-line px-5 py-4 text-[15px] leading-relaxed"><AnswerBody a={a} /></div>}
                  </Card>
                </li>
              ))}
            </ul>
          </>
        );
      }}
    </Loaded>
  );
}
