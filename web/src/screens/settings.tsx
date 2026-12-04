import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { PlusIcon, TrashIcon } from '../icons';
import { api, errorText, type Prompt, type Status } from '../lib/api';
import { usePrompts, useStatus, useStatusMutation } from '../lib/queries';
import { Button, Card, Field, Loaded, Notice, PageHeader } from '../ui';
import { CookieCard } from './connection';

function Section({ title, sub, children }: { title: string; sub?: ReactNode; children: ReactNode }) {
  return (
    <Card as="section" className="p-5">
      <h2 className="font-semibold">{title}</h2>
      {sub && <p className="mt-1 text-sm text-muted">{sub}</p>}
      <div className="mt-4">{children}</div>
    </Card>
  );
}

function TrackerForm({ status }: { status: Status }) {
  const live = status.mode === 'live';
  const [origin, setOrigin] = useState(live ? status.tracker.origin : '');
  const [tenant, setTenant] = useState(live ? status.tracker.tenant : 'default');
  const [caFile, setCaFile] = useState(status.tracker.caFile ?? '');
  const save = useStatusMutation(() => api.setTracker(origin, tenant, caFile));
  const demo = useStatusMutation(api.useDemo);
  return (
    <Section title="СберТрек" sub="Адрес, tenant и путь к сертификату сохраняются в базе. Снимки привязаны к адресу и tenant.">
      <form className="grid gap-3 sm:grid-cols-[1fr_12rem]" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
        <Field label="HTTPS-адрес"><input className="field" value={origin} onChange={(e) => setOrigin(e.target.value)} placeholder="https://tracker.example" /></Field>
        <Field label="Tenant" hint="Значение tenant= из адреса задачи в СберТреке">
          <input className="field" value={tenant} onChange={(e) => setTenant(e.target.value)} />
        </Field>
        <div className="sm:col-span-2">
          <Field label="Корпоративный CA-сертификат (необязательно)"
            hint="Полный путь к PEM-файлу на этой машине. Нужен, если СберТрек отвечает ошибкой проверки сертификата. Пустое поле — системные сертификаты.">
            <input className="field font-mono text-[13px]" value={caFile} onChange={(e) => setCaFile(e.target.value)}
              placeholder="/home/user/certs/corp-ca.pem" spellCheck={false} autoComplete="off" />
          </Field>
        </div>
        <div className="sm:col-span-2"><Button type="submit" busy={save.isPending} disabled={!origin.trim()}>Сохранить и подключить</Button></div>
      </form>
      {save.isError && <div className="mt-3"><Notice>{errorText(save.error)}</Notice></div>}
      {status.tracker.caError && <div className="mt-3"><Notice>{status.tracker.caError} Сейчас используются системные сертификаты.</Notice></div>}
      <div className="mt-4 flex flex-wrap items-center gap-3 text-sm text-muted">
        {live ? <>Сейчас: {status.tracker.origin} · {status.tracker.tenant}{status.tracker.caFile ? ` · CA: ${status.tracker.caFile}` : ''}
          <Button kind="ghost" onClick={() => demo.mutate(undefined)} busy={demo.isPending}>Перейти в деморежим</Button></>
          : 'Сейчас включён деморежим.'}
      </div>
    </Section>
  );
}

function GigaCodeForm({ status }: { status: Status }) {
  const [base, setBase] = useState(status.gigacode.base);
  const [token, setToken] = useState('');
  const save = useStatusMutation(({ clear }: { clear: boolean }) => api.setGigacode(base, clear ? undefined : token, clear));
  useEffect(() => { setBase(status.gigacode.base); }, [status.gigacode.base]);
  return (
    <Section title="GigaCode" sub={<>OpenAI-совместимый адрес. Рекомендуемый запуск: <code className="font-mono">--approval-mode plan --api-permission reject</code>. Токен хранится только в памяти.</>}>
      <form className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end" onSubmit={(e) => { e.preventDefault(); save.mutate({ clear: false }, { onSuccess: () => setToken('') }); }}>
        <Field label="Адрес"><input className="field" value={base} onChange={(e) => setBase(e.target.value)} /></Field>
        <Field label={status.gigacode.hasToken ? 'Bearer-токен задан' : 'Bearer-токен (необязательно)'}>
          <input className="field" type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" placeholder={status.gigacode.hasToken ? 'Новый, чтобы заменить' : ''} />
        </Field>
        <Button type="submit" busy={save.isPending}>Сохранить</Button>
      </form>
      {status.gigacode.hasToken && <Button kind="ghost" className="mt-2" onClick={() => save.mutate({ clear: true })}>Удалить токен</Button>}
      {save.isError && <div className="mt-3"><Notice>{errorText(save.error)}</Notice></div>}
    </Section>
  );
}

