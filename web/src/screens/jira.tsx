import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { ChevronDown, ExternalIcon, RefreshIcon, SearchIcon } from '../icons';
import { api, errorText, type JiraIssue, type JiraView, type StatusGroup, type Task } from '../lib/api';
import { useJiraSearch } from '../lib/queries';
import { href } from '../lib/router';
import { formatDate, formatWhen } from '../lib/tasks';
import { CopyCode, RichText } from '../parts';
import { Button, Chip, cx, Empty, Notice, StatusPill } from '../ui';

export const jiraGroup = (issue: JiraIssue): StatusGroup =>
  issue.statusCategory === 'new' ? 'todo' : issue.statusCategory === 'indeterminate' ? 'progress' : issue.statusCategory === 'done' ? 'done' : 'other';

/** Всё, что ищется в карточках Jira: ключ, название, описание, метки, компоненты, fix version, связи, комментарии. */
export function jiraSearchText(issues: (JiraIssue | undefined)[]) {
  return issues.filter((i): i is JiraIssue => !!i && !i.missing).map((i) => [
    i.key, i.summary, i.description, i.status, i.assignee, i.reporter, i.type,
    ...(i.labels ?? []), ...(i.components ?? []), ...(i.fixVersions ?? []),
    ...(i.links ?? []).flatMap((l) => [l.key, l.summary]), ...(i.comments ?? []).map((c) => c.body),
  ].join(' ')).join(' ');
}

/** Текст для поиска отдельно по каждому серверу Jira: {«Jira ИБ»: «…»}. */
export function jiraTextsByServer(issues: (JiraIssue | undefined)[]) {
  const out: Record<string, string> = {};
  for (const issue of issues) {
    if (!issue || issue.missing) continue;
    const server = issue.server ?? 'Jira';
    out[server] = `${out[server] ?? ''} ${jiraSearchText([issue])}`;
  }
  return out;
}

/** Обновление карточек Jira по снимку; ответ сразу кладём в кэш запроса. */
export function useRefreshJira(snapshotId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api.refreshJira(snapshotId),
    onSuccess: (data) => {
      client.setQueryData(['jira', snapshotId], data);
      void client.invalidateQueries({ queryKey: ['status'] });
    },
  });
}

const lastFetch = (view: JiraView) =>
  Object.values(view.issues).map((i) => i.fetchedAt ?? '').sort().at(-1) || view.release?.fetchedAt || '';

/** Полоса над списком и доской: сколько задач Jira подтянуто и кнопка обновления. */
export function JiraBar({ snapshotId, view }: { snapshotId: number; view: JiraView | undefined }) {
  const refresh = useRefreshJira(snapshotId);
  if (!view) return null;
  if (!view.enabled) {
    if (!view.keys.length) return null;
    return (
      <p className="mb-4 rounded-card bg-card px-4 py-3 text-sm text-muted">
        В задачах {view.keys.length} ссылок на Jira. <a className="text-accent" href={href('/settings')}>Как подключить Jira</a> — адреса и токены задаются в конфиге.
      </p>
    );
  }
  const loaded = view.keys.filter((k) => view.issues[k] && !view.issues[k].missing).length;
  const stamp = lastFetch(view);
  return (
    <div className="mb-4 rounded-card bg-card px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <span><span className="font-medium">Jira</span>{view.demo ? <span className="text-muted"> · демо</span>
          : view.servers.length > 1 && <span className="text-muted"> · серверов {view.servers.filter((s) => !s.error).length}</span>}</span>
        <span className="text-muted">связанных {loaded} из {view.keys.length}{view.release ? ` · по JQL ${view.release.keys.length}` : ''}</span>
        {stamp && <span className="text-muted">обновлено {formatWhen(stamp)}</span>}
        <Button kind="plain" className="!min-h-9 sm:ml-auto" onClick={() => refresh.mutate()} busy={refresh.isPending}><RefreshIcon /> Обновить из Jira</Button>
      </div>
      {refresh.isError && <div className="mt-2"><Notice>{errorText(refresh.error)}</Notice></div>}
      {!refresh.isError && view.errors.length > 0 && <div className="mt-2"><Notice>Не все серверы ответили. {view.errors.join(' · ')}</Notice></div>}
    </div>
  );
}

