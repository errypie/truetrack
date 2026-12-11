import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo } from 'react';
import { BoardIcon, ChartIcon, DiffIcon, LayersIcon, ListIcon, RefreshIcon, SparkIcon } from '../icons';
import { api, errorText, type Insights, type Snapshot, type Task } from '../lib/api';
import { useFavorites, useInsights, useJira, useReleases, useSnapshot, useSystems } from '../lib/queries';
import { href, useParams } from '../lib/router';
import { applyFilters, formatWhen, hasFilters, readFilters, sortByGroup, tasksWord } from '../lib/tasks';
import { systemOf } from '../lib/text';
import { CopyCode } from '../parts';
import { Button, Empty, ErrorCard, Notice, PageHeader, Progress, Segmented, Skeleton } from '../ui';
import { AnalysisView } from './analysis';
import { BoardView } from './board';
import { CompareView } from './compare';
import { Dashboard } from './dashboard';
import { FilterBar } from './filters';
import { JiraBar, JiraReleaseView, JiraSearchResults, jiraTextsByServer } from './jira';
import { ListView } from './list';
import { TaskPanel } from './task-panel';

export type View = 'overview' | 'list' | 'board' | 'compare' | 'jira' | 'analysis';
const VIEWS: { id: View; label: string; icon: typeof ChartIcon }[] = [
  { id: 'overview', label: 'Обзор', icon: ChartIcon },
  { id: 'list', label: 'Список', icon: ListIcon },
  { id: 'board', label: 'Доска', icon: BoardIcon },
  { id: 'compare', label: 'Изменения', icon: DiffIcon },
  { id: 'jira', label: 'Jira', icon: LayersIcon },
  { id: 'analysis', label: 'Анализ', icon: SparkIcon },
];

export function ReleaseScreen({ release }: { release: string }) {
  const { params, set } = useParams();
  const releases = useReleases();
  const requested = Number(params.get('s')) || null;
  // Одноимённые релизы из СберТрека и из Jira хранятся отдельно: по номеру снимка или по ?src=jira.
  const same = releases.data?.filter((r) => r.release === release) ?? [];
  const entry = same.find((r) => requested !== null && r.snapshots.some((s) => s.id === requested))
    ?? same.find((r) => r.source === (params.get('src') === 'jira' ? 'jira' : 'sbertrack')) ?? same[0];
  const fromJira = entry?.source === 'jira';
  const source = fromJira ? (entry.jiraServer ? `jira:${entry.jiraServer}` : 'jira') : 'sbertrack';
  const snapshotId = requested ?? entry?.snapshots[0]?.id ?? null;
  const snapshot = useSnapshot(snapshotId);
  const view = (VIEWS.some((v) => v.id === params.get('view')) ? params.get('view') : 'overview') as View;
  const system = systemOf(release);
  const systemName = useSystems().data?.[system];
  const client = useQueryClient();
  const refresh = useMutation({
    mutationFn: () => api.load(release, true, source),
    onSuccess: async ({ snapshotId: id }) => {
      await client.invalidateQueries({ queryKey: ['releases'] });
      set({ s: id });
    },
    onSettled: () => { void client.invalidateQueries({ queryKey: ['status'] }); },
  });

  if (releases.isError) return <ErrorCard error={releases.error} retry={() => void releases.refetch()} />;
  if (releases.data && !entry) {
    return <Empty title={`Релиз ${release} не загружен`} text="Открой его со страницы релизов."><a className="text-accent" href="#/">К релизам</a></Empty>;
  }
  const snapshots = entry?.snapshots ?? [];
  const isLatest = snapshots[0]?.id === snapshotId;

  return (
    <>
      <PageHeader
        title={<CopyCode value={release} big className="text-[28px] font-semibold tracking-tight" />}
        sub={<>
          {fromJira && <span className="mr-2 rounded-md bg-line px-1.5 py-0.5 text-xs font-semibold text-fill">Jira{entry.jiraServer ? ` · ${entry.jiraServer}` : ''}</span>}
          <a href={href('/', { system })} className="text-fill hover:text-text">{systemName ? `${systemName} · ${system}` : system}</a>
          {snapshot.data && ` · ${tasksWord(snapshot.data.tasks.length)} · снимок ${formatWhen(snapshot.data.fetchedAt)}${isLatest ? '' : ' (не последний)'}`}
        </>}>
        {snapshots.length > 1 && (
          <select className="field !min-h-11 !w-auto !bg-card" aria-label="Снимок" value={snapshotId ?? ''}
            onChange={(e) => set({ s: e.target.value, task: null })}>
            {snapshots.map((s, i) => <option key={s.id} value={s.id}>{i === 0 ? 'Последний · ' : ''}{formatWhen(s.fetchedAt)}</option>)}
          </select>
        )}
        <Button kind="plain" onClick={() => refresh.mutate()} busy={refresh.isPending}><RefreshIcon /> Обновить из {fromJira ? (entry.jiraServer || 'Jira') : 'СберТрека'}</Button>
      </PageHeader>
      {refresh.isError && <div className="mb-4"><Notice>{errorText(refresh.error)}</Notice></div>}
      <div className="mb-5 overflow-x-auto no-bar">
        <Segmented label="Представление" value={view} onChange={(v) => { set({ view: v === 'overview' ? null : v, task: null }); window.scrollTo(0, 0); }}
          options={VIEWS.map((v) => ({ id: v.id, label: <><v.icon className="hidden sm:block" />{v.label}</> }))} />
      </div>
      {snapshot.isError ? <ErrorCard error={snapshot.error} retry={() => void snapshot.refetch()} />
        : !snapshot.data ? <Skeleton heights={[160, 240, 240]} />
        : <ReleaseBody view={view} snapshot={snapshot.data} snapshots={snapshots.map((s) => s.id)} />}
    </>
  );
}