function JiraForm({ status }: { status: Status }) {
  const j = status.jira;
  const [base, setBase] = useState(j.baseFromEnv ? '' : j.base ?? '');
  const [caFile, setCaFile] = useState(j.caFile ?? '');
  const [jql, setJql] = useState(j.releaseJql);
  const [token, setToken] = useState('');
  const save = useStatusMutation(({ clear }: { clear: boolean }) =>
    api.setJira({ base, caFile, releaseJql: jql, token: clear ? undefined : token, clearToken: clear }));
  const check = useMutation({ mutationFn: api.checkJira });
  const tokenLabel = j.tokenSource === 'env' ? 'Токен взят из .env' : j.tokenSource === 'memory' ? 'Токен задан (в памяти)' : 'Personal Access Token';
  return (
    <Section title="Jira" sub={<>Jira Server / Data Center, Personal Access Token (<code className="font-mono">Authorization: Bearer</code>).
      Надёжнее держать токен в <code className="font-mono">~/.truetrack/.env</code> строкой <code className="font-mono">TRUETRACK_JIRA_TOKEN=…</code> — он не попадает ни в базу, ни в репозиторий.
      Токен из этого поля живёт только в памяти до перезапуска.</>}>
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save.mutate({ clear: false }, { onSuccess: () => setToken('') }); }}>
        <Field label="HTTPS-адрес Jira" hint={j.baseFromEnv ? `Сейчас из TRUETRACK_JIRA_URL: ${j.base}` : 'Корень Jira, например https://jira.example или https://host/jira'}>
          <input className="field" value={base} onChange={(e) => setBase(e.target.value)} placeholder="https://jira.example" spellCheck={false} />
        </Field>
        <Field label={tokenLabel} hint={j.tokenSource === 'env' ? 'Введённый здесь токен заменит его до перезапуска.' : undefined}>
          <input className="field" type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off"
            placeholder={j.hasToken ? 'Новый, чтобы заменить' : ''} />
        </Field>
        <div className="sm:col-span-2">
          <Field label="JQL задач релиза (необязательно)"
            hint={<>{'{release}'} заменится на ключ релиза. Например <code className="font-mono">fixVersion = "{'{release}'}"</code> или <code className="font-mono">labels = "{'{release}'}"</code>. Покажет задачи Jira, которых нет в СберТреке.</>}>
            <input className="field font-mono text-[13px]" value={jql} onChange={(e) => setJql(e.target.value)} placeholder={'fixVersion = "{release}"'} spellCheck={false} />
          </Field>
        </div>
        <div className="sm:col-span-2">
          <Field label="Корпоративный CA-сертификат (необязательно)" hint="PEM-файл. Пусто — тот же, что у СберТрека, или системные сертификаты.">
            <input className="field font-mono text-[13px]" value={caFile} onChange={(e) => setCaFile(e.target.value)} placeholder="/home/user/certs/corp-ca.pem" spellCheck={false} autoComplete="off" />
          </Field>
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
          <Button type="submit" busy={save.isPending}>Сохранить</Button>
          <Button kind="plain" onClick={() => check.mutate()} busy={check.isPending} disabled={!j.base && !j.demo}>Проверить подключение</Button>
          {j.tokenSource === 'memory' && <Button kind="ghost" onClick={() => save.mutate({ clear: true })}>Удалить токен из памяти</Button>}
        </div>
      </form>
      {save.isError && <div className="mt-3"><Notice>{errorText(save.error)}</Notice></div>}
      {check.isError && <div className="mt-3"><Notice>{errorText(check.error)}</Notice></div>}
      {check.isSuccess && <p className="mt-3 text-sm text-accent" role="status">Подключено: {check.data.user} · {check.data.base}</p>}
      <p className="mt-4 text-sm text-muted">
        {j.demo ? 'Сейчас деморежим: без адреса используется вымышленная Jira.'
          : j.base ? `Сейчас: ${j.base}${j.hasToken ? '' : ' · токена нет'}` : 'Jira не подключена.'}
      </p>
    </Section>
  );
}

