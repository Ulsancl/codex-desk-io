import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { scanBytes, scanFile } from '../skills/jarvis-io/scripts/scan.mjs';

const fixture = fileURLToPath(new URL('../skills/jarvis-io/scripts/scan.mjs', import.meta.url));
const chunk = 256 * 1024;
// Independent feature probe: (module (func (drop (i8x16.splat (i32.const 0))))).
// A damaged embedded kernel must fail tests on a SIMD-capable runtime.
const available = typeof WebAssembly !== 'undefined' && WebAssembly.validate(Uint8Array.of(
  0, 97, 115, 109, 1, 0, 0, 0, 1, 4, 1, 96, 0, 0, 3, 2, 1, 0,
  10, 9, 1, 7, 0, 65, 0, 253, 15, 26, 11,
));

function check(data) {
  const lf = data.reduce((n, x) => n + Number(x === 10), 0);
  const lines = lf + Number(data.length > 0 && data.at(-1) !== 10);
  for (const backend of available ? ['wasm-simd', 'js', 'auto'] : ['js', 'auto']) {
    const found = scanBytes(data, { backend });
    assert.deepEqual([found.bytes, found.lf, found.lines], [data.length, lf, lines]);
    if (backend !== 'auto') assert.equal(found.backend, backend);
  }
}

test('UTF-8 byte count and final-line semantics', () => {
  for (const text of ['', '\n', '\n\n', '\r', 'a\rb', '한글🙂\r\n', 'A\nB', '\r\n\n끝']) {
    check(Buffer.from(text));
  }
  check(Uint8Array.of(0, 10, 255, 0, 10));
  assert.throws(() => scanBytes('text'), TypeError);
  assert.throws(() => scanBytes(Buffer.alloc(0), { backend: 'other' }), /backend/);
});

test('all SIMD remainders and unaligned views across staging boundaries', () => {
  const bytes = new Uint8Array(chunk + 139);
  for (let i = 0; i < bytes.length; i++) bytes[i] = (i * 73 + 123) & 255;
  bytes.fill(10, chunk - 23, chunk + 23);
  for (let i = 0; i < 128; i++) {
    check(bytes.subarray(3, 3 + i));
    check(bytes.subarray(3, 3 + chunk - 64 + i));
  }
  check(Buffer.alloc(chunk * 3 + 1, 10));
  check(Buffer.alloc(chunk * 3 + 1, 0));
});

test('auto switches after a sparse header without dropping the prefix', () => {
  const sparse = Buffer.alloc(65536, 97);
  for (let i = 4095; i < sparse.length; i += 4096) sparse[i] = 10;
  assert.equal(scanBytes(sparse).backend, 'buffer');
  check(sparse);
  const mixed = Buffer.concat([sparse, Buffer.alloc(chunk, 10), Buffer.from('end')]);
  check(mixed);
  assert.equal(scanBytes(mixed).backend, available ? 'wasm-simd' : 'js');
  check(Buffer.alloc(4096, 10));
});

test('file scan returns only counts and backend and respects byte limits', () => {
  const data = readFileSync(fixture);
  for (const backend of available ? ['js', 'wasm-simd'] : ['js']) {
    assert.deepEqual(scanFile(fixture, { backend, maxBytes: data.length }), scanBytes(data, { backend }));
  }
  assert.throws(() => scanFile(fixture, { maxBytes: data.length - 1 }), /exceeds/);
  assert.throws(() => scanFile(fixture, { maxBytes: -1 }), RangeError);
  assert.throws(() => scanFile(dirname(fixture)), /regular file/);
});

test('nonlocal paths and Windows special files rejected before I/O', () => {
  const paths = ['', null, 'file:///tmp/x', 'https://invalid.invalid/', '//invalid.invalid/x', '\\\\?\\C:\\x'];
  if (process.platform === 'win32') paths.push('NUL.txt', 'COM1', 'CONOUT$', fixture + ':ads');
  for (const path of paths) assert.throws(() => scanFile(path), /local file path/);
});

test('auto falls back if WebAssembly is unavailable', async () => {
  const original = globalThis.WebAssembly;
  try {
    globalThis.WebAssembly = undefined;
    const fallback = await import('../skills/jarvis-io/scripts/scan.mjs?unsupported');
    assert.deepEqual(fallback.scanBytes(Buffer.alloc(9000, 10)),
      { bytes: 9000, lf: 9000, lines: 9000, backend: 'js' });
    assert.throws(() => fallback.scanBytes(Buffer.alloc(9000), { backend: 'wasm-simd' }), /unavailable/);
  } finally {
    globalThis.WebAssembly = original;
  }
});
