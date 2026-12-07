import { describe, expect, it } from 'vitest';
import type { Task } from '../lib/api';
import { applyFilters, NO_ASSIGNEE, plural, readFilters } from '../lib/tasks';

const task = (p: Partial<Task>): Task => ({
  key: 'A-1', title: '', kind: '', category: 'story', status: 'Открыт', statusGroup: 'todo', priority: '', assignee: '',
  author: '', created: '', description: '', attributes: {}, fixVersion: '', jiraKeys: [], missing: false, url: null, ...p,
});

describe('filters', () => {
  const tasks = [task({ key: 'A-1', title: 'Вход', assignee: 'Иванов' }), task({ key: 'A-2', title: 'Отчёт', category: 'defect' })];
  it('filters by search, type and missing assignee', () => {
    expect(applyFilters(tasks, readFilters(new URLSearchParams('q=вход'))).map((t) => t.key)).toEqual(['A-1']);
    expect(applyFilters(tasks, readFilters(new URLSearchParams('type=defect'))).map((t) => t.key)).toEqual(['A-2']);
    expect(applyFilters(tasks, readFilters(new URLSearchParams({ assignee: NO_ASSIGNEE }))).map((t) => t.key)).toEqual(['A-2']);
  });
  it('plural', () => {
    expect([1, 2, 5, 11, 21, 22].map((n) => plural(n, 'задача', 'задачи', 'задач'))).toEqual(['задача', 'задачи', 'задач', 'задач', 'задача', 'задачи']);
  });
});

describe('insight filters', () => {
  const tasks = [
    task({ key: 'A-1', favorite: true, analysis: { severity: 'critical', summary: '', rationale: '', risks: [], recommendations: [], questions: [], runId: 1 } }),
    task({ key: 'A-2' }),
  ];
  it('filters by severity, unanalysed and favorites', () => {
    expect(applyFilters(tasks, readFilters(new URLSearchParams('sev=critical'))).map((t) => t.key)).toEqual(['A-1']);
    expect(applyFilters(tasks, readFilters(new URLSearchParams('sev=none'))).map((t) => t.key)).toEqual(['A-2']);
    expect(applyFilters(tasks, readFilters(new URLSearchParams('fav=1'))).map((t) => t.key)).toEqual(['A-1']);
  });
});

describe('jira search', () => {
  const tasks = [
    task({ key: 'A-1', title: 'Вход', jiraKeys: ['JRA-7'], jiraTexts: { Jira: 'JRA-7 Маскирование ПДн', 'Jira ИБ': 'SEC-3 Ревью доступа' } }),
    task({ key: 'A-2', title: 'Маскирование в отчёте' }),
  ];
  const f = (q: string, where = '') => applyFilters(tasks, readFilters(new URLSearchParams({ q, where }))).map((t) => t.key);
  it('searches everywhere by default', () => {
    expect(f('маскирование')).toEqual(['A-1', 'A-2']);
    expect(f('jra-7')).toEqual(['A-1']);
  });
  it('limits search to SberTrack, all Jira or one Jira server', () => {
    expect(f('маскирование', 'st')).toEqual(['A-2']);
    expect(f('маскирование', 'jira')).toEqual(['A-1']);
    expect(f('ревью', 'jira:Jira ИБ')).toEqual(['A-1']);
    expect(f('ревью', 'jira:Jira')).toEqual([]);
    expect(f('вход', 'jira')).toEqual([]);
  });
});
