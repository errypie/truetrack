import { useState } from 'react';
import { KeyIcon } from '../icons';
import { api, errorText, type Status } from '../lib/api';
import { useStatusMutation } from '../lib/queries';
import { Button, Card, Notice } from '../ui';

/** Ввод Cookie СберТрека. Значение уходит на локальный сервер и живёт только в памяти процесса. */
export function CookieCard({ status, compact }: { status: Status; compact?: boolean }) {
  const [value, setValue] = useState('');
  const save = useStatusMutation(api.setCookie);
  const clear = useStatusMutation(api.clearCookie);
  if (status.mode !== 'live') return null;
  const has = status.tracker.hasCookie;
  return (
    <Card className="p-5" as="section">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-line text-accent"><KeyIcon /></span>
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">{has ? 'Cookie СберТрека задан' : 'Вставь Cookie СберТрека'}</h2>
          {!compact && (
            <p className="mt-1 text-sm text-muted">
              В DevTools СберТрека открой Network, выбери успешный запрос к API и скопируй Request Headers → Cookie.
              Значение хранится только в памяти и пропадает при перезапуске.
            </p>
          )}
        </div>
      </div>
      <form className="mt-4 flex flex-col gap-2 sm:flex-row" onSubmit={(e) => {
        e.preventDefault();
        save.mutate(value, { onSuccess: () => setValue('') });
      }}>
        <input className="field font-mono text-[13px]" value={value} onChange={(e) => setValue(e.target.value)}
          placeholder={has ? 'Вставь новый, чтобы заменить' : 'Cookie: SESSION=…; XSRF-TOKEN=…'} aria-label="Cookie" autoComplete="off" spellCheck={false} />
        <Button type="submit" disabled={!value.trim()} busy={save.isPending}>Применить</Button>
        {has && <Button kind="plain" onClick={() => clear.mutate(undefined)} busy={clear.isPending}>Очистить</Button>}
      </form>
      {save.isError && <div className="mt-3"><Notice>{errorText(save.error)}</Notice></div>}
    </Card>
  );
}
