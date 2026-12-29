// In-memory only. Includes the copy into Wasm and clearing of its staging area.
import assert from 'node:assert/strict';
import { performance } from 'node:perf_hooks';
import { scanBytes } from '../skills/jarvis-io/scripts/scan.mjs';

const bytes = 16 * 1024 ** 2;
const rounds = 9;
const methods = {
  js(data) {
    let lf = 0;
    for (let i = 0; i < data.length; i++) lf += data[i] === 10;
    return lf;
  },
  bufferIndexOf(data) {
    let lf = 0, i = -1;
    while ((i = data.indexOf(10, i + 1)) !== -1) lf++;
    return lf;
  },
  wasmSIMD: data => scanBytes(data, { backend: 'wasm-simd' }).lf,
  auto: data => scanBytes(data).lf,
};

function measure(pattern) {
  const data = Buffer.alloc(bytes, pattern);
  const expected = Math.floor(bytes / pattern.length);
  const names = Object.keys(methods);
  const timings = Object.fromEntries(names.map(name => [name, []]));
  for (let i = 0; i < rounds + 3; i++) {
    names.push(names.shift());
    for (const name of names) {
      const start = performance.now();
      const count = methods[name](data);
      const elapsed = performance.now() - start;
      assert.equal(count, expected);
      if (i >= 3) timings[name].push(elapsed);
    }
  }
  const medianMs = Object.fromEntries(names.map(name => [
    name, +timings[name].sort((a, b) => a - b)[(rounds - 1) / 2].toFixed(3),
  ]));
  return { bytesPerLine: pattern.length, lf: expected, autoBackend: scanBytes(data).backend, medianMs };
}

const rows = [80, 4096].map(size => {
  const row = Buffer.alloc(size, 65);
  row.write('테스트 record 0123456789');
  row.write('\r\n', size - 2);
  return measure(row);
});
console.log(JSON.stringify({ node: process.version, arch: process.arch, bytes, rounds, rows }, null, 2));
