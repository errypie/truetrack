import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, ChevronDown, PencilIcon, RefreshIcon, SearchIcon } from '../icons';
import { api, errorText, type Release } from '../lib/api';
import { useReleases, useStatus, useSystems } from '../lib/queries';
import { href, navigate, releaseHref, useParams } from '../lib/router';
import { systemOf } from '../lib/text';
import { formatWhen, percent } from '../lib/tasks';
import { Button, Card, cx, Empty, Loaded, Notice, PageHeader, Progress } from '../ui';
import { CookieCard } from './connection';

/** Откуда грузить релиз: СберТрек, все серверы Jira сразу или один из них. */
function sourceOptions(servers: string[]): [string, string][] {
  if (!servers.length) return [];
  const options: [string, string][] = [['sbertrack', 'СберТрек'], ['jira', servers.length > 1 ? 'Jira — все серверы' : 'Jira']];
  if (servers.length > 1) servers.forEach((s) => options.push([`jira:${s}`, s]));
  return options;
}

function LoadForm({ demoRelease, disabled, jiraServers }: { demoRelease: string | null; disabled: boolean; jiraServers: string[] }) {
  const [release, setRelease] = useState(demoRelease ?? '');
  const [source, setSource] = useState('sbertrack');
  const fromJira = source.startsWith('jira');
  const sources = sourceOptions(jiraServers);
  const client = useQueryClient();
  const load = useMutation({
    mutationFn: ({ key, refresh }: { key: string; refresh: boolean }) => api.load(key, refresh, source),
    onSuccess: (result, { key }) => {
      void client.invalidateQueries({ queryKey: ['releases'] });
      navigate(`/r/${encodeURIComponent(key.trim().toUpperCase())}`, { s: result.snapshotId, ...(result.source === 'jira' ? { src: 'jira' } : {}) });
    },
    onSettled: () => { void client.invalidateQueries({ queryKey: ['status'] }); },
  });
  const submit = (refresh: boolean) => release.trim() && load.mutate({ key: release, refresh });
  const blocked = disabled && !fromJira;
  return (
    <Card className="p-5" as="section">
      <h2 className="font-semibold">Открыть релиз</h2>
      <p className="mt-1 text-sm text-muted">
        {fromJira
          ? 'Ключ задачи релиза в Jira: в релиз попадут связанные с ней задачи (Issue Links) и подзадачи.'
          : 'Ключ релиза в СберТреке.'} Если релиз уже загружался, откроется сохранённый снимок.
      </p>
      <form className="mt-4 flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); submit(false); }}>
        {sources.length > 0 && (
          <select className="field shrink-0 sm:!w-auto sm:!min-w-44" aria-label="Откуда загрузить" value={source} onChange={(e) => setSource(e.target.value)}>
            {sources.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        )}
        <input className="field font-mono uppercase sm:max-w-xs" value={release} onChange={(e) => setRelease(e.target.value)}
          placeholder="PROJECT-123" aria-label="Ключ релиза" autoComplete="off" spellCheck={false} />
        <Button type="submit" disabled={blocked || !release.trim()} busy={load.isPending && !load.variables?.refresh}>
          Открыть <ArrowRight />
        </Button>
        <Button kind="plain" disabled={blocked || !release.trim()} busy={load.isPending && load.variables?.refresh} onClick={() => submit(true)}>
          <RefreshIcon /> Загрузить заново
        </Button>
      </form>
      {load.isPending && <p className="mt-3 text-sm text-muted" role="status">Загружаем состав из {fromJira ? (source.includes(':') ? `«${source.slice(5)}»` : 'Jira') : 'СберТрека'}… Ход загрузки виден в <a className="text-accent" href="#/journal">журнале</a>.</p>}
      {load.isError && <div className="mt-3"><Notice>{errorText(load.error)}</Notice></div>}
    </Card>
  );
}

function ReleaseCard({ release }: { release: Release }) {
  const last = release.snapshots[0]!;
  const ready = percent(last.done, last.total);
  return (
    <a href={releaseHref(release)}
      className="group block rounded-card bg-card p-5 transition-colors hover:bg-raised">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex items-center gap-2 font-mono text-lg font-semibold">
            <span className="truncate">{release.release}</span>
            {release.source === 'jira' && <span className="shrink-0 rounded-md bg-line px-1.5 py-0.5 font-sans text-[11px] font-semibold text-fill" title={release.jiraServer || 'Все серверы Jira'}>Jira</span>}
          </p>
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

function SystemName({ code, name }: { code: string; name?: string }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(name ?? '');
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.setSystem(code, value),
    onSuccess: (data) => { client.setQueryData(['systems'], data); setEditing(false); },
  });
  useEffect(() => { setValue(name ?? ''); }, [name]);
  if (editing) {
    return (
      <form className="flex flex-1 items-center gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <input className="field !min-h-9 max-w-xs !py-1.5" autoFocus value={value} onChange={(e) => setValue(e.target.value)}
          placeholder="Название АС или ФП" aria-label={`Название системы ${code}`} maxLength={120}
          onKeyDown={(e) => { if (e.key === 'Escape') setEditing(false); }} />
        <Button type="submit" className="!min-h-9" busy={save.isPending}>Сохранить</Button>
        <Button kind="ghost" className="!min-h-9" onClick={() => setEditing(false)}>Отмена</Button>
      </form>
    );
  }
  return (
    <button type="button" onClick={() => setEditing(true)} className="group inline-flex min-w-0 items-center gap-2 text-left">
      <span className={cx('truncate', name ? 'text-text' : 'text-muted')}>{name || 'Назвать систему'}</span>
      <PencilIcon className="shrink-0 text-muted opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" />
    </button>
  );
}

/** Релизы одной АС/ФП: код системы — часть ключа релиза до номера (UVZ-12345 → UVZ). */
function SystemSection({ code, name, releases, open, onToggle }: { code: string; name?: string; releases: Release[]; open: boolean; onToggle: () => void }) {
  const tasks = releases.reduce((n, r) => n + r.snapshots[0]!.total, 0);
  return (
    <section id={`system-${code}`} className="scroll-mt-6">
      <h2 className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 px-1">
        <button type="button" onClick={onToggle} aria-expanded={open} aria-label={`${open ? 'Свернуть' : 'Развернуть'} ${code}`}
          className="flex items-center gap-2 rounded-lg font-mono text-lg font-semibold">
          <ChevronDown className={cx('text-muted transition-transform', !open && '-rotate-90')} />{code}
        </button>
        <span className="flex min-w-0 flex-1 items-center gap-3 font-medium"><SystemName code={code} name={name} /></span>
        <span className="text-[13px] text-muted">релизов {releases.length} · задач {tasks}</span>
      </h2>
      {open && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {releases.map((r) => <ReleaseCard key={`${r.source}-${r.release}`} release={r} />)}
        </div>
      )}
    </section>
  );
}