function PromptEditor({ prompt, onDone }: { prompt?: Prompt; onDone: () => void }) {
  const [name, setName] = useState(prompt?.name ?? '');
  const [body, setBody] = useState(prompt?.body ?? '');
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: () => api.savePrompt({ name, body, original: prompt?.name }),
    onSuccess: (list) => { client.setQueryData(['prompts'], list); onDone(); },
  });
  return (
    <form className="space-y-3 rounded-2xl bg-bg/60 p-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <Field label="Название"><input className="field" value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Текст"><textarea className="field min-h-36 resize-y" value={body} onChange={(e) => setBody(e.target.value)} /></Field>
      {save.isError && <Notice>{errorText(save.error)}</Notice>}
      <div className="flex gap-2">
        <Button type="submit" busy={save.isPending} disabled={!name.trim() || !body.trim()}>Сохранить</Button>
        <Button kind="plain" onClick={onDone}>Отмена</Button>
      </div>
    </form>
  );
}

function Prompts() {
  const prompts = usePrompts();
  const [editing, setEditing] = useState<string | null>(null);
  const client = useQueryClient();
  const remove = useMutation({ mutationFn: api.deletePrompt, onSuccess: (list) => client.setQueryData(['prompts'], list) });
  return (
    <Section title="Промпты анализа" sub="Системный промпт для каждой карточки. К нему добавляется защита от инструкций внутри карточки.">
      <Loaded query={prompts} heights={[60, 60]}>
        {(list) => (
          <ul className="space-y-2">
            {list.map((p) => (
              <li key={p.name}>
                {editing === p.name ? <PromptEditor prompt={p} onDone={() => setEditing(null)} /> : (
                  <div className="flex items-start gap-3 rounded-2xl bg-bg/60 p-4">
                    <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setEditing(p.name)}>
                      <span className="block font-medium">{p.name}</span>
                      <span className="mt-1 line-clamp-2 block text-sm text-muted">{p.body}</span>
                    </button>
                    <button type="button" aria-label={`Удалить ${p.name}`} className="grid size-9 place-items-center rounded-full text-muted hover:bg-line hover:text-late"
                      onClick={() => window.confirm(`Удалить промпт «${p.name}»?`) && remove.mutate(p.name)}><TrashIcon /></button>
                  </div>
                )}
              </li>
            ))}
            <li>{editing === '' ? <PromptEditor onDone={() => setEditing(null)} />
              : <Button kind="plain" onClick={() => setEditing('')}><PlusIcon /> Новый промпт</Button>}</li>
          </ul>
        )}
      </Loaded>
    </Section>
  );
}

export function SettingsScreen() {
  const status = useStatus();
  return (
    <>
      <PageHeader title="Настройки" />
      <Loaded query={status} heights={[200, 160, 200]}>
        {(s) => (
          <div className="grid max-w-4xl gap-3">
            <TrackerForm key={`${s.tracker.origin}|${s.tracker.caFile ?? ""}`} status={s} />
            <CookieCard status={s} compact />
            <GigaCodeForm status={s} />
            <Prompts />
            <JiraForm key={`${s.jira.base ?? ''}|${s.jira.caFile ?? ''}|${s.jira.releaseJql}`} status={s} />
          </div>
        )}
      </Loaded>
    </>
  );
}
