import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { PlusIcon, TrashIcon } from '../icons';
import { api, errorText, type Prompt, type Status } from '../lib/api';
import { usePrompts, useStatus, useStatusMutation } from '../lib/queries';
import { Button, Card, cx, Field, Loaded, Notice, PageHeader } from '../ui';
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

const AUTH_TEMPLATE = `# Вариант 1: встроенный mTLS-туннель (OpenSSL 3 + pkcs11-provider + TPM)
TRUETRACK_AUTH_MODE=app                     # app (OIDC до СберТрека) или keycloak (остановиться на Keycloak)
TRUETRACK_AUTH_KEYCLOAK_HOST=<KEYCLOAK_HOST>
TRUETRACK_AUTH_REALM=<REALM>
TRUETRACK_AUTH_CLIENT_ID=<CLIENT_ID>
TRUETRACK_AUTH_REDIRECT_URI=https://<APP_HOST>/.../redirect_uri
TRUETRACK_AUTH_SCOPES=openid
TRUETRACK_AUTH_CERT=<CERT_PEM_PATH>
TRUETRACK_AUTH_KEY_URI=pkcs11:model=<MODEL>;manufacturer=<MANUFACTURER>;serial=<SERIAL>;token=<TOKEN_LABEL>;id=<KEY_ID_HEX>;object=<KEY_LABEL>;type=private
# Либо готовый pkcs11.cnf, либо путь к PKCS#11-библиотеке и ossl-modules:
TRUETRACK_AUTH_PKCS11_CNF=<TEST_DIR>/pkcs11.cnf
# TRUETRACK_AUTH_PKCS11_MODULE=<PKCS11_MODULE>
# TRUETRACK_AUTH_OSSL_MODULES_DIR=<OSSL_MODULES_DIR>
# TRUETRACK_AUTH_APP_START_URL=https://<APP_HOST>/swtr/   # если приложению нужна своя state-кука
# TRUETRACK_AUTH_APP_MTLS=false                           # true, если <APP_HOST> тоже требует mTLS
# TRUETRACK_AUTH_AUTO=true                                # автологин при загрузке и истечении сессии

# Вариант 2: вызов внешнего helper-скрипта (выводит JSON {"cookie_name": "value"})
# TRUETRACK_AUTH_MODE=helper
# TRUETRACK_AUTH_HELPER=python3 <TEST_DIR>/auth_cookies.py --mtls --json`;

const AUTH_MODE_LABEL: Record<string, string> = {
  app: 'TPM / mTLS → Keycloak → СберТрек (OIDC)',
  keycloak: 'TPM / mTLS → только Keycloak',
  helper: 'Внешний helper (subprocess)',
};

function AuthForm({ status }: { status: Status }) {
  const a = status.auth;
  const login = useStatusMutation(() => api.authTracker());
  const live = status.mode === 'live';
  return (
    <Section title="Авторизация СберТрека (TPM / mTLS)" sub={<>
      Автоматическое получение сессионных Cookie через mTLS с ключом из TPM (OpenSSL 3 + <code className="font-mono">pkcs11-provider</code>) или внешний helper.
      Параметры задаются в <code className="mx-1 font-mono text-text">{a.envFile}</code> — ключи и Cookie не попадают ни в базу, ни в репозиторий. Конфиг перечитывается при каждом запросе.
    </>}>
      {a.configured ? (
        <div className="rounded-2xl bg-bg/60 p-4 text-sm">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-medium">{AUTH_MODE_LABEL[a.mode] ?? a.mode}</span>
            {a.keycloakHost && <span className="font-mono text-[13px] text-fill">{a.keycloakHost}{a.realm ? ` · ${a.realm}` : ''}</span>}
            {a.helper && <span className="font-mono text-[13px] text-fill">{a.helper}</span>}
            <span className={cx('ml-auto text-[13px]', a.error ? 'text-late' : a.ready ? 'text-accent' : 'text-muted')}>
              {a.error ? 'Ошибка в конфиге' : a.auto ? 'Готово · автологин включён' : 'Готово · вход по кнопке'}
            </span>
          </div>
          {a.clientId && (
            <p className="mt-1 text-[13px] text-muted">
              client_id: <code className="font-mono">{a.clientId}</code>
              {a.appStartUrl && <> · старт: <code className="font-mono">{a.appStartUrl}</code></>}
              {a.appMtls && ' · mTLS на домене приложения'}
            </p>
          )}
          {a.error && <p className="mt-1 text-[13px] text-late">{a.error}</p>}
        </div>
      ) : (
        <p className="text-sm text-muted">mTLS-авторизация в конфиге не задана — используется ручная вставка Cookie.</p>
      )}
      {a.ready && live && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button kind="plain" onClick={() => login.mutate(undefined)} busy={login.isPending}>
            {a.mode === 'helper' ? 'Проверить helper и обновить Cookie' : 'Войти через TPM (mTLS)'}
          </Button>
        </div>
      )}
      {login.isError && <div className="mt-3"><Notice>{errorText(login.error)}</Notice></div>}
      <details className="mt-4 text-sm">
        <summary className="cursor-pointer text-fill hover:text-text">Шаблон конфига для TPM / mTLS и helper</summary>
        <pre className="mt-2 overflow-x-auto rounded-[12px] bg-bg/60 p-3 font-mono text-[13px] text-fill">{AUTH_TEMPLATE}</pre>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
          <li>Автономный тест из терминала: <code className="font-mono">python -m truetrack.auth_mtls --keycloak-only --json</code>.</li>
          <li>В <code className="font-mono">openssl s_client</code> всегда передаются и <code className="font-mono">-cert</code> (PEM), и <code className="font-mono">-key</code> (PKCS#11 URI).</li>
          <li>Переменные окружения с теми же именами важнее файла <code className="font-mono">.env</code>.</li>
        </ul>
      </details>
    </Section>
  );
}

