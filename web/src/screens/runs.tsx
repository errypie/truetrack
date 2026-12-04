import { useState } from 'react';
import { ChevronDown } from '../icons';
import type { Run } from '../lib/api';
import { useRun, useRuns } from '../lib/queries';
import { href } from '../lib/router';
import { formatWhen } from '../lib/tasks';
import { Card, cx, Empty, Key, Loaded, Notice, PageHeader, Progress } from '../ui';

const STATE = {
  running: { label: 'Идёт', cls: 'text-s-progress' },
  done: { label: 'Готово', cls: 'text-accent' },
  failed: { label: 'Остановлен', cls: 'text-late' },
} as const;

export function RunList({ runs }: { runs: Run[] }) {
  return (
    <Card className="overflow-hidden">
      <ul>
        {runs.map((r) => (
          <li key={r.id} className="border-b border-line last:border-0">
            <a href={href(`/runs/${r.id}`)} className="block px-5 py-3.5 hover:bg-raised">
              <span className="flex items-center gap-3">
                <span className="min-w-0 flex-1 truncate font-medium">{r.prompt}</span>
                <span className={cx('text-sm font-medium', STATE[r.state].cls)}>{STATE[r.state].label}</span>
              </span>
              <span className="mt-1 flex items-center gap-3 text-[13px] text-muted">
                <span className="font-mono">{r.release}</span><span>{formatWhen(r.createdAt)}</span><span className="ml-auto">{r.done} из {r.total}</span>
              </span>
              <span className="mt-2 block"><Progress part={r.done} whole={r.total} color={r.state === 'failed' ? 'var(--color-late)' : undefined} /></span>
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

export function RunScreen({ id }: { id: number }) {
  const run = useRun(id);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [all, setAll] = useState(true);
  const isOpen = (key: string) => (all ? !open.has(key) : open.has(key));
  const toggle = (key: string) => setOpen((s) => {
    const next = new Set(s);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  return (
    <Loaded query={run} heights={[120, 200, 200]}>
      {(r) => (
        <>
          <PageHeader title={r.prompt} sub={<>
            <a className="font-mono text-accent" href={href(`/r/${encodeURIComponent(r.release)}`, { s: r.snapshotId, view: 'analysis' })}>{r.release}</a>
            {' · '}{formatWhen(r.createdAt)}
          </>}>
            <button type="button" className="text-sm text-fill hover:text-text" onClick={() => { setAll(!all); setOpen(new Set()); }}>
              {all ? 'Свернуть все' : 'Развернуть все'}
            </button>
          </PageHeader>
          <Card className="mb-5 p-5">
            <div className="mb-3 flex items-baseline justify-between">
              <span className={cx('font-medium', STATE[r.state].cls)}>{STATE[r.state].label}</span>
              <span className="text-sm text-muted">{r.done} из {r.total}</span>
            </div>
            <Progress part={r.done} whole={r.total} color={r.state === 'failed' ? 'var(--color-late)' : undefined} />
            {r.state === 'running' && <p className="mt-3 text-sm text-muted" role="status">Отчёт обновляется каждые 3 секунды.</p>}
            {r.error && <div className="mt-3"><Notice>{r.error}</Notice></div>}
          </Card>
          <ul className="max-w-4xl space-y-3">
            {r.answers.map((a) => (
              <li key={a.key}>
                <Card>
                  <button type="button" aria-expanded={isOpen(a.key)} onClick={() => toggle(a.key)} className="flex w-full items-center gap-3 px-5 py-4 text-left">
                    <Key>{a.key}</Key><span className="min-w-0 flex-1 truncate font-medium">{a.title}</span>
                    <ChevronDown className={cx('text-muted transition-transform', !isOpen(a.key) && '-rotate-90')} />
                  </button>
                  {isOpen(a.key) && <div className="border-t border-line px-5 py-4 text-[15px] leading-relaxed whitespace-pre-wrap text-fill">{a.answer}</div>}
                </Card>
              </li>
            ))}
          </ul>
        </>
      )}
    </Loaded>
  );
}
