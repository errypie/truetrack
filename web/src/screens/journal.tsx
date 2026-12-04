import { useEffect, useRef, useState } from 'react';
import { api, errorText, type JournalEvent } from '../lib/api';
import { Button, Card, Chip, cx, Notice, PageHeader } from '../ui';

/** Журнал запросов: опрос раз в секунду, новые сверху. */
export function JournalScreen() {
  const [events, setEvents] = useState<JournalEvent[]>([]);
  const [paused, setPaused] = useState(false);
  const [onlyErrors, setOnlyErrors] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const last = useRef(0);

  useEffect(() => {
    if (paused) return;
    let alive = true;
    const tick = async () => {
      try {
        const fresh = await api.journal(last.current);
        if (!alive) return;
        setError(null);
        if (fresh.length) {
          last.current = fresh.at(-1)!.id;
          setEvents((e) => [...fresh.reverse(), ...e].slice(0, 300));
        }
      } catch (e) {
        if (alive) setError(e);
      }
    };
    void tick();
    const id = setInterval(tick, 1000);
    return () => { alive = false; clearInterval(id); };
  }, [paused]);

  const shown = onlyErrors ? events.filter((e) => e.failed) : events;
  return (
    <>
      <PageHeader title="Журнал" sub="Запросы к СберТреку и GigaCode с ответами. Cookie и токены скрыты. Хранится 300 последних событий в памяти.">
        <Chip on={onlyErrors} onClick={() => setOnlyErrors(!onlyErrors)} count={events.filter((e) => e.failed).length}>Только ошибки</Chip>
        <Button kind={paused ? 'primary' : 'plain'} onClick={() => setPaused(!paused)}>{paused ? 'Продолжить' : 'Пауза'}</Button>
      </PageHeader>
      {error !== null && <div className="mb-3"><Notice>{errorText(error)}</Notice></div>}
      <Card className="overflow-hidden">
        {shown.length ? (
          <ol>
            {shown.map((e) => (
              <li key={e.id} className="border-b border-line last:border-0">
                <details className="group">
                  <summary className={cx('flex list-none items-baseline gap-3 px-5 py-2.5 text-sm hover:bg-raised', !e.body && !e.note && 'cursor-default')}>
                    <span className="w-10 shrink-0 text-right font-mono text-xs text-muted">#{e.id}</span>
                    <time className="w-24 shrink-0 font-mono text-xs text-muted">{e.time.slice(11, 23)}</time>
                    <span className="w-24 shrink-0 text-xs text-fill">{e.source}</span>
                    <span className={cx('min-w-0 flex-1', e.failed && 'text-late')}>{e.message}</span>
                    {(e.body || e.note) && <span className="text-xs text-muted group-open:hidden">JSON</span>}
                  </summary>
                  {(e.body || e.note) && (
                    <div className="bg-bg/60 px-5 py-3">
                      {e.note && <p className="mb-2 text-xs text-muted">{e.note}</p>}
                      {e.body && <pre className="code max-h-[60vh] overflow-auto text-fill thin-bar">{e.body}</pre>}
                    </div>
                  )}
                </details>
              </li>
            ))}
          </ol>
        ) : <p className="p-6 text-sm text-muted">{onlyErrors ? 'Ошибок нет.' : 'Событий пока нет.'}</p>}
      </Card>
    </>
  );
}