const JIRA_TEMPLATE = `# Первая Jira
TRUETRACK_JIRA_NAME=Jira
TRUETRACK_JIRA_URL=https://jira.example
TRUETRACK_JIRA_TOKEN=первый-PAT
TRUETRACK_JIRA_JQL=fixVersion = "{release}"

# Вторая Jira (номер 2 — любой: 2, 3, SEC…)
TRUETRACK_JIRA_2_NAME=Jira ИБ
TRUETRACK_JIRA_2_URL=https://jira2.example/jira
TRUETRACK_JIRA_2_TOKEN=второй-PAT
TRUETRACK_JIRA_2_PROJECTS=SEC, RISK
# TRUETRACK_JIRA_2_CA=/путь/к/corp-ca.pem`;

function JiraForm({ status }: { status: Status }) {
  const j = status.jira;
  const client = useQueryClient();
  // Конфиг перечитывается сервером при каждом запросе — после проверки обновляем и список серверов.
  const check = useMutation({ mutationFn: api.checkJira, onSettled: () => { void client.invalidateQueries({ queryKey: ['status'] }); } });
  const results = new Map(check.data?.map((r) => [r.id, r]));
  return (
    <Section title="Jira" sub={<>Jira Server / Data Center, Personal Access Token, только чтение. Серверы и токены задаются в конфиге
      <code className="mx-1 font-mono text-text">{j.envFile}</code>— токены не попадают ни в базу, ни в репозиторий. Конфиг перечитывается при каждом запросе, перезапуск не нужен.</>}>
      {j.servers.length > 0 && !j.demo ? (
        <ul className="space-y-2">
          {j.servers.map((s) => {
            const r = results.get(s.id);
            return (
              <li key={s.id} className="rounded-2xl bg-bg/60 p-4 text-sm">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-medium">{s.name}</span>
                  <span className="font-mono text-[13px] text-fill">{s.base}</span>
                  <span className={cx('ml-auto text-[13px]', s.error || r?.error ? 'text-late' : r?.ok ? 'text-accent' : 'text-muted')}>
                    {s.error ? 'Ошибка в конфиге' : r ? (r.ok ? `Подключено: ${r.user}` : 'Нет связи') : s.hasToken ? 'Токен задан' : 'Нет токена'}
                  </span>
                </div>
                <p className="mt-1 text-[13px] text-muted">
                  {s.projects.length ? `Проекты: ${s.projects.join(', ')}` : 'Проекты не указаны — ключи, не найденные на других серверах, ищутся здесь'}
                  {s.releaseJql && <> · JQL релиза: <code className="font-mono">{s.releaseJql}</code></>}
                  {s.caFile && <> · CA: <code className="font-mono">{s.caFile}</code></>}
                </p>
                {(s.error ?? r?.error) && <p className="mt-1 text-[13px] text-late">{s.error ?? r?.error}</p>}
              </li>
            );
          })}
        </ul>
      ) : <p className="text-sm text-muted">{j.demo ? 'В конфиге нет Jira — в деморежиме работает вымышленная Jira.' : 'В конфиге нет Jira.'}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button kind="plain" onClick={() => check.mutate()} busy={check.isPending}>Проверить подключение</Button>
      </div>
      {check.isError && <div className="mt-3"><Notice>{errorText(check.error)}</Notice></div>}
      {j.demo && check.data?.[0]?.ok && <p className="mt-3 text-sm text-accent" role="status">Подключено: {check.data[0].user}</p>}
      <details className="mt-4 text-sm">
        <summary className="cursor-pointer text-fill hover:text-text">Шаблон конфига для двух Jira</summary>
        <pre className="mt-2 overflow-x-auto rounded-[12px] bg-bg/60 p-3 font-mono text-[13px] text-fill">{JIRA_TEMPLATE}</pre>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
          <li><code className="font-mono">PROJECTS</code> — ключи проектов, которые живут на этом сервере. Остальные ключи ищутся по серверам по порядку.</li>
          <li><code className="font-mono">JQL</code> — необязательный запрос задач релиза, <code className="font-mono">{'{release}'}</code> заменится на ключ релиза.</li>
          <li>Переменные окружения с теми же именами важнее файла.</li>
        </ul>
      </details>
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
            <AuthForm status={s} />
            <GigaCodeForm status={s} />
            <Prompts />
            <JiraForm status={s} />
          </div>
        )}
      </Loaded>
    </>
  );
}
