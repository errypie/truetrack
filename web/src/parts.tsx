/** Общие куски экранов задач: копирование кода, избранное, оценка, форматированное описание. */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { CopyIcon, StarIcon } from './icons';
import type { Severity, Task } from './lib/api';
import { useToggleFavorite } from './lib/queries';
import { severityOf } from './lib/severity';
import { blocks, tokenize } from './lib/text';
import { cx } from './ui';

export async function copyText(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    // Без доступа к буферу (http не на localhost, старый браузер) — запасной путь.
    const area = document.createElement('textarea');
    area.value = value;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.append(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    return ok;
  }
}

/** Код релиза или задачи: клик копирует в буфер. */
export function CopyCode({ value, className, big }: { value: string; className?: string; big?: boolean }) {
  const [done, setDone] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (await copyText(value)) {
      setDone(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => { setDone(false); }, 1400);
    }
  };
  return (
    <button type="button" onClick={(e) => { void copy(e); }} title="Скопировать" aria-label={`Скопировать ${value}`}
      className={cx('group/copy relative inline-flex shrink-0 items-center gap-1.5 rounded-lg font-mono whitespace-nowrap transition-colors hover:text-text',
        big ? 'text-inherit' : 'px-1.5 py-0.5 text-[13px] text-fill hover:bg-line', className)}>
      {value}
      <CopyIcon className={cx('shrink-0 opacity-40 transition-opacity group-hover/copy:opacity-100', big && 'size-5')} />
      <span role="status" className={cx('pointer-events-none absolute -top-8 left-1/2 -translate-x-1/2 rounded-lg bg-accent px-2 py-1 font-sans text-xs font-semibold whitespace-nowrap text-ink transition-opacity',
        done ? 'opacity-100' : 'opacity-0')}>{done ? 'Скопировано' : ''}</span>
    </button>
  );
}

export function FavoriteButton({ task, className }: { task: Task; className?: string }) {
  const toggle = useToggleFavorite();
  const on = !!task.favorite;
  return (
    <button type="button" aria-pressed={on} aria-label={on ? 'Убрать из избранного' : 'В избранное'} title={on ? 'Убрать из избранного' : 'В избранное'}
      onClick={(e) => { e.stopPropagation(); toggle.mutate({ key: task.key, on: !on }); }}
      className={cx('grid size-8 shrink-0 place-items-center rounded-full transition-colors hover:bg-line', on ? 'text-accent' : 'text-muted hover:text-text', className)}>
      <StarIcon className={on ? 'fill-current' : undefined} />
    </button>
  );
}

export function SeverityBadge({ severity, small }: { severity: Severity; small?: boolean }) {
  const s = severityOf(severity);
  return (
    <span className={cx('inline-flex shrink-0 items-center gap-1.5 rounded-full font-semibold', small ? 'px-2 py-px text-xs' : 'px-2.5 py-0.5 text-[13px]')}
      style={{ color: s.color, background: `color-mix(in srgb, ${s.color} 14%, transparent)` }}>
      <span className="size-1.5 rounded-full" style={{ background: s.color }} aria-hidden="true" />{s.label}
    </span>
  );
}

/** Цвет полосы слева у карточки задачи: оценка анализа, если есть. */
export const severityStripe = (t: Task) => (t.analysis ? severityOf(t.analysis.severity).color : undefined);

function Line({ text, onKey, known }: { text: string; onKey?: (key: string) => void; known?: Set<string> }) {
  return (
    <>
      {tokenize(text).map((t, i) => {
        if (t.type === 'url') {
          return <a key={i} href={t.value} target="_blank" rel="noopener noreferrer" className="break-all text-accent underline decoration-accent/40 underline-offset-[3px] hover:decoration-accent">{t.value}</a>;
        }
        if (t.type === 'key') {
          return known?.has(t.value) && onKey
            ? <button key={i} type="button" onClick={() => onKey(t.value)} className="rounded bg-accent/10 px-1 font-mono text-[0.9em] text-accent hover:bg-accent/20" title="Открыть задачу">{t.value}</button>
            : <CopyCode key={i} value={t.value} className="!px-1 !py-0 !text-[0.9em]" />;
        }
        return <span key={i}>{t.value}</span>;
      })}
    </>
  );
}

/** Описание задачи: абзацы, списки, подзаголовки, кликабельные ссылки и ключи задач. */
export function RichText({ text, onKey, known, className }: { text: string; onKey?: (key: string) => void; known?: Set<string>; className?: string }) {
  const out: ReactNode[] = [];
  blocks(text).forEach((b, i) => {
    if (b.kind === 'gap') { out.push(<div key={i} className="h-3" aria-hidden="true" />); return; }
    const line = <Line text={b.text} onKey={onKey} known={known} />;
    if (b.kind === 'h') out.push(<p key={i} className="mt-1 font-sans text-[13px] font-semibold tracking-wide text-muted uppercase">{line}</p>);
    else if (b.kind === 'li') out.push(<p key={i} className="relative pl-6"><span className="absolute left-1.5 text-accent" aria-hidden="true">•</span>{line}</p>);
    else if (b.kind === 'ol') out.push(<p key={i} className="relative pl-7"><span className="absolute left-0 font-sans text-[0.85em] font-semibold text-muted">{b.marker}</span>{line}</p>);
    else out.push(<p key={i}>{line}</p>);
  });
  return <div className={cx('space-y-1', className)}>{out}</div>;
}
