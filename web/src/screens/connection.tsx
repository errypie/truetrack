import { useState } from 'react';
import { KeyIcon } from '../icons';
import { api, errorText, type Status } from '../lib/api';
import { useStatusMutation } from '../lib/queries';
import { Button, Card, Notice } from '../ui';

const SOURCE_LABEL: Record<string, string> = {
  mtls: 'TPM (mTLS)',
  helper: 'helper',
  manual: 'вручную',
};

/** Авторизация СберТрека: mTLS ключом из TPM (или внешний helper) и ручной ввод Cookie. Значение живёт только в памяти. */
export function CookieCard({ status, compact }: { status: Status; compact?: boolean }) {
  const [value, setValue] = useState('');
  const save = useStatusMutation(api.setCookie);
  const clear = useStatusMutation(api.clearCookie);
  const authLogin = useStatusMutation(() => api.authTracker());
  if (status.mode !== 'live') return null;

  const has = status.tracker.hasCookie;
  const auth = status.auth;
  const sourceLabel = status.tracker.cookieSource ? SOURCE_LABEL[status.tracker.cookieSource] ?? status.tracker.cookieSource : null;
  const loginLabel = auth.mode === 'helper'
    ? (has ? 'Обновить через helper' : 'Получить Cookie (helper)')
    : (has ? 'Обновить через TPM (mTLS)' : 'Войти через TPM (mTLS)');

  const manualForm = (
    <form className="mt-3 flex flex-col gap-2 sm:flex-row" onSubmit={(e) => {
      e.preventDefault();
      save.mutate(value, { onSuccess: () => setValue('') });
    }}>
      <input className="field font-mono text-[13px]" value={value} onChange={(e) => setValue(e.target.value)}
        placeholder={has ? 'Вставь новый, чтобы заменить' : 'Cookie: SESSION=…; XSRF-TOKEN=…'} aria-label="Cookie" autoComplete="off" spellCheck={false} />
      <Button type="submit" kind={auth.ready ? 'plain' : 'primary'} disabled={!value.trim()} busy={save.isPending}>Применить</Button>
      {has && !auth.configured && <Button kind="plain" onClick={() => clear.mutate(undefined)} busy={clear.isPending}>Очистить</Button>}
    </form>
  );

  return (
    <Card className="p-5" as="section">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-line text-accent"><KeyIcon /></span>
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">
            {has
              ? `Сессия СберТрека активна${sourceLabel ? ` · ${sourceLabel}` : ''}`
              : (auth.ready ? 'Вход в СберТрек через TPM (mTLS)' : 'Вставь Cookie СберТрека')}
          </h2>
          {has && status.tracker.cookieNames.length > 0 && (
            <p className="mt-1 truncate font-mono text-xs text-muted">
              Куки ({status.tracker.cookieNames.length}): {status.tracker.cookieNames.join(', ')}
            </p>
          )}
          {!compact && (
            <p className="mt-1 text-sm text-muted">
              {auth.ready
                ? (auth.auto
                  ? 'mTLS-вход с ключом из TPM настроен: при загрузке релиза и истечении сессии Cookie обновится автоматически.'
                  : 'Нажми кнопку ниже для входа через TPM (mTLS). Значение хранится только в памяти.')
                : 'В DevTools СберТрека открой Network, выбери успешный запрос к API и скопируй Request Headers → Cookie. Значение хранится только в памяти и пропадает при перезапуске.'}
            </p>
          )}
        </div>
      </div>

      {auth.configured && (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button type="button" disabled={!auth.ready} busy={authLogin.isPending} onClick={() => authLogin.mutate(undefined)}>
            {loginLabel}
          </Button>
          {has && <Button kind="plain" onClick={() => clear.mutate(undefined)} busy={clear.isPending}>Очистить</Button>}
        </div>
      )}

      {auth.error && <div className="mt-3"><Notice>{auth.error}</Notice></div>}
      {authLogin.isError && <div className="mt-3"><Notice>{errorText(authLogin.error)}</Notice></div>}

      {auth.ready ? (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer text-fill hover:text-text">Или вставить Cookie вручную</summary>
          {manualForm}
        </details>
      ) : manualForm}

      {save.isError && <div className="mt-3"><Notice>{errorText(save.error)}</Notice></div>}
    </Card>
  );
}