function Meta({ issue }: { issue: JiraIssue }) {
  const rows: [string, string][] = [
    ['Сервер', issue.server ?? ''], ['Тип', issue.type ?? ''], ['Исполнитель', issue.assignee ?? ''], ['Автор', issue.reporter ?? ''], ['Приоритет', issue.priority ?? ''],
    ['Fix version', issue.fixVersions?.join(', ') ?? ''], ['Компоненты', issue.components?.join(', ') ?? ''],
    ['Метки', issue.labels?.join(', ') ?? ''], ['Решение', issue.resolution ?? ''],
    ['Обновлена', issue.updated ? formatDate(issue.updated) : ''],
  ];
  return (
    <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-2">
      {rows.filter(([, v]) => v).map(([k, v]) => (
        <div key={k} className="flex gap-2"><dt className="w-24 shrink-0 text-muted">{k}</dt><dd className="min-w-0 break-words text-fill">{v}</dd></div>
      ))}
    </dl>
  );
}

/** Карточка задачи Jira в панели СберТрека: суть, статус, описание, связи, последние комментарии. */
export function JiraCard({ issue, known, onKey }: { issue: JiraIssue; known: Set<string>; onKey: (key: string) => void }) {
  const [full, setFull] = useState(false);
  const [comments, setComments] = useState(false);
  if (issue.missing) {
    return (
      <div className="rounded-2xl bg-card p-4 text-sm">
        <CopyCode value={issue.key} />
        <p className="mt-1 text-muted">Jira не вернула эту задачу: ключа нет или у токена нет доступа.</p>
      </div>
    );
  }
  const long = (issue.description ?? '').split('\n').length > 8 || (issue.description ?? '').length > 600;
  return (
    <article className="rounded-2xl bg-card p-4" aria-label={`Jira ${issue.key}`}>
      <div className="flex flex-wrap items-center gap-2">
        <CopyCode value={issue.key} className="!text-text" />
        <StatusPill group={jiraGroup(issue)} status={issue.status ?? ''} />
        <a href={issue.url} target="_blank" rel="noopener noreferrer" className="ml-auto inline-flex items-center gap-1.5 text-[13px] text-accent hover:underline">
          Открыть в Jira <ExternalIcon />
        </a>
      </div>
      <h4 className="mt-2 text-[16px] leading-snug font-semibold">{issue.summary || 'Без названия'}</h4>
      <div className="mt-3"><Meta issue={issue} /></div>
      {issue.description && (
        <div className="mt-3 border-t border-line pt-3">
          <div className={cx('relative', long && !full && 'max-h-52 overflow-hidden')}>
            <RichText text={issue.description} known={known} onKey={onKey} className="font-read text-[15px] leading-[1.7] text-text" />
            {long && !full && <div className="pointer-events-none absolute inset-x-0 bottom-0 h-14 bg-gradient-to-t from-card" aria-hidden="true" />}
          </div>
          {long && <button type="button" className="mt-1 text-[13px] text-accent" onClick={() => setFull(!full)}>{full ? 'Свернуть' : 'Показать полностью'}</button>}
        </div>
      )}
      {!!issue.links?.length && (
        <div className="mt-3 border-t border-line pt-3">
          <h5 className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">Связи</h5>
          <ul className="space-y-1 text-[13px]">
            {issue.links.map((l, i) => (
              <li key={`${l.key}-${i}`} className="flex flex-wrap items-center gap-x-2">
                <span className="text-muted">{l.label}</span><CopyCode value={l.key} className="!px-1 !py-0" />
                <span className="min-w-0 truncate text-fill">{l.summary}</span>{l.status && <span className="text-muted">· {l.status}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!!issue.comments?.length && (
        <div className="mt-3 border-t border-line pt-3">
          <button type="button" onClick={() => setComments(!comments)} aria-expanded={comments} className="flex items-center gap-1.5 text-[13px] font-medium text-fill hover:text-text">
            Комментарии · {issue.commentCount ?? issue.comments.length}
            <ChevronDown className={cx('transition-transform', !comments && '-rotate-90')} />
          </button>
          {comments && (
            <ul className="mt-2 space-y-2">
              {(issue.commentCount ?? 0) > issue.comments.length && <li className="text-xs text-muted">Показаны последние {issue.comments.length}.</li>}
              {issue.comments.map((c, i) => (
                <li key={i} className="rounded-xl bg-bg/60 px-3 py-2 text-[13px]">
                  <p className="text-xs text-muted">{c.author || 'Без автора'}{c.created ? ` · ${formatDate(c.created)}` : ''}</p>
                  <RichText text={c.body} known={known} onKey={onKey} className="mt-1 text-fill" />
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </article>
  );
}

/** Раздел «Jira» в панели задачи: по ключам из атрибута br_jira. */
export function JiraSection({ task, view, snapshotId, known, onKey }: {
  task: Task; view: JiraView | undefined; snapshotId: number; known: Set<string>; onKey: (key: string) => void;
}) {
  const refresh = useRefreshJira(snapshotId);
  if (!task.jiraKeys.length) return null;
  const pending = task.jiraKeys.filter((k) => !view?.issues[k]);
  return (
    <section className="mt-5" aria-label="Jira">
      <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold tracking-wide text-muted uppercase">
        Jira <span className="font-normal normal-case">· {task.jiraKeys.length}</span>
      </h3>
      <div className="space-y-2">
        {task.jiraKeys.filter((k) => view?.issues[k]).map((k) => <JiraCard key={k} issue={view!.issues[k]!} known={known} onKey={onKey} />)}
        {pending.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 rounded-2xl bg-card p-4 text-sm">
            {pending.map((k) => <CopyCode key={k} value={k} />)}
            {view?.enabled
              ? <Button kind="ghost" className="!min-h-8 !px-2.5 !text-[13px] sm:ml-auto" onClick={() => refresh.mutate()} busy={refresh.isPending}>Загрузить из Jira</Button>
              : <a className="text-[13px] text-accent sm:ml-auto" href={href('/settings')}>Как подключить Jira</a>}
            {refresh.isError && <div className="w-full"><Notice>{errorText(refresh.error)}</Notice></div>}
          </div>
        )}
      </div>
    </section>
  );
}

type Show = 'all' | 'only' | 'missing';

/** Сверка релиза с Jira: что связано, что есть только в Jira, на что Jira не ответила. */
export function JiraReleaseView({ tasks, view, snapshotId, onOpen }: { tasks: Task[]; view: JiraView | undefined; snapshotId: number; onOpen: (t: Task) => void }) {
  const [show, setShow] = useState<Show>('all');
  const [query, setQuery] = useState('');
  if (!view) return null;
  if (!view.enabled) {
    return <Empty title="Jira не подключена" text="Адреса и токены Jira задаются в конфиге — в настройках есть шаблон."><a className="text-accent" href={href('/settings')}>В настройки</a></Empty>;
  }
  const byJira = new Map<string, Task[]>();
  tasks.forEach((t) => t.jiraKeys.forEach((k) => byJira.set(k, [...(byJira.get(k) ?? []), t])));
  const keys = [...view.keys, ...(view.release?.keys ?? []).filter((k) => !byJira.has(k))];
  const loaded = keys.filter((k) => view.issues[k]);
  const only = loaded.filter((k) => !byJira.has(k));
  const missing = view.keys.filter((k) => view.issues[k]?.missing);
  const q = query.trim().toLocaleLowerCase('ru');
  const shown = (show === 'only' ? only : show === 'missing' ? missing : loaded).map((k) => view.issues[k]!)
    .filter((i) => !q || `${jiraSearchText([i])} ${i.key} ${(byJira.get(i.key) ?? []).map((t) => `${t.key} ${t.title}`).join(' ')}`.toLocaleLowerCase('ru').includes(q));

  return (
    <>
      <JiraBar snapshotId={snapshotId} view={view} />
      {!loaded.length ? (
        <Empty title="Данных из Jira ещё нет" text="Нажми «Обновить из Jira» — подтянутся задачи по ключам из СберТрека и, если задан JQL релиза, все задачи Jira по релизу." />
      ) : (
        <>
          {!view.release && <p className="mb-3 text-sm text-muted">Чтобы найти задачи Jira, которых нет в СберТреке, задай JQL релиза в <a className="text-accent" href={href('/settings')}>настройках</a>.</p>}
          <label className="relative mb-3 block max-w-md">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-muted" />
            <input className="field !bg-card !pl-10" type="search" placeholder="Ключ, название, описание, метки, комментарии" aria-label="Поиск по Jira"
              value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
          <div className="-mx-4 mb-4 flex gap-2 overflow-x-auto px-4 no-bar sm:mx-0 sm:flex-wrap sm:px-0">
            <Chip on={show === 'all'} onClick={() => setShow('all')} count={loaded.length}>Все</Chip>
            {view.release && <Chip on={show === 'only'} onClick={() => setShow('only')} count={only.length} dot="var(--color-s-review)">Только в Jira</Chip>}
            {missing.length > 0 && <Chip on={show === 'missing'} onClick={() => setShow('missing')} count={missing.length} dot="var(--color-late)">Не найдены в Jira</Chip>}
          </div>
          {view.release && <p className="mb-3 font-mono text-xs text-muted">JQL: {view.release.jql}</p>}
          {shown.length ? (
            <ul className="max-w-5xl space-y-2">
              {shown.map((issue) => {
                const linked = byJira.get(issue.key) ?? [];
                return (
                  <li key={issue.key} className="rounded-card bg-card px-4 py-3">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <CopyCode value={issue.key} className="!text-text" />
                      {!issue.missing && <StatusPill group={jiraGroup(issue)} status={issue.status ?? ''} />}
                      {issue.type && <span className="text-xs text-muted">{issue.type}</span>}
                      {view.servers.length > 1 && issue.server && <span className="rounded-md bg-line px-1.5 text-xs text-fill">{issue.server}</span>}
                      <a href={issue.url} target="_blank" rel="noopener noreferrer" aria-label={`Открыть ${issue.key} в Jira`} className="ml-auto text-muted hover:text-accent"><ExternalIcon /></a>
                    </div>
                    <p className={cx('mt-1 font-medium', issue.missing && 'text-muted italic')}>{issue.missing ? 'Jira не вернула задачу: ключа нет или нет доступа' : issue.summary}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-[13px]">
                      {linked.length
                        ? <>
                            <span className="text-muted">В СберТреке:</span>
                            {linked.map((t) => (
                              <button key={t.key} type="button" onClick={() => onOpen(t)} className="rounded-lg bg-accent/10 px-2 py-0.5 font-mono text-accent hover:bg-accent/20">{t.key}</button>
                            ))}
                          </>
                        : <span className="font-medium text-s-review">Нет связанной задачи в СберТреке</span>}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : <Empty title="Таких задач нет" />}
        </>
      )}
    </>
  );
}

/** Живой поиск в Jira под строкой поиска релиза: всё, что Jira нашла по запросу, и где это есть в СберТреке. */
export function JiraSearchResults({ query, where, servers, tasks, release, onOpen }: {
  query: string; where: string; servers: string[]; tasks: Task[]; release: string; onOpen: (t: Task) => void;
}) {
  const q = query.trim();
  const server = where.startsWith('jira:') ? where.slice(5) : '';
  const active = q.length >= 2 && (where === '' || where.startsWith('jira')) && servers.length > 0;
  const search = useJiraSearch(q, server, active);
  const [open, setOpen] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  if (!active) return null;
  const data = search.data;
  const issues = data?.results.flatMap((r) => r.issues) ?? [];
  const errors = data?.results.filter((r) => r.error).map((r) => r.error!) ?? [];
  const byKey = new Map(tasks.map((t) => [t.key, t]));
  const known = new Set(tasks.map((t) => t.key));
  const shown = all ? issues : issues.slice(0, 5);
  return (
    <section className="mb-4 rounded-card bg-card px-4 py-3" aria-label="Найдено в Jira">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="font-medium">Найдено в Jira</span>
        {search.isFetching ? <span className="text-muted" role="status">ищу{server ? ` в «${server}»` : servers.length > 1 ? ' на всех серверах' : ''}…</span>
          : data && <span className="text-muted">{issues.length}{issues.length >= 30 ? '+' : ''} · {server || (servers.length > 1 ? 'все серверы' : servers[0])}</span>}
        {data?.query && <code className="ml-auto hidden truncate font-mono text-xs text-muted sm:block">{data.query}</code>}
      </div>
      {search.isError && <div className="mt-2"><Notice>{errorText(search.error)}</Notice></div>}
      {errors.length > 0 && <div className="mt-2"><Notice>{errors.join(' · ')}</Notice></div>}
      {data && !issues.length && !search.isFetching && !errors.length && <p className="mt-1 text-sm text-muted">Jira ничего не нашла.</p>}
      {shown.length > 0 && (
        <ul className="mt-2 divide-y divide-line">
          {shown.map((issue) => {
            const id = `${issue.server}|${issue.key}`;
            const links = data!.links[issue.key] ?? [];
            const here = links.filter((l) => l.release === release);
            const elsewhere = links.filter((l) => l.release !== release);
            return (
              <li key={id} className="py-2.5">
                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                  <CopyCode value={issue.key} className="!text-text" />
                  <StatusPill group={jiraGroup(issue)} status={issue.status ?? ''} />
                  {servers.length > 1 && <span className="rounded-md bg-line px-1.5 text-xs text-fill">{issue.server}</span>}
                  <a href={issue.url} target="_blank" rel="noopener noreferrer" aria-label={`Открыть ${issue.key} в Jira`} className="ml-auto text-muted hover:text-accent"><ExternalIcon /></a>
                </div>
                <button type="button" onClick={() => setOpen(open === id ? null : id)} aria-expanded={open === id}
                  className="mt-1 flex w-full items-start gap-1.5 text-left font-medium hover:text-accent">
                  <span className="min-w-0 flex-1">{issue.summary || 'Без названия'}</span>
                  <ChevronDown className={cx('mt-0.5 shrink-0 text-muted transition-transform', open !== id && '-rotate-90')} />
                </button>
                <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[13px]">
                  {here.map((l) => byKey.get(l.key) && (
                    <button key={l.key} type="button" onClick={() => onOpen(byKey.get(l.key)!)} className="rounded-lg bg-accent/10 px-2 py-0.5 font-mono text-accent hover:bg-accent/20">{l.key}</button>
                  ))}
                  {elsewhere.map((l) => (
                    <a key={`${l.release}-${l.key}`} href={href(`/r/${encodeURIComponent(l.release)}`, { task: l.key })} title={l.title}
                      className="rounded-lg bg-line px-2 py-0.5 font-mono text-fill hover:text-text">{l.release} · {l.key}</a>
                  ))}
                  {!links.length && <span className="text-s-review">Не связана с задачами СберТрека</span>}
                </div>
                {open === id && <div className="mt-2"><JiraCard issue={issue} known={known} onKey={(k) => byKey.get(k) && onOpen(byKey.get(k)!)} /></div>}
              </li>
            );
          })}
        </ul>
      )}
      {issues.length > 5 && (
        <button type="button" className="mt-1 text-[13px] text-accent" onClick={() => setAll(!all)}>{all ? 'Свернуть' : `Показать все ${issues.length}`}</button>
      )}
    </section>
  );
}
