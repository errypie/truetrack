import type { Answer, Severity } from './api';

export const SEVERITIES: { id: Severity; label: string; color: string }[] = [
  { id: 'critical', label: 'Критический', color: '#f0616d' },
  { id: 'high', label: 'Высокий', color: '#d98b80' },
  { id: 'medium', label: 'Средний', color: '#e6c15a' },
  { id: 'low', label: 'Низкий', color: '#7fb2f0' },
  { id: 'info', label: 'Инфо', color: '#8e9098' },
];
export const severityOf = (id: Severity) => SEVERITIES.find((s) => s.id === id)!;
export const severityRank = (a: Answer) => (a.result ? SEVERITIES.findIndex((s) => s.id === a.result!.severity) : a.status === 'error' ? -1 : SEVERITIES.length);

/** Вопросы команде из всех карточек — в Markdown, чтобы вставить в чат или задачу. */
export function questionsMarkdown(release: string, answers: Answer[]) {
  const blocks = answers.filter((a) => a.result?.questions.length).map((a) =>
    `### ${a.key} ${a.title}\n${a.result!.questions.map((q) => `- ${q}`).join('\n')}`);
  return `## Вопросы команде по ${release}\n\n${blocks.join('\n\n')}\n`;
}
