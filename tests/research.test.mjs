import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { searchSources } from '../skills/jarvis-io/web/scripts/research.mjs';

const cli = fileURLToPath(new URL('../skills/jarvis-io/web/scripts/research.mjs', import.meta.url));
const rows = text => [{ id: 's1', text }];
const results = (text, phrases, backend) => searchSources(rows(text), phrases, { backend })[0];
const verify = (text, phrases) => {
  const expected = phrases.map(q => {
    const hits = [];
    for (let i = 0; i <= text.length - q.length && hits.length < 2; i++) {
      if (text.startsWith(q, i)) hits.push({ offset: i, line: text.slice(0, i).split('\n').length });
    }
    return { status: ['missing','unique','multiple'][hits.length], hits };
  });
  for (const backend of ['js', 'wasm-simd']) {
    assert.deepEqual(results(text, phrases, backend), { id: 's1', backend, matches: expected });
  }
};

test('source order, exact Unicode, overlap and CRLF lines', () => {
  const sources = [{ id: 'b', text: '😀\r\n예산안\n예산안' }, { id: 'a', text: '예산안' }];
  assert.deepEqual(searchSources(sources, ['예산안'], { backend: 'wasm-simd' }), [
    { id: 'b', backend: 'wasm-simd', matches: [{ status: 'multiple',
      hits: [{ offset: 4, line: 2 }, { offset: 8, line: 3 }] }] },
    { id: 'a', backend: 'wasm-simd', matches: [{ status: 'unique', hits: [{ offset: 0, line: 1 }] }] },
  ]);
  verify('\n\n\r가가가 호\r\nhello 𝄞 e\u0301 $[x].* 가\u0000나',
    ['가가', '호', '호', 'HELLO', '𝄞', 'é', 'e\u0301', '$[x].*', '가\u0000나', '\u1100\u1161']);
  verify('', ['z']);
});

test('every lane, tail, literal length and false candidate near EOF', () => {
  for (let prefix = 0; prefix < 65; ++prefix) {
    for (const size of [1, 2, 3, 7, 8, 9, 15, 16, 17, 32, 255, 256]) {
      const q = '가'.repeat(size);
      verify('\n'.repeat(prefix) + '가나가' + q, [q, q.slice(1) + '나', '가다가', '나']);
    }
  }
});

test('deterministic differential fuzz includes surrogate halves, combining characters and NULs', () => {
  const alphabet = '\n\r\n가👍🏻abcabc\u0301[\u0000]𐐀';
  let state = 104729;
  const next = n => ((state = (Math.imul(state, 1664525) + 1013904223) >>> 0) % n);
  for (let i = 0; i < 300; ++i) {
    const text = Array.from({ length: 1 + next(768) }, () => alphabet[next(alphabet.length)]).join('');
    const phrases = Array.from({ length: 9 }, () => {
      const p = next(text.length);
      return text.slice(p, p + next(32) + 1).split(/[\r\n]/)[0] || '없음';
    });
    verify(text, phrases);
  }
});

test('last byte of full-size source and longest literal, then reuse scratch for short sources', () => {
  const q = '한'.repeat(255) + '글';
  const text = '\n'.repeat(2 ** 20 - 256) + q;
  assert.deepEqual(results(text, [q], 'auto'), { id: 's1', backend: 'wasm-simd',
    matches: [{ status: 'unique', hits: [{ offset: 1048320, line: 1048321 }] }] });
  verify('한', [q, '한', '글']);
  assert.equal(results('가'.repeat(32768), ['가가'], 'auto').backend, 'js');
  assert.equal(results('기사', ['기사'], 'auto').backend, 'js');
});

test('reject malformed or oversized input, ambiguous ids and newlines', () => {
  for (const bad of [undefined, [], [null], [' '], ['X\nX'], ['X\r'], ['x'.repeat(257)],
    new Array(1), Array(65).fill('x')]) assert.throws(() => searchSources(rows('ok'), bad));
  for (const bad of [[], [null], rows(1), [...rows('x'), ...rows('y')], [{id:'https://x',text:'x'}],
    rows('a'.repeat(2 ** 20 + 1)), Array.from({length: 9}, (_, i) => ({id:String(i),text:'a'.repeat(2 ** 20)}))])
    assert.throws(() => searchSources(bad, ['x']));
  assert.throws(() => results('a', ['a'], 'other'));
});

test('CLI accepts BOM JSON, emits only labels and positions, keeps malformed input private', () => {
  const run = input => spawnSync(process.execPath, [cli], { input, encoding: 'utf8', windowsHide: true, timeout: 10000 });
  const sources = rows('example 공개 단어');
  const result = run('\uFEFF' + JSON.stringify({ sources, phrases: ['공개'] }));
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(JSON.parse(result.stdout), searchSources(sources, ['공개']));
  assert.doesNotMatch(result.stdout, /example|공개/);
  for (const bad of ['example', Buffer.from([255])]) {
    const failure = run(bad);
    assert.equal(failure.status, 1);
    assert.equal(failure.stdout, '');
    assert.match(failure.stderr, /Expected valid UTF-8 JSON/);
    assert.doesNotMatch(failure.stderr, /example/);
  }
});

test('auto falls back when SIMD is unavailable, explicitly requested SIMD fails', async () => {
  const { searchSources: isolated } = await import('../skills/jarvis-io/web/scripts/research.mjs?no-simd');
  const saved = globalThis.WebAssembly;
  try {
    globalThis.WebAssembly = undefined;
    const pages = rows('본문'.repeat(10000));
    assert.equal(isolated(pages, ['검색'])[0].backend, 'js');
    assert.throws(() => isolated(pages, ['검색'], { backend: 'wasm-simd' }), /unavailable/);
  } finally {
    globalThis.WebAssembly = saved;
  }
});