function Releases({ list }: { list: Release[] }) {
  const systems = useSystems().data ?? {};
  const { params, set } = useParams();
  const [query, setQuery] = useState('');
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const focus = params.get('system');
  const groups = useMemo(() => {
    const q = query.trim().toLocaleLowerCase('ru');
    const map = new Map<string, Release[]>();
    for (const r of list) {
      const code = systemOf(r.release);
      if (q && !`${r.release} ${systems[code] ?? ''}`.toLocaleLowerCase('ru').includes(q)) continue;
      map.set(code, [...(map.get(code) ?? []), r]);
    }
    return [...map.entries()].sort((a, b) => a[0].localeCompare(b[0], 'ru'))
      .map(([code, rs]) => [code, rs.sort((x, y) => y.release.localeCompare(x.release, 'ru', { numeric: true }))] as const);
  }, [list, query, systems]);
  useEffect(() => {
    if (focus) document.getElementById(`system-${focus}`)?.scrollIntoView({ block: 'start' });
  }, [focus]);
  const toggle = (code: string) => setClosed((s) => {
    const next = new Set(s);
    if (next.has(code)) next.delete(code); else next.add(code);
    return next;
  });
  return (
    <>
      <div className="mt-8 mb-4 flex flex-wrap items-center gap-3 px-1">
        <h2 className="font-medium">Сохранённые <span className="text-[13px] font-normal text-muted">{list.length}</span></h2>
        <label className="relative ml-auto w-full sm:w-72">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-muted" />
          <input className="field !min-h-10 !bg-card !py-2 !pl-10" type="search" placeholder="Релиз или система" aria-label="Поиск релиза"
            value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
      </div>
      {groups.length > 1 && (
        <nav aria-label="Системы" className="-mx-4 mb-6 flex gap-2 overflow-x-auto px-4 no-bar sm:mx-0 sm:flex-wrap sm:px-0">
          {groups.map(([code, rs]) => (
            <a key={code} href={href('/', { system: code })} onClick={(e) => { e.preventDefault(); set({ system: code }); document.getElementById(`system-${code}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }}
              className={cx('inline-flex min-h-9 shrink-0 items-center gap-2 rounded-[14px] px-3.5 text-sm font-medium', focus === code ? 'bg-accent text-ink' : 'bg-card text-tab hover:text-text')}>
              <span className="font-mono">{code}</span>
              {systems[code] && <span className={focus === code ? 'text-ink/70' : 'text-muted'}>{systems[code]}</span>}
              <span className={cx('text-[13px]', focus === code ? 'text-ink/70' : 'text-muted')}>{rs.length}</span>
            </a>
          ))}
        </nav>
      )}
      {groups.length ? (
        <div className="space-y-8">
          {groups.map(([code, rs]) => <SystemSection key={code} code={code} name={systems[code]} releases={rs} open={!closed.has(code)} onToggle={() => toggle(code)} />)}
        </div>
      ) : <Empty title="Не найдено" text="Измени запрос." />}
    </>
  );
}

export function HomeScreen() {
  const status = useStatus();
  const releases = useReleases();
  const s = status.data;
  const needsCookie = s?.mode === 'live' && !s.tracker.hasCookie;
  const canAutoAuth = Boolean(s?.auth.ready && s?.auth.auto);
  return (
    <>
      <PageHeader title="Релизы" sub={s?.mode === 'demo' ? 'Деморежим: вымышленные релизы нескольких систем' : s?.tracker.origin} />
      <div className="grid gap-3 xl:grid-cols-2">
        {s && needsCookie && <CookieCard status={s} />}
        {s && <LoadForm demoRelease={s.demoRelease} disabled={needsCookie && !canAutoAuth} jiraServers={s.jira.servers.filter((j) => !j.error).map((j) => j.name)} />}
      </div>
      <Loaded query={releases} heights={[180, 180]}>
        {(list) => list.length ? <Releases list={list} />
          : <div className="mt-8"><Empty title="Пока пусто" text="Открой релиз по ключу — его снимок сохранится здесь." /></div>}
      </Loaded>
    </>
  );
}
