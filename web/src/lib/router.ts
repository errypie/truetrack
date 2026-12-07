import { useCallback, useSyncExternalStore } from 'react';

/** Маршрут в hash: #/path?query. Серверу нужен только index.html. */
export interface Route { path: string[]; params: URLSearchParams }

function parse(hash: string): Route {
  const raw = hash.replace(/^#/, '') || '/';
  const [pathname = '/', query = ''] = raw.split('?');
  return { path: pathname.split('/').filter(Boolean).map(decodeURIComponent), params: new URLSearchParams(query) };
}

const subscribe = (cb: () => void) => {
  window.addEventListener('hashchange', cb);
  return () => window.removeEventListener('hashchange', cb);
};

/** Адрес релиза: релизы из Jira живут отдельно от одноимённых релизов СберТрека. */
export const releaseHref = (r: { release: string; source?: string }, params?: Record<string, string | number | null | undefined>) =>
  href(`/r/${encodeURIComponent(r.release)}`, { ...(r.source === 'jira' ? { src: 'jira' } : {}), ...params });

export function href(path: string, params?: Record<string, string | number | null | undefined>) {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(params ?? {})) if (v !== null && v !== undefined && v !== '') query.set(k, String(v));
  const q = query.toString();
  return `#${path}${q ? `?${q}` : ''}`;
}

export function navigate(path: string, params?: Record<string, string | number | null | undefined>, replace = false) {
  const target = href(path, params);
  if (replace) {
    history.replaceState(null, '', target);
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  } else {
    window.location.hash = target;
  }
}

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash, () => '');
  return parse(hash);
}

/** Параметры текущего маршрута с обновлением по одному ключу. */
export function useParams() {
  const route = useRoute();
  const set = useCallback((patch: Record<string, string | number | null | undefined>, replace = true) => {
    const current = parse(window.location.hash);
    const next: Record<string, string | null> = Object.fromEntries(current.params.entries());
    for (const [k, v] of Object.entries(patch)) next[k] = v === undefined || v === null || v === '' ? null : String(v);
    navigate('/' + current.path.map(encodeURIComponent).join('/'), next, replace);
  }, []);
  return { params: route.params, set, path: route.path };
}
