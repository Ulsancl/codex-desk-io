import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('../skills/jarvis-io/scripts/text.mjs', import.meta.url));

function temp(t) {
  const root = realpathSync(tmpdir());
  const cwd = mkdtempSync(join(root, 'desk-text-'));
  t.after(() => {
    assert.equal(dirname(realpathSync(cwd)), root);
    rmSync(cwd, { recursive: true });
  });
  const path = name => join(cwd, name);
  function run(...args) {
    const result = spawnSync(process.execPath, [script, ...args], { cwd, encoding: 'utf8', timeout: 10000 });
    if (result.error) throw result.error;
    assert.equal(result.signal, null);
    return result;
  }
  function ok(...args) {
    const r = run(...args);
    assert.equal(r.status, 0, r.stderr);
    return r.stdout;
  }
  function fail(...args) {
    const r = run(...args);
    assert.equal(r.status, 1);
    assert.equal(r.stdout, '');
    assert.ok(r.stderr);
    return r.stderr;
  }
  return {
    path, ok, fail,
    put: (name, data) => writeFileSync(path(name), data),
    get: name => readFileSync(path(name), 'utf8'),
    plan: value => writeFileSync(path('plan.json'), '\uFEFF' + JSON.stringify(value)),
  };
}

test('create preserves exact UTF-8 bytes and refuses a second write', t => {
  const { ok, fail, plan, get } = temp(t);
  const text = '한글\t🙂\r\n끝';
  plan({ text, bom: true });
  assert.deepEqual(JSON.parse(ok('create', 'plan.json', '새 파일.txt')), { bytes: Buffer.byteLength(text) + 3 });
  plan({ text: 'changed' });
  assert.match(fail('create', 'plan.json', '새 파일.txt'), /EEXIST/);
  assert.equal(get('새 파일.txt'), '\uFEFF' + text);
  plan({ text: '' });
  ok('create', 'plan.json', 'empty');
  assert.equal(get('empty'), '');
});

test('read stops before malformed tail and preserves empty lines and BOM', t => {
  const { put, ok, fail } = temp(t);
  put('input', Buffer.concat([Buffer.from('\uFEFF첫 줄\r\n\n셋\n'), Buffer.from([0xfe])]));
  assert.equal(ok('read', 'input', '1:1'), '\uFEFF첫 줄\r\n');
  assert.equal(ok('read', 'input', '2:3'), '\n셋\n');
  fail('read', 'input', '4:4');
  for (const range of ['0:2', '3:2', '1:2:3', '1:9007199254740992']) fail('read', 'input', range);
});

test('read streams through block boundaries inside UTF-8 and CRLF', t => {
  const { put, ok } = temp(t);
  const padding = 'x'.repeat(256 * 1024 - 1);
  for (const suffix of ['💡', '한', '\r']) {
    put('input', padding + suffix + '\n둘째\r\n마지막');
    assert.equal(ok('read', 'input', '1:1'), padding + suffix + '\n');
    assert.equal(ok('read', 'input', '2:9'), '둘째\r\n마지막');
    assert.equal(ok('read', 'input', '4:9'), '');
  }
});

const rule = (from, to = '', expected = 1) => ({ from, to, expected });
test('patch matches literals once in the original, protects BOM and never overwrites', t => {
  const { put, plan, ok, fail, get } = temp(t);
  const key = '[]^$\\|{}().*+?';
  const input = '\uFEFF' + key + '\r\n한글 한글 🙂\r\nB';
  put('input', input);
  plan({ replacements: [rule(key, '한글'), rule('한글', '$&', 2), rule('🙂', 'B'), rule('B')] });
  ok('patch', 'input', 'plan.json', 'out');
  assert.equal(get('out'), '\uFEFF한글\r\n$& $& B\r\n');
  assert.match(fail('patch', 'input', 'plan.json', 'input'), /EEXIST/);
  assert.equal(get('input'), input);
});

test('reject ambiguous, overlapping, wrong-count and malformed plans before writing', t => {
  const { put, plan, path, fail } = temp(t);
  put('input', 'ababa\r\n');
  for (const replacements of [
    [rule('aba', 'x', 2)], [rule('ab'), rule('ba')], [rule('a'), rule('ab')],
    [rule('ab'), rule('ab')], [rule('ab')], [rule('ab', '', 3)], [rule('a', '', 0)],
    [rule('')], [rule('\n')], [rule('x')], [{ from: 'x', to: 'y' }], [],
  ]) {
    plan({ replacements });
    fail('patch', 'input', 'plan.json', 'out');
    assert.ok(!existsSync(path('out')));
  }
});

test('reject malformed input, invalid Unicode, controls and unknown fields', t => {
  const { put, plan, path, fail } = temp(t);
  for (const value of [{ text: '\udfff' }, { text: 'a\r' }, { text: '\0' }, { text: '\x1b' },
    { text: '\u202e' }, { text: 'ok', overwrite: true }, { text: 'ok', bom: 'true' }]) {
    plan(value);
    fail('create', 'plan.json', 'out');
  }
  put('plan.json', '{"text":"sensitive",}');
  assert.doesNotMatch(fail('create', 'plan.json', 'out'), /sensitive/);
  plan({ replacements: [rule('x')] });
  put('bad', Buffer.from([120, 0xe2, 0x80]));
  fail('patch', 'bad', 'plan.json', 'out');
  assert.ok(!existsSync(path('out')));
});

test('refuse UNC, URL, stream and junction paths', t => {
  const { plan, fail, path } = temp(t);
  plan({ text: 'ok' });
  for (const p of ['//invalid.local/share', '\\\\invalid.local\\share', 'file:///tmp/output', 'out:stream']) {
    assert.match(fail('create', 'plan.json', p), /local path/);
  }
  symlinkSync(path('.'), path('linked'), process.platform === 'win32' ? 'junction' : 'dir');
  assert.match(fail('create', 'plan.json', join('linked', 'out')), /links/);
  assert.ok(!existsSync(path('out')));
});
