import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { errorText, type Category, type StatusGroup } from './lib/api';
import { categoryOf, groupOf, percent } from './lib/tasks';

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ');

export function Card({ children, className, as: As = 'div' }: { children: ReactNode; className?: string; as?: 'div' | 'section' | 'article' }) {
  return <As className={cx('on-card rounded-card bg-card', className)}>{children}</As>;
}

type Kind = 'primary' | 'plain' | 'danger' | 'ghost';
const kinds: Record<Kind, string> = {
  primary: 'bg-accent text-ink',
  plain: 'bg-line text-text hover:bg-[#303136]',
  danger: 'bg-line text-late hover:bg-[#303136]',
  ghost: 'text-fill hover:bg-line hover:text-text',
};

export function Button({ children, onClick, kind = 'primary', disabled, type = 'button', className, busy }: {
  children: ReactNode; onClick?: () => void; kind?: Kind; disabled?: boolean; type?: 'button' | 'submit'; className?: string; busy?: boolean;
}) {
  return (
    <button type={type} onClick={onClick} disabled={disabled || busy} aria-busy={busy}
      className={cx('inline-flex min-h-11 items-center justify-center gap-2 rounded-[14px] px-4 text-[15px] font-semibold whitespace-nowrap transition-colors disabled:opacity-50', kinds[kind], className)}>
      {children}
    </button>
  );
}

export function Chip({ children, on, onClick, count, dot }: { children: ReactNode; on: boolean; onClick: () => void; count?: number; dot?: string }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={on}
      className={cx('inline-flex min-h-9 shrink-0 items-center gap-2 rounded-[14px] px-3.5 text-sm font-medium transition-colors',
        on ? 'bg-accent text-ink' : 'bg-card text-tab hover:text-text')}>
      {dot && <span className="size-2 rounded-full" style={{ background: on ? 'var(--color-ink)' : dot }} aria-hidden="true" />}
      {children}
      {count !== undefined && <span className={cx('text-[13px]', on ? 'text-ink/70' : 'text-muted')}>{count}</span>}
    </button>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { id: T; label: ReactNode }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div className="inline-flex rounded-[16px] bg-card p-1" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={value === o.id} onClick={() => onChange(o.id)}
          className={cx('inline-flex min-h-9 items-center gap-2 rounded-[12px] px-3.5 text-sm font-medium whitespace-nowrap',
            value === o.id ? 'bg-accent text-ink' : 'text-tab hover:text-text')}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function StatusPill({ group, status }: { group: StatusGroup; status: string }) {
  const g = groupOf(group);
  return (
    <span className="inline-flex max-w-full items-center gap-1.5 text-[13px] text-fill">
      <span className="size-2 shrink-0 rounded-full" style={{ background: g.color }} aria-hidden="true" />
      <span className="truncate">{status || 'Без статуса'}</span>
    </span>
  );
}

export function TypeBadge({ category, kind }: { category: Category; kind?: string }) {
  const c = categoryOf(category);
  return (
    <span className="inline-flex shrink-0 items-center rounded-lg px-2 py-0.5 text-xs font-semibold"
      style={{ color: c.color, background: `color-mix(in srgb, ${c.color} 14%, transparent)` }}>
      {kind || c.label}
    </span>
  );
}

export function Progress({ part, whole, color = 'var(--color-accent)' }: { part: number; whole: number; color?: string }) {
  return (
    <div className="h-1.5 overflow-hidden rounded-full bg-line" aria-hidden="true">
      <div className="h-full rounded-full" style={{ width: `${percent(part, whole)}%`, background: color }} />
    </div>
  );
}

export function Ring({ part, whole, size = 112, children }: { part: number; whole: number; size?: number; children?: ReactNode }) {
  const r = 44, c = 2 * Math.PI * r;
  const share = whole ? part / whole : 0;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg viewBox="0 0 100 100" className="size-full -rotate-90" aria-hidden="true">
        <circle cx="50" cy="50" r={r} fill="none" stroke="var(--color-line)" strokeWidth="7" />
        <circle cx="50" cy="50" r={r} fill="none" stroke="var(--color-accent)" strokeWidth="7" strokeLinecap="round"
          strokeDasharray={`${c * share} ${c}`} />
      </svg>
      <div className="absolute inset-0 grid place-items-center text-center">{children}</div>
    </div>
  );
}

export function SectionTitle({ children, count, right }: { children: ReactNode; count?: number; right?: ReactNode }) {
  return (
    <h2 className="mt-6 mb-2 flex items-baseline gap-2 px-1 font-medium first:mt-0">
      {children}
      {count !== undefined && <span className="text-[13px] font-normal text-muted">{count}</span>}
      {right && <span className="ml-auto text-[13px] font-normal text-muted">{right}</span>}
    </h2>
  );
}

export function PageHeader({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-[28px] leading-tight font-semibold">{title}</h1>
        {sub && <p className="mt-1 text-sm text-muted">{sub}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

export function Skeleton({ heights }: { heights: number[] }) {
  return (
    <div role="status" aria-label="Загрузка" className="space-y-3">
      {heights.map((h, i) => <div key={i} className="skeleton rounded-card bg-card" style={{ height: h }} />)}
    </div>
  );
}

export function Empty({ title, text, children }: { title: string; text?: ReactNode; children?: ReactNode }) {
  return (
    <Card className="px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      {text && <p className="mx-auto mt-1 max-w-md text-sm text-muted">{text}</p>}
      {children && <div className="mt-4 flex justify-center gap-2">{children}</div>}
    </Card>
  );
}

export function Notice({ children, tone = 'error' }: { children: ReactNode; tone?: 'error' | 'info' }) {
  return (
    <div role={tone === 'error' ? 'alert' : 'status'}
      className={cx('rounded-[14px] px-4 py-3 text-sm', tone === 'error' ? 'bg-late/12 text-late' : 'bg-line text-fill')}>
      {children}
    </div>
  );
}

export function ErrorCard({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <Card className="p-6 text-center">
      <div role="alert">
        <p className="font-medium">Не удалось загрузить</p>
        <p className="mt-1 text-sm text-muted">{errorText(error)}</p>
      </div>
      {retry && <Button kind="plain" className="mt-4" onClick={retry}>Повторить</Button>}
    </Card>
  );
}

export function Loaded<T>({ query, heights, children }: { query: UseQueryResult<T>; heights: number[]; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) return <ErrorCard error={query.error} retry={() => void query.refetch()} />;
  return <Skeleton heights={heights} />;
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1.5 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

export function Key({ children }: { children: ReactNode }) {
  return <span className="font-mono text-[13px] text-muted">{children}</span>;
}
