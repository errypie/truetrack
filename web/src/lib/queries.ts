import { QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from './api';

export const createClient = () => new QueryClient({
  defaultOptions: {
    queries: { retry: (n, e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500) && n < 1, refetchOnWindowFocus: false, staleTime: 30_000 },
  },
});

export const useStatus = () => useQuery({ queryKey: ['status'], queryFn: api.status });
export const useReleases = () => useQuery({ queryKey: ['releases'], queryFn: api.releases });
export const useSnapshot = (id: number | null) =>
  useQuery({ queryKey: ['snapshot', id], queryFn: () => api.snapshot(id!), enabled: id !== null, staleTime: Infinity });
export const useCompare = (base: number | null, target: number | null) =>
  useQuery({ queryKey: ['compare', base, target], queryFn: () => api.compare(base!, target!), enabled: base !== null && target !== null, staleTime: Infinity });
export const usePrompts = () => useQuery({ queryKey: ['prompts'], queryFn: api.prompts });
export const useRuns = (poll = false) =>
  useQuery({ queryKey: ['runs'], queryFn: api.runs, refetchInterval: (q) => (poll || q.state.data?.some((r) => r.state === 'running') ? 2000 : false) });
export const useRun = (id: number) =>
  useQuery({ queryKey: ['run', id], queryFn: () => api.run(id), refetchInterval: (q) => (q.state.data?.active || q.state.data?.state === 'running' ? 2000 : false) });

/** После смены подключения сбрасываем всё, что зависит от него. */
export function useStatusMutation<A>(fn: (arg: A) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (data) => {
      if (data && typeof data === 'object' && 'mode' in data) client.setQueryData(['status'], data);
      void client.invalidateQueries();
    },
  });
}
