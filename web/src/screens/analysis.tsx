import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api, errorText, type Snapshot, type Task } from '../lib/api';
import { usePrompts, useRuns, useStatus } from '../lib/queries';
import { navigate } from '../lib/router';
import { tasksWord } from '../lib/tasks';
import { Button, Card, Field, Notice, Segmented } from '../ui';
import { RunList } from './runs';

export function AnalysisView({ snapshot, visible, filtered }: { snapshot: Snapshot; visible: Task[]; filtered: boolean }) {
  const prompts = usePrompts().data ?? [];
  const status = useStatus().data;
  const runs = useRuns().data?.filter((r) => r.release === snapshot.release) ?? [];
  const [prompt, setPrompt] = useState('');
  const [scope, setScope] = useState<'all' | 'filtered'>(filtered ? 'filtered' : 'all');
  const client = useQueryClient();
  const chosen = prompt || prompts[0]?.name || '';
  const all = snapshot.tasks.filter((t) => !t.missing);
  const picked = scope === 'filtered' ? visible.filter((t) => !t.missing) : all;
  const start = useMutation({
    mutationFn: () => api.startRun(snapshot.id, chosen, scope === 'filtered' ? picked.map((t) => t.key) : undefined),
    onSuccess: ({ runId }) => {
      void client.invalidateQueries({ queryKey: ['runs'] });
      navigate(`/runs/${runId}`);
    },
  });
  const body = prompts.find((p) => p.name === chosen)?.body;

  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <Card as="section" className="p-5">
        <h2 className="font-semibold">Отправить карточки в GigaCode</h2>
        <p className="mt-1 text-sm text-muted">
          По одному запросу на карточку к {status?.gigacode.base ?? 'GigaCode'}. Ответ — JSON с оценкой, обоснованием, рисками и вопросами команде. Ответы сохраняются сразу; карточка с ошибкой не останавливает запуск, а если GigaCode недоступен — запуск встаёт на паузу и его можно продолжить с того же места.
        </p>
        <div className="mt-5 space-y-4">
          <Field label="Промпт" hint={<>Редактировать промпты — в <a className="text-accent" href="#/settings">настройках</a>.</>}>
            <select className="field" value={chosen} onChange={(e) => setPrompt(e.target.value)}>
              {prompts.map((p) => <option key={p.name}>{p.name}</option>)}
            </select>
          </Field>
          {body && <p className="line-clamp-4 rounded-[14px] bg-bg/60 px-4 py-3 text-sm text-fill">{body}</p>}
          <div>
            <span className="mb-1.5 block text-sm text-muted">Какие карточки</span>
            <Segmented label="Какие карточки" value={scope} onChange={setScope} options={[
              { id: 'all', label: `Все · ${all.length}` },
              { id: 'filtered', label: `По фильтрам · ${visible.filter((t) => !t.missing).length}` },
            ]} />
            {scope === 'filtered' && !filtered && <p className="mt-2 text-xs text-muted">Фильтры не заданы — задай их во вкладке «Список».</p>}
          </div>
          <Button onClick={() => start.mutate()} busy={start.isPending} disabled={!chosen || !picked.length}>
            Запустить анализ · {tasksWord(picked.length)}
          </Button>
          {start.isError && <Notice>{errorText(start.error)}</Notice>}
        </div>
      </Card>
      <section>
        <h2 className="mb-2 px-1 font-medium">Запуски по релизу <span className="text-[13px] font-normal text-muted">{runs.length}</span></h2>
        {runs.length ? <RunList runs={runs} /> : <Card className="p-6 text-sm text-muted">Запусков ещё не было.</Card>}
      </section>
    </div>
  );
}
