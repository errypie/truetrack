import { QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { App } from '../app';
import { createClient } from '../lib/queries';

const status = {
  mode: 'demo',
  tracker: { origin: 'https://demo', tenant: 'demo', hasCookie: true, cookieSource: null, cookieNames: [], cookieUpdatedAt: null, caFile: null, caError: null },
  auth: { configured: false, ready: false, mode: 'app', auto: true, keycloakHost: null, realm: null, clientId: null, redirectUri: null, appStartUrl: null, appMtls: false, helper: null, error: null, envFile: '/home/u/.truetrack/.env' },
  demoRelease: 'DEMO-42', gigacode: { base: 'http://127.0.0.1:8765/v1', hasToken: false },
  jira: { servers: [{ id: 'demo', name: 'Jira (демо)', base: 'https://jira.demo.truetrack.local', projects: [], releaseJql: '', caFile: null, hasToken: true, error: null }], demo: true, envFile: '/home/u/.truetrack/.env' },
};
const responses: Record<string, unknown> = {
  '/api/status': status, '/api/releases': [], '/api/runs': [], '/api/prompts': [], '/api/journal': [],
};

beforeEach(() => {
  window.location.hash = '#/';
  // Новый Chrome возвращает Promise из scrollTo; эффект не должен отдавать его React как функцию очистки.
  vi.spyOn(window, 'scrollTo').mockImplementation((() => Promise.resolve()) as never);
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const path = String(input).split('?')[0]!;
    return new Response(JSON.stringify(responses[path] ?? {}), { status: 200, headers: { 'Content-Type': 'application/json' } });
  });
});
afterEach(() => { window.location.hash = ''; });

async function go(hash: string) {
  await act(async () => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  });
}

it('switches screens without unmounting the app', async () => {
  render(<QueryClientProvider client={createClient()}><App /></QueryClientProvider>);
  expect(await screen.findByRole('heading', { name: 'Релизы' })).toBeInTheDocument();
  for (const [hash, title] of [['#/journal', 'Журнал'], ['#/settings', 'Настройки'], ['#/runs', 'Анализ'], ['#/', 'Релизы']] as const) {
    await go(hash);
    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getAllByRole('navigation', { name: 'Разделы' }).length).toBeGreaterThan(0);
  }
});

it('shows TPM mTLS login button in live mode when auth is configured', async () => {
  const prev = responses['/api/status'];
  responses['/api/status'] = {
    ...status,
    mode: 'live',
    tracker: { ...status.tracker, origin: 'https://tracker.example', hasCookie: false },
    auth: { ...status.auth, configured: true, ready: true, keycloakHost: 'sso.example', realm: 'corp', clientId: 'sbertrack' },
  };
  try {
    render(<QueryClientProvider client={createClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole('button', { name: 'Войти через TPM (mTLS)' })).toBeInTheDocument();
    expect(screen.getByText('Автологин TPM')).toBeInTheDocument();
  } finally {
    responses['/api/status'] = prev;
  }
});
