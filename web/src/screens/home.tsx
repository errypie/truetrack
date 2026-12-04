import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { ArrowRight, RefreshIcon } from '../icons';
import { api, errorText, type Release } from '../lib/api';
import { useReleases, useStatus } from '../lib/queries';
import { href, navigate } from '../lib/router';
import { formatWhen, percent } from '../lib/tasks';
import { Button, Card, Empty, Loaded, Notice, PageHeader, Progress } from '../ui';
import { CookieCard } from './connection';

function LoadForm({ demoRelease, disabled }: { demoRelease: string | null; disabled: boolean }) {
  const [release, setRelease] = useState(demoRelease ?? '');
  const client = useQueryClient();
  const load = useMutation({
    mutationFn: ({ key, refresh }: { key: string; refresh: boolean }) => api.load(key, refresh),
    onSuccess: (result, { key }) => {
      void client.invalidateQueries({ queryKey: ['releases'] });
      navigate(`/r/${encodeURIComponent(key.trim().toUpperCase())}`, { s: result.snapshotId });
    },
  });
  const submit = (refresh: boolean) => release.trim() && load.mutate({ key: release, refresh });
  return (
    <Card className="p-5" as="section">
      <h2 className="font-semibold">Открыть релиз</h2>
      <p className="mt-1 text-sm text-muted">
        Ключ релиза в СберТреке. Если релиз уже загружался, откроется сохранённый снимок.
      </p>
      <form className="mt-4 flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); submit(false); }}>
        <input className="field font-mono uppercase sm:max-w-xs" value={release} onChange={(e) => setRelease(e.target.value)}
          placeholder="PROJECT-123" aria-label="Ключ релиза" autoComplete="off" spellCheck={false} />
        <Button type="submit" disabled={disabled || !release.trim()} busy={load.isPending && !load.variables?.refresh}>
          Открыть <ArrowRight />
        </Button>
        <Button kind="plain" disabled={disabled || !release.trim()} busy={load.isPending && load.variables?.refresh} onClick={() => submit(true)}>
          <RefreshIcon /> Загрузить заново
        </Button>
      </form>
      {load.isPending && <p className="mt-3 text-sm text-muted" role="status">Загружаем состав из СберТрека… Ход загрузки виден в <a className="text-accent" href="#/journal">журнале</a>.</p>}
      {load.isError && <div className="mt-3"><Notice>{errorText(load.error)}</Notice></div>}
    </Card>
  );
}

function ReleaseCard({ release }: { release: Release }) {
  const last = release.snapshots[0]!;
  const ready = percent(last.done, last.total);
  return (
    <a href={href(`/r/${encodeURIComponent(release.release)}`)}
      className="group block rounded-card bg-card p-5 transition-colors hover:bg-raised">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate font-mono text-lg font-semibold">{release.release}</p>
          <p className="mt-0.5 text-sm text-muted">{formatWhen(last.fetchedAt)}</p>
        </div>
        <span className="text-2xl font-semibold text-accent">{ready}%</span>
      </div>
      <div className="mt-4"><Progress part={last.done} whole={last.total} /></div>
      <dl className="mt-4 grid grid-cols-3 gap-2 text-sm">
        <div><dt className="text-muted">Задач</dt><dd className="font-semibold">{last.total}</dd></div>
        <div><dt className="text-muted">Готово</dt><dd className="font-semibold">{last.done}</dd></div>
        <div><dt className="text-muted">Дефектов</dt><dd className="font-semibold">{last.defects}</dd></div>
      </dl>
      {release.snapshots.length > 1 && (
        <p className="mt-3 text-xs text-muted">Снимков: {release.snapshots.length}</p>
      )}
    </a>
  );
}

export function HomeScreen() {
  const status = useStatus();
  const releases = useReleases();
  const s = status.data;
  const needsCookie = s?.mode === 'live' && !s.tracker.hasCookie;
  return (
    <>
      <PageHeader title="Релизы" sub={s?.mode === 'demo' ? 'Деморежим: вымышленный релиз DEMO-42 с двумя снимками' : s?.tracker.origin} />
      <div className="grid gap-3 xl:grid-cols-2">
        {s && needsCookie && <CookieCard status={s} />}
        {s && <LoadForm demoRelease={s.demoRelease} disabled={needsCookie} />}
      </div>
      <h2 className="mt-8 mb-3 px-1 font-medium">Сохранённые <span className="text-[13px] font-normal text-muted">{releases.data?.length ?? ''}</span></h2>
      <Loaded query={releases} heights={[180, 180]}>
        {(list) => list.length ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {list.map((r) => <ReleaseCard key={r.release} release={r} />)}
          </div>
        ) : <Empty title="Пока пусто" text="Открой релиз по ключу — его снимок сохранится здесь." />}
      </Loaded>
    </>
  );
}
