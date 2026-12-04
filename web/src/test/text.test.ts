import { describe, expect, it } from 'vitest';
import { blocks, diffLines, hunks, systemOf, tokenize } from '../lib/text';

describe('tokenize', () => {
  it('finds links without trailing punctuation and task keys', () => {
    expect(tokenize('См. https://wiki.local/a(b). Связано с DEMO-12, UVZ_2-7.')).toEqual([
      { type: 'text', value: 'См. ' }, { type: 'url', value: 'https://wiki.local/a(b)' }, { type: 'text', value: '. Связано с ' },
      { type: 'key', value: 'DEMO-12' }, { type: 'text', value: ', ' }, { type: 'key', value: 'UVZ_2-7' }, { type: 'text', value: '.' },
    ]);
    expect(tokenize('версия 2026-12 и abc-1')).toEqual([{ type: 'text', value: 'версия 2026-12 и abc-1' }]);
  });
});

describe('blocks', () => {
  it('recognises headings, bullets and numbered lines', () => {
    expect(blocks('Критерии приёмки:\n- один\n2) два\n\nтекст').map((b) => b.kind)).toEqual(['h', 'li', 'ol', 'gap', 'p']);
  });
});

describe('diffLines', () => {
  it('marks added, removed and word-level changes', () => {
    const lines = diffLines('a\nдоступ у роли X\nc', 'a\nдоступ у роли Y\nc\nd');
    expect(lines.map((l) => l.kind)).toEqual(['same', 'del', 'add', 'same', 'add']);
    expect(lines[1]!.parts!.filter((p) => p.kind === 'del').map((p) => p.text)).toEqual(['X']);
    expect(lines[2]!.parts!.filter((p) => p.kind === 'add').map((p) => p.text)).toEqual(['Y']);
  });
  it('folds unchanged lines', () => {
    const before = Array.from({ length: 20 }, (_, i) => `l${i}`).join('\n');
    const h = hunks(diffLines(before, before.replace('l10', 'X')), 2);
    expect(h.map((x) => x.type)).toEqual(['skip', 'lines', 'skip']);
    expect(h[0]).toEqual({ type: 'skip', count: 8 });
  });
});

it('systemOf', () => {
  expect(['UVZ-12345', 'KALITA-88', 'AB-CD-7', 'RELEASE'].map(systemOf)).toEqual(['UVZ', 'KALITA', 'AB-CD', 'RELEASE']);
});
