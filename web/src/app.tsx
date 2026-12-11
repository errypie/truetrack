import { useEffect, type ReactNode } from 'react';
import { ErrorBoundary } from './error-boundary';
import { GearIcon, LayersIcon, PulseIcon, SparkIcon } from './icons';
import { useReleases, useStatus, useSystems } from './lib/queries';
import { systemOf } from './lib/text';
import { href, releaseHref, useParams, useRoute } from './lib/router';
import { HomeScreen } from './screens/home';
import { JournalScreen } from './screens/journal';
import { ReleaseScreen } from './screens/release';
import { RunScreen, RunsScreen } from './screens/runs';
import { SettingsScreen } from './screens/settings';
import { cx, Empty } from './ui';

const NAV = [
  { id: 'home', path: '/', label: 'Релизы', icon: LayersIcon },
  { id: 'runs', path: '/runs', label: 'Анализ', icon: SparkIcon },
  { id: 'journal', path: '/journal', label: 'Журнал', icon: PulseIcon },
  { id: 'settings', path: '/settings', label: 'Настройки', icon: GearIcon },
] as const;

function Screen() {
  const { path } = useRoute();
  const [section, id] = path;
  if (!section) return <HomeScreen />;
  if (section === 'r' && id) return <ReleaseScreen key={id} release={id} />;
  if (section === 'runs') return id && /^\d+$/.test(id) ? <RunScreen id={Number(id)} /> : <RunsScreen />;
  if (section === 'journal') return <JournalScreen />;
  if (section === 'settings') return <SettingsScreen />;
  return <Empty title="Страница не найдена"><a className="text-accent" href="#/">К релизам</a></Empty>;
}

function activeSection(path: string[]) {
  if (!path[0] || path[0] === 'r') return 'home';
  return path[0];
}

function Logo() {
  return (
    <a href="#/" className="flex items-center gap-2.5 text-lg font-bold tracking-tight">
      <span className="grid size-8 place-items-center rounded-[10px] bg-accent text-ink" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="m5 12 4 4 10-10" /></svg>
      </span>
      TrueTrack
    </a>
  );
}

function Connection() {
  const status = useStatus().data;
  if (!status) return null;
  const live = status.mode === 'live';
  const autoReady = live && !status.tracker.hasCookie && status.auth.ready && status.auth.auto;
  const ok = !live || status.tracker.hasCookie || autoReady;
  const label = !live
    ? 'Деморежим'
    : status.tracker.hasCookie
      ? 'СберТрек подключён'
      : autoReady
        ? 'Автологин TPM'
        : 'Нужен Cookie';
  return (
    <a href="#/settings" className="block rounded-[14px] bg-card px-3.5 py-3 text-sm hover:bg-raised">
      <span className="flex items-center gap-2 font-medium">
        <span className={cx('size-2 rounded-full', ok ? 'bg-accent' : 'bg-late')} aria-hidden="true" />
        {label}
      </span>
      <span className="mt-0.5 block truncate text-xs text-muted">{live ? status.tracker.origin.replace('https://', '') : 'Вымышленные данные'}</span>
    </a>
  );
}

function Sidebar({ active }: { active: string }) {
  const releases = useReleases().data ?? [];
  const systems = useSystems().data ?? {};
  const { path } = useRoute();
  const { params } = useParams();
  const grouped = [...releases.reduce((map, r) => map.set(systemOf(r.release), [...(map.get(systemOf(r.release)) ?? []), r]), new Map<string, typeof releases>())]
    .sort((a, b) => a[0].localeCompare(b[0], 'ru'));
  return (
    <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 flex-col gap-6 border-r border-line px-4 py-6 lg:flex">
      <div className="px-2"><Logo /></div>
      <nav aria-label="Разделы" className="space-y-1">
        {NAV.map((n) => (
          <a key={n.id} href={`#${n.path}`} aria-current={active === n.id ? 'page' : undefined}
            className={cx('flex min-h-11 items-center gap-3 rounded-[14px] px-3 font-medium transition-colors',
              active === n.id ? 'bg-card text-accent' : 'text-tab hover:bg-card hover:text-text')}>
            <n.icon />{n.label}
          </a>
        ))}
      </nav>
      {releases.length > 0 && (
        <div className="min-h-0 flex-1 overflow-y-auto thin-bar">
          <p className="mb-2 px-3 text-xs font-semibold tracking-wide text-muted uppercase">Релизы по системам</p>
          {grouped.map(([code, list]) => (
            <div key={code} className="mb-3">
              <a href={href('/', { system: code })} className="flex items-baseline gap-2 px-3 py-1 text-xs text-muted hover:text-text">
                <span className="font-mono font-semibold text-fill">{code}</span>
                {systems[code] && <span className="truncate">{systems[code]}</span>}
              </a>
              <ul className="space-y-0.5">
                {list.slice(0, 6).map((r) => {
                  const current = path[0] === 'r' && path[1] === r.release && (params.get('src') === 'jira') === (r.source === 'jira');
                  return (
                    <li key={`${r.source}-${r.release}`}>
                      <a href={releaseHref(r)} aria-current={current ? 'page' : undefined}
                        className={cx('flex items-center justify-between gap-2 rounded-xl px-3 py-1.5 text-sm', current ? 'bg-card text-text' : 'text-fill hover:bg-card')}>
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate font-mono text-[13px]">{r.release}</span>
                          {r.source === 'jira' && <span className="shrink-0 rounded bg-line px-1 text-[10px] font-semibold text-fill">JIRA</span>}
                        </span>
                        <span className="text-xs text-muted">{r.snapshots[0]!.total}</span>
                      </a>
                    </li>
                  );
                })}
                {list.length > 6 && <li><a href={href('/', { system: code })} className="block px-3 py-1 text-xs text-muted hover:text-text">ещё {list.length - 6}</a></li>}
              </ul>
            </div>
          ))}
        </div>
      )}
      <div className="mt-auto"><Connection /></div>
    </aside>
  );
}

function TabBar({ active }: { active: string }) {
  return (
    <nav aria-label="Разделы" className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-4 border-t border-line bg-bg/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden">
      {NAV.map((n) => (
        <a key={n.id} href={`#${n.path}`} aria-current={active === n.id ? 'page' : undefined}
          className={cx('flex h-16 flex-col items-center justify-center gap-1 text-xs font-medium', active === n.id ? 'text-accent' : 'text-tab')}>
          <n.icon />{n.label}
        </a>
      ))}
    </nav>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const { path } = useRoute();
  const active = activeSection(path);
  const screen = path.join('/');
  useEffect(() => { window.scrollTo(0, 0); }, [screen]);
  return (
    <div className="flex min-h-dvh">
      <Sidebar active={active} />
      <div className="min-w-0 flex-1">
        <header className="flex items-center justify-between px-4 pt-4 lg:hidden"><Logo /></header>
        <main className="mx-auto w-full max-w-[1440px] px-4 pt-5 pb-28 sm:px-6 lg:px-10 lg:pt-8 lg:pb-12"><ErrorBoundary key={screen}>{children}</ErrorBoundary></main>
      </div>
      <TabBar active={active} />
    </div>
  );
}

export function App() {
  return <Shell><Screen /></Shell>;
}