/** Задачи снимка с избранным, последней оценкой анализа и саммари историй. */
function useRichTasks(snapshot: Snapshot): [Task[], Insights | undefined] {
  const favorites = useFavorites().data;
  const insights = useInsights(snapshot.id).data;
  const jira = useJira(snapshot.id).data;
  const tasks = useMemo(() => {
    const fav = new Set(favorites);
    return snapshot.tasks.map((t) => ({
      ...t, favorite: fav.has(t.key), analysis: insights?.analysis[t.key], summary: insights?.summaries[t.key],
      jiraTexts: jira ? jiraTextsByServer(t.jiraKeys.map((k) => jira.issues[k])) : undefined,
    }));
  }, [snapshot, favorites, insights, jira]);
  return [tasks, insights];
}

function SummaryBar({ snapshot, insights }: { snapshot: Snapshot; insights: Insights | undefined }) {
  const client = useQueryClient();
  const refresh = () => { void client.invalidateQueries({ queryKey: ['insights', snapshot.id] }); };
  const start = useMutation({ mutationFn: () => api.startSummaries(snapshot.id), onSuccess: refresh });
  const stop = useMutation({ mutationFn: api.stopSummaries, onSuccess: refresh });
  if (!insights || !insights.stories) return null;
  const ready = Object.values(insights.summaries).filter((s) => s.current).length;
  const job = insights.job;
  const left = insights.stories - ready;
  return (
    <div className="mb-4 rounded-card bg-card px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="text-sm"><span className="font-medium">Саммари историй</span> <span className="text-muted">{ready} из {insights.stories}</span></span>
        <span className="min-w-24 flex-1"><Progress part={ready} whole={insights.stories} /></span>
        {job.active
          ? <>
              <span className="text-sm text-muted" role="status">GigaCode: {job.current ?? '…'} · {job.done} из {job.total}</span>
              <Button kind="danger" className="!min-h-9" onClick={() => stop.mutate()} busy={stop.isPending}>Остановить</Button>
            </>
          : left > 0 && <Button kind="plain" className="!min-h-9" onClick={() => start.mutate()} busy={start.isPending}>Собрать · {left}</Button>}
      </div>
      {!job.active && job.error && <p className="mt-2 text-sm text-s-review">{job.error}</p>}
      {(start.error ?? stop.error) && <div className="mt-2"><Notice>{errorText(start.error ?? stop.error)}</Notice></div>}
    </div>
  );
}

function ReleaseBody({ view, snapshot, snapshots }: { view: View; snapshot: Snapshot; snapshots: number[] }) {
  const { params, set } = useParams();
  const filters = readFilters(params);
  const [tasks, insights] = useRichTasks(snapshot);
  const jira = useJira(snapshot.id).data;
  const visible = useMemo(() => applyFilters(tasks, filters).sort(sortByGroup),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [tasks, params.toString()]);
  const jiraServers = jira?.enabled ? jira.servers.filter((s) => !s.error).map((s) => s.name) : null;
  const selectedKey = params.get('task');
  const selected = selectedKey ? tasks.find((t) => t.key === selectedKey) ?? null : null;
  const open = (task: Task) => set({ task: task.key });

  useEffect(() => { if (selectedKey && !selected) set({ task: null }); }, [selectedKey, selected, set]);

  return (
    <>
      {snapshot.stats.missing > 0 && (
        <div className="mb-4"><Notice tone="info">{snapshot.source === 'jira' ? 'Jira вернула не все связанные задачи' : 'Карточки получены не для всех задач'}: без карточки {snapshot.stats.missing}. Это видно в журнале запросов.</Notice></div>
      )}
      {view === 'overview' && <Dashboard snapshot={snapshot} previous={snapshots[snapshots.indexOf(snapshot.id) + 1] ?? null} />}
      {(view === 'list' || view === 'board') && (
        <>
          <SummaryBar snapshot={snapshot} insights={insights} />
          <JiraBar snapshotId={snapshot.id} view={jira} />
          <FilterBar tasks={tasks} filters={filters} shown={visible.length} jiraServers={jiraServers} />
          {jiraServers && <JiraSearchResults query={filters.q} where={filters.where} servers={jiraServers} tasks={tasks} release={snapshot.release} onOpen={open} />}
          {view === 'list' ? <ListView tasks={visible} onOpen={open} selected={selectedKey} /> : <BoardView tasks={visible} onOpen={open} selected={selectedKey} />}
        </>
      )}
      {view === 'compare' && <CompareView snapshot={snapshot} snapshots={snapshots} onOpen={open} />}
      {view === 'jira' && <JiraReleaseView tasks={tasks} view={jira} snapshotId={snapshot.id} onOpen={open} />}
      {view === 'analysis' && <AnalysisView snapshot={snapshot} visible={visible} filtered={hasFilters(filters)} />}
      {selected && <TaskPanel task={selected} list={view === 'list' || view === 'board' ? visible : tasks} all={tasks} snapshotId={snapshot.id} jira={jira}
        summarizing={insights?.job.active ? insights.job.current : null} onClose={() => set({ task: null })} onOpen={open} />}
    </>
  );
}
