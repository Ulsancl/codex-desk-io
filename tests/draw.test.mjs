import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { renderSvg } from '../skills/jarvis-io/scripts/draw.mjs';

const script = fileURLToPath(new URL('../skills/jarvis-io/scripts/draw.mjs', import.meta.url));
const example = fileURLToPath(new URL('../examples/drawing.json', import.meta.url));
const draw = (...shapes) => renderSvg({ width: 320, height: 200, shapes });
const label = { type: 'text', x: 10, y: 50, text: '한글' };

test('preserves shape order, zero values, Korean text and safe font settings', () => {
  const svg = draw(
    { type: 'ellipse', cx: 0, cy: 0, rx: 2, ry: 3, opacity: 0 },
    { type: 'rect', x: 10, y: 20, width: 300, height: 120, rx: 6, fill: '#fef', stroke: 'none' },
    { ...label, fontFamily: '맑은 고딕, sans-serif', fontWeight: 500, fontSize: 28, anchor: 'middle' });
  assert.match(svg, /<ellipse .*opacity="0"\/>\s*<rect .*rx="6".*\/>\s*<text .*font-family="맑은 고딕, sans-serif".*text-anchor="middle">한글<\/text>/);
});

test('escapes XML in every user text field and supports supplementary characters', () => {
  const text = '</text><script>"&\'</script>🌊';
  const svg = renderSvg({ width: 30, height: 20, title: text, description: text, shapes: [{ ...label, text }] });
  assert.equal(svg.split('&lt;/text&gt;&lt;script&gt;&quot;&amp;&apos;&lt;/script&gt;🌊').length, 4);
  assert.doesNotMatch(svg, /<script/);
  for (const value of ['\u0000', '\uD800', '\uFFFF', null, {}]) assert.throws(() => draw({ ...label, text: value }));
});

test('only accepts known shapes, fields and values', () => {
  const bad = [
    { type: 'constructor' }, { type: ['text'] }, { type: 'image', href: 'outside' },
    { ...label, onclick: 'alert(1)' }, { ...label, style: 'fill:red' }, { ...label, stroke: 'url(#id)' },
    { ...label, fill: '#fff" onload="go()' }, { ...label, fontFamily: 'url(unsafe)' },
    { ...label, x: '0' }, { ...label, y: Infinity }, { ...label, anchor: 'right' }, { ...label, opacity: 2 },
    { type: 'circle', cx: 0, cy: 0, r: -2 }, { type: 'circle', r: 1 },
    { type: 'polyline', points: [[0, 1], [2]] }, { type: 'polygon', points: [[0, 1], [1, 2]] },
    JSON.parse('{"type":"text","x":0,"y":1,"text":"a","__proto__":{}}')
  ];
  for (const item of bad) assert.throws(() => draw(item));
  for (const width of [0, -1, 32769, '10']) assert.throws(() => renderSvg({ width, height: 2, shapes: [] }));
  assert.throws(() => renderSvg({ width: 320, height: 200, shapes: [], style: 'unsafe' }));
  assert.throws(() => renderSvg({ width: 320, height: 200, shapes: Array(10001).fill(label) }));
});

test('validates path commands, numbers, separators, arc flags and trailing content', () => {
  const path = d => draw({ type: 'path', d });
  assert.match(path('M.5-.3 l1e-2,4 6 7 A8 5 0 1 0 5 6z'), /<path/);
  for (const d of ['L1 2', 'M 1', 'M0,,0', 'M,0 0', 'M0 0 C0 1', 'M0 0A3 4 0 2 0 0 0',
    'M1e555 1', 'M0 0z 10', 'M0 0" onload="bad', 'M0 0 <script>', 'M0 0 ;', 'M0 0,']) assert.throws(() => path(d));
});

test('CLI creates the illustration, handles BOM, refuses overwrites and leaves no output for invalid plans', t => {
  const cwd = mkdtempSync(join(tmpdir(), 'desk-draw-'));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const run = (...args) => {
    const result = spawnSync(process.execPath, [script, ...args], { cwd, encoding: 'utf8' });
    assert.ifError(result.error);
    return result;
  };
  const result = run('create', example, '작품.svg');
  assert.equal(result.status, 0, result.stderr);
  const output = join(cwd, '작품.svg');
  const svg = readFileSync(output, 'utf8');
  assert.equal(svg, renderSvg(JSON.parse(readFileSync(example, 'utf8'))));
  assert.match(svg, /<title>물빛의 아침<\/title>/);
  assert.match(svg, /viewBox="0 0 1200 800"/);
  writeFileSync(join(cwd, 'test.json'), '\uFEFF{"width":1,"height":2,"shapes":[]}');
  assert.equal(run('create', 'test.json', '작품.svg').status, 1);
  assert.equal(readFileSync(output, 'utf8'), svg);
  assert.equal(run('create', 'test.json', 'test.svg').status, 0);
  assert.equal(run('create', 'test.json', 'test.html').status, 1);
  assert.equal(existsSync(join(cwd, 'test.html')), false);
  for (const content of ['{"unfinished":', '{"width":1,"height":2,"shapes":[{"type":"script"}]}']) {
    writeFileSync(join(cwd, 'test.json'), content);
    assert.equal(run('create', 'test.json', 'bad.svg').status, 1);
    assert.equal(existsSync(join(cwd, 'bad.svg')), false);
  }
});
