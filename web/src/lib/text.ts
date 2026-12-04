/** Разбор текста описаний: ссылки и ключи задач, а также построчное сравнение как в git. */

export type Token = { type: 'text' | 'url' | 'key'; value: string };

const PATTERN = /(https?:\/\/[^\s<>"'«»]+)|(?<![\w-])([A-Z][A-Z0-9_]*-\d+)(?![\w-])/g;

/** Отрезает от ссылки знаки препинания в конце предложения, кроме закрывающей скобки пары. */
function trimUrl(url: string): [string, string] {
  let end = url.length;
  while (end > 0) {
    const ch = url[end - 1]!;
    if (/[.,;:!?]/.test(ch)) { end -= 1; continue; }
    if (ch === ')' && (url.slice(0, end).match(/\(/g)?.length ?? 0) < (url.slice(0, end).match(/\)/g)?.length ?? 0)) { end -= 1; continue; }
    break;
  }
  return [url.slice(0, end), url.slice(end)];
}

export function tokenize(line: string): Token[] {
  const tokens: Token[] = [];
  let last = 0;
  const push = (type: Token['type'], value: string) => {
    if (!value) return;
    const prev = tokens[tokens.length - 1];
    if (type === 'text' && prev?.type === 'text') prev.value += value;
    else tokens.push({ type, value });
  };
  for (const m of line.matchAll(PATTERN)) {
    push('text', line.slice(last, m.index));
    if (m[1]) {
      const [url, rest] = trimUrl(m[1]);
      push('url', url);
      push('text', rest);
    } else {
      push('key', m[2]!);
    }
    last = m.index! + m[0].length;
  }
  push('text', line.slice(last));
  return tokens;
}

/** Строка описания: пункт списка, подзаголовок («Критерии приёмки:») или обычный текст. */
export type Block = { kind: 'p' | 'li' | 'ol' | 'h' | 'gap'; marker?: string; text: string };

export function blocks(text: string): Block[] {
  return text.replace(/\r\n?/g, '\n').split('\n').map((raw): Block => {
    const line = raw.trimEnd();
    if (!line.trim()) return { kind: 'gap', text: '' };
    const bullet = line.match(/^\s*[-*•—]\s+(.*)$/);
    if (bullet) return { kind: 'li', text: bullet[1]! };
    const numbered = line.match(/^\s*(\d{1,3}[.)])\s+(.*)$/);
    if (numbered) return { kind: 'ol', marker: numbered[1]!, text: numbered[2]! };
    if (line.length <= 60 && line.endsWith(':') && !/https?:/.test(line)) return { kind: 'h', text: line.slice(0, -1) };
    return { kind: 'p', text: line };
  });
}

// --- сравнение --------------------------------------------------------------

export type Part = { kind: 'same' | 'add' | 'del'; text: string };
export type DiffLine = { kind: 'same' | 'add' | 'del'; text: string; parts?: Part[]; old?: number; new?: number };

/** Наибольшая общая подпоследовательность; на входе — строки или слова. */
function lcs<T>(a: T[], b: T[]): Part[] {
  const n = a.length, m = b.length;
  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    dp[i]![j] = a[i] === b[j] ? dp[i + 1]![j + 1]! + 1 : Math.max(dp[i + 1]![j]!, dp[i]![j + 1]!);
  }
  const out: Part[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ kind: 'same', text: String(a[i]) }); i++; j++; }
    else if (dp[i + 1]![j]! >= dp[i]![j + 1]!) out.push({ kind: 'del', text: String(a[i++]) });
    else out.push({ kind: 'add', text: String(b[j++]) });
  }
  while (i < n) out.push({ kind: 'del', text: String(a[i++]) });
  while (j < m) out.push({ kind: 'add', text: String(b[j++]) });
  return out;
}

const words = (s: string) => s.split(/(\s+)/).filter(Boolean);

/** Пословное сравнение пары строк: для удалённой строки — same+del, для добавленной — same+add. */
function wordParts(before: string, after: string): [Part[], Part[]] {
  const parts = lcs(words(before), words(after));
  return [parts.filter((p) => p.kind !== 'add'), parts.filter((p) => p.kind !== 'del')];
}

export function diffLines(before: string, after: string): DiffLine[] {
  const a = before.replace(/\r\n?/g, '\n').split('\n');
  const b = after.replace(/\r\n?/g, '\n').split('\n');
  const raw = lcs(a, b);
  const out: DiffLine[] = [];
  let oldNo = 1, newNo = 1;
  for (let k = 0; k < raw.length;) {
    if (raw[k]!.kind === 'same') { out.push({ kind: 'same', text: raw[k]!.text, old: oldNo++, new: newNo++ }); k++; continue; }
    const dels: string[] = [], adds: string[] = [];
    while (k < raw.length && raw[k]!.kind !== 'same') {
      (raw[k]!.kind === 'del' ? dels : adds).push(raw[k]!.text);
      k++;
    }
    // Изменённые строки сравниваем по словам попарно, остальное — целиком.
    const pairs = Math.min(dels.length, adds.length);
    const delParts: (Part[] | undefined)[] = [], addParts: (Part[] | undefined)[] = [];
    for (let p = 0; p < pairs; p++) [delParts[p], addParts[p]] = wordParts(dels[p]!, adds[p]!);
    dels.forEach((text, p) => out.push({ kind: 'del', text, parts: delParts[p], old: oldNo++ }));
    adds.forEach((text, p) => out.push({ kind: 'add', text, parts: addParts[p], new: newNo++ }));
  }
  return out;
}

/** Схлопывает неизменённые участки, оставляя по `context` строк вокруг правок. */
export type Hunk = { type: 'lines'; lines: DiffLine[] } | { type: 'skip'; count: number };

export function hunks(lines: DiffLine[], context = 2): Hunk[] {
  const keep = lines.map(() => false);
  lines.forEach((l, i) => {
    if (l.kind === 'same') return;
    for (let j = Math.max(0, i - context); j <= Math.min(lines.length - 1, i + context); j++) keep[j] = true;
  });
  const out: Hunk[] = [];
  lines.forEach((l, i) => {
    const last = out[out.length - 1];
    if (keep[i]) {
      if (last?.type === 'lines') last.lines.push(l); else out.push({ type: 'lines', lines: [l] });
    } else if (last?.type === 'skip') last.count += 1;
    else out.push({ type: 'skip', count: 1 });
  });
  return out;
}

export const diffStats = (lines: DiffLine[]) => ({
  added: lines.filter((l) => l.kind === 'add').length,
  removed: lines.filter((l) => l.kind === 'del').length,
});

/** Код системы по ключу релиза: UVZ-12345 → UVZ, KALITA-88 → KALITA. */
export const systemOf = (release: string) => release.match(/^(.+?)-\d+$/)?.[1] ?? release.split('-')[0] ?? release;
