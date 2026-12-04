import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo } from 'react';
import { BoardIcon, ChartIcon, DiffIcon, ListIcon, RefreshIcon, SparkIcon } from '../icons';
import { api, errorText, type Snapshot, type Task } from '../lib/api';
import { useReleases, useSnapshot } from '../lib/queries';
import { useParams } from '../lib/router';
import { applyFilters, formatWhen, readFilters, sortByGroup, tasksWord } from '../lib/tasks';
import { Button, Empty, ErrorCard, Notice, PageHeader, Segmented, Skeleton } from '../ui';
import { AnalysisView } from './analysis';
import { BoardView } from './board';
import { CompareView } from './compare';
import { Dashboard } from './dashboard';
import { FilterBar } from './filters';
import { ListView } from './list';
import { TaskPanel } from './task-panel';

export type View = 'overview' | 'list' | 'board' | 'compare' | 'analysis';
const VIEWS: { id: View; label: string; icon: typeof ChartIcon }[] = [
  { id: 'overview', label: 'Обзор', icon: ChartIcon },
  { id: 'list', label: 'Список', icon: ListIcon },
  { id: 'board', label: 'Доска', icon: BoardIcon },
  { id: 'compare', label: 'Изменения', icon: DiffIcon },
  { id: 'analysis', label: 'Анализ', icon: SparkIcon },
];

export function ReleaseScreen({ release }: { release: string }) {
  const { params, set } = useParams();
  const releases = useReleases();
  const entry = releases.data?.find((r) => r.release === release);
  const requested = Number(params.get('s')) || null;
  const snapshotId = requested ?? entry?.snapshots[0]?.id ?? null;
  const snapshot = useSnapshot(snapshotId);
  const view = (VIEWS.some((v) => v.id === params.get('view')) ? params.get('view') : 'overview') as View;
  const client = useQueryClient();
  const refresh = useMutation({
    mutationFn: () => api.load(release, true),
    onSuccess: async ({ snapshotId: id }) => {
      await client.invalidateQueries({ queryKey: ['releases'] });
      set({ s: id });
    },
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
        title={<span className="font-mono">{release}</span>}
        sub={snapshot.data ? `${tasksWord(snapshot.data.tasks.length)} · снимок ${formatWhen(snapshot.data.fetchedAt)}${isLatest ? '' : ' (не последний)'}` : ' '}>
        {snapshots.length > 1 && (
          <select className="field !min-h-11 !w-auto !bg-card" aria-label="Снимок" value={snapshotId ?? ''}
            onChange={(e) => set({ s: e.target.value, task: null })}>
            {snapshots.map((s, i) => <option key={s.id} value={s.id}>{i === 0 ? 'Последний · ' : ''}{formatWhen(s.fetchedAt)}</option>)}
          </select>
        )}
        <Button kind="plain" onClick={() => refresh.mutate()} busy={refresh.isPending}><RefreshIcon /> Обновить из СберТрека</Button>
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

function ReleaseBody({ view, snapshot, snapshots }: { view: View; snapshot: Snapshot; snapshots: number[] }) {
  const { params, set } = useParams();
  const filters = readFilters(params);
  const visible = useMemo(() => applyFilters(snapshot.tasks, filters).sort(sortByGroup),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [snapshot, params.toString()]);
  const selectedKey = params.get('task');
  const selected = selectedKey ? snapshot.tasks.find((t) => t.key === selectedKey) ?? null : null;
  const open = (task: Task) => set({ task: task.key });

  useEffect(() => { if (selectedKey && !selected) set({ task: null }); }, [selectedKey, selected, set]);

  return (
    <>
      {snapshot.stats.missing > 0 && (
        <div className="mb-4"><Notice tone="info">Карточки получены не для всех задач: без карточки {snapshot.stats.missing}. Это видно в журнале запросов.</Notice></div>
      )}
      {view === 'overview' && <Dashboard snapshot={snapshot} previous={snapshots[snapshots.indexOf(snapshot.id) + 1] ?? null} />}
      {(view === 'list' || view === 'board') && (
        <>
          <FilterBar tasks={snapshot.tasks} filters={filters} shown={visible.length} />
          {view === 'list' ? <ListView tasks={visible} onOpen={open} selected={selectedKey} /> : <BoardView tasks={visible} onOpen={open} selected={selectedKey} />}
        </>
      )}
      {view === 'compare' && <CompareView snapshot={snapshot} snapshots={snapshots} onOpen={open} />}
      {view === 'analysis' && <AnalysisView snapshot={snapshot} visible={visible} filtered={Object.values(filters).some(Boolean)} />}
      {selected && <TaskPanel task={selected} list={view === 'list' || view === 'board' ? visible : snapshot.tasks} onClose={() => set({ task: null })} onOpen={open} />}
    </>
  );
}
