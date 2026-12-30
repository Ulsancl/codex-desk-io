import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname, parse } from 'node:path';

const names = ['jarvis-io'];

function fixture(t) {
  const temp = fs.mkdtempSync(join(fs.realpathSync(tmpdir()), 'jarvis-io 한글 '));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 }));
  const script = join(temp, 'install.mjs');
  const source = join(temp, 'skills');
  const home = join(temp, 'test home');
  const dest = join(home, 'skills');
  const backups = join(home, '.jarvis-io-backups');
  fs.copyFileSync(new URL('../install.mjs', import.meta.url), script);
  for (const name of names) {
    fs.mkdirSync(join(source, name, 'references'), { recursive: true });
    fs.writeFileSync(join(source, name, 'SKILL.md'), name);
    fs.writeFileSync(join(source, name, 'references', '문서.txt'), '한국어');
  }
  function run(args = [], expected = 0, simulate = '') {
    const nodeArgs = simulate ? ['--input-type=module', '-e', `
      import fs from 'node:fs';
      import { syncBuiltinESMExports } from 'node:module';
      const rename = fs.renameSync;
      let moved = 0;
      fs.renameSync = (...paths) => {
        if (++moved === 2) { ${simulate} }
        rename(...paths);
      };
      syncBuiltinESMExports();
      await import('./install.mjs');
    `] : [];
    const result = spawnSync(process.execPath, [...nodeArgs, script, ...args], {
      cwd: temp, encoding: 'utf8', windowsHide: true, timeout: 15000,
      env: { ...process.env, CODEX_HOME: home, NODE_OPTIONS: '' },
    });
    if (result.error) throw result.error;
    assert.equal(result.status, expected, result.stdout + result.stderr);
    return result.stdout + result.stderr;
  }
  return { temp, home, dest, source, backups, run };
}

function backupOf(output) {
  const match = /^Backup: (.+)$/m.exec(output);
  assert.ok(match, output);
  return match[1];
}

test('read-only checks, first install, idempotence and undo', t => {
  const { run, home, dest, backups } = fixture(t);
  run(['--check'], 1);
  run(['--dry-run']);
  assert.ok(!fs.existsSync(home));
  const backup = backupOf(run());
  assert.equal(dirname(backup), backups);
  assert.deepEqual(fs.readdirSync(dest).sort(), names);
  assert.equal(fs.readFileSync(join(dest, 'jarvis-io', 'references', '문서.txt'), 'utf8'), '한국어');
  run(['--check']);
  assert.match(run(), /unchanged/);
  run(['--upgrade']);
  assert.equal(fs.readdirSync(backups).length, 1);
  run(['--restore', backup]);
  assert.deepEqual(fs.readdirSync(dest), []);
  run(['--restore', backup]);
});

test('a brief directory lock retries the same validated move only', t => {
  const {run,source,dest}=fixture(t);
  run();
  fs.writeFileSync(join(source,'jarvis-io','SKILL.md'),'version two');
  const output=run(['--upgrade'],0,"throw Object.assign(new Error('busy'),{code:'EBUSY'});");
  assert.equal(fs.readFileSync(join(dest,'jarvis-io','SKILL.md'),'utf8'),'version two');
  run(['--restore',backupOf(output)]);
  assert.equal(fs.readFileSync(join(dest,'jarvis-io','SKILL.md'),'utf8'),'jarvis-io');
});

test('content changed during a lock is not silently installed', t => {
  const {run,source,dest}=fixture(t);
  run();
  fs.writeFileSync(join(source,'jarvis-io','SKILL.md'),'version two');
  const output=run(['--upgrade'],2,
    "fs.writeFileSync(paths[0]+'/SKILL.md','changed');throw Object.assign(new Error('busy'),{code:'EBUSY'});");
  assert.match(output,/Path changed/);
  assert.equal(fs.readFileSync(join(dest,'jarvis-io','SKILL.md'),'utf8'),'jarvis-io');
});

test('an access denial is not retried as a lock', t => {
  const {run,source,dest}=fixture(t);
  run();
  fs.writeFileSync(join(source,'jarvis-io','SKILL.md'),'version two');
  assert.match(run(['--upgrade'],2,"throw Object.assign(new Error('denied'),{code:'EACCES'});"),/denied/);
  assert.equal(fs.readFileSync(join(dest,'jarvis-io','SKILL.md'),'utf8'),'jarvis-io');
});

test('explicit destination, collision preflight, verified upgrade, and restore', t => {
  const { run, home, temp } = fixture(t);
  const dest = join(temp, '스킬 폴더');
  const args = ['--dest', dest];
  const old = join(dest, 'jarvis-io', 'SKILL.md');
  fs.mkdirSync(dirname(old), { recursive: true });
  fs.writeFileSync(old, 'user version');
  fs.writeFileSync(join(dest, 'unrelated'), 'keep');
  assert.match(run(args, 2), /--upgrade/);
  run([...args, '--dry-run', '--upgrade']);
  assert.deepEqual(fs.readdirSync(dest).sort(), ['jarvis-io','unrelated']);
  const backup = backupOf(run([...args, '--upgrade']));
  assert.equal(fs.readFileSync(join(backup, 'previous', 'jarvis-io', 'SKILL.md'), 'utf8'), 'user version');
  assert.equal(fs.readFileSync(old, 'utf8'), 'jarvis-io');
  run([...args, '--restore', backup, '--check'], 1);
  run([...args, '--restore', backup]);
  assert.equal(fs.readFileSync(old, 'utf8'), 'user version');
  assert.equal(fs.readFileSync(join(dest, 'unrelated'), 'utf8'), 'keep');
  assert.ok(!fs.existsSync(home));
});

test('restore refuses later edits, backup corruption and path traversal', t => {
  const { run, dest, source } = fixture(t);
  run();
  const installed = join(dest, 'jarvis-io', 'SKILL.md');
  fs.writeFileSync(join(source, 'jarvis-io', 'SKILL.md'), 'new');
  const backup = backupOf(run(['--upgrade']));
  fs.writeFileSync(installed, 'local edit');
  assert.match(run(['--restore', backup], 2), /Edited/);
  assert.equal(fs.readFileSync(installed, 'utf8'), 'local edit');
  fs.writeFileSync(installed, 'new');
  fs.writeFileSync(join(backup, 'previous', 'jarvis-io', 'SKILL.md'), 'different');
  assert.match(run(['--restore', backup], 2), /modified backup/);
  const manifest = join(backup, 'manifest.json');
  const data = JSON.parse(fs.readFileSync(manifest));
  data.changes[0].name = '../unrelated';
  fs.writeFileSync(manifest, JSON.stringify(data));
  assert.match(run(['--restore', backup], 2), /Invalid backup/);
  assert.equal(fs.readFileSync(installed, 'utf8'), 'new');
});

test('unsafe paths, incomplete source, and bad options fail without writing', t => {
  const { run, home, source, dest, backups } = fixture(t);
  for (const dir of ['', source, join(source, 'jarvis-io', 'nested'), parse(source).root,
    join(dest, 'nested'), join(backups, 'nested')]) {
    run(['--dest', dir], 2);
  }
  run(['--upgrade', '--restore', source], 2);
  run(['--check', '--dry-run'], 2);
  run(['--unknown'], 2);
  fs.unlinkSync(join(source, 'jarvis-io', 'SKILL.md'));
  assert.match(run([], 2), /Missing SKILL.md/);
  assert.ok(!fs.existsSync(home));
});

test('upgrade leaves unrelated directories and file collisions untouched', t => {
  const { run, dest, temp } = fixture(t);
  const folder = join(dest, 'jarvis-io');
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(join(folder, 'keep.txt'), 'user document');
  assert.match(run(['--upgrade'], 2), /without SKILL.md/);
  const conflict=join(temp,'other');
  fs.mkdirSync(conflict);
  fs.writeFileSync(join(conflict, 'jarvis-io'), 'existing file');
  assert.match(run(['--upgrade','--dest',conflict], 2), /Expected real directory/);
  assert.equal(fs.readFileSync(join(folder, 'keep.txt'), 'utf8'), 'user document');
  assert.equal(fs.readFileSync(join(conflict, 'jarvis-io'), 'utf8'), 'existing file');
  assert.ok(!fs.existsSync(join(dest, 'web-io')));
});

test('refuses junctions or symlinks in input, destination ancestors and existing skills', t => {
  const { run, home, temp, source, dest } = fixture(t);
  const target = join(temp, 'other directory');
  fs.mkdirSync(target);
  function link(file) {
    fs.symlinkSync(target, file, process.platform === 'win32' ? 'junction' : 'dir');
  }
  link(home);
  run(['--upgrade'], 2);
  fs.unlinkSync(home);
  const nested = join(source, 'jarvis-io', 'link');
  link(nested);
  run([], 2);
  fs.unlinkSync(nested);
  fs.mkdirSync(dest, { recursive: true });
  link(join(dest, 'jarvis-io'));
  run(['--upgrade'], 2);
  assert.deepEqual(fs.readdirSync(dest), ['jarvis-io']);
  assert.deepEqual(fs.readdirSync(target), []);
});

test('move failure rolls back and an interrupted run is recoverable', t => {
  const { run, dest, source } = fixture(t);
  run();
  for (const name of names) fs.writeFileSync(join(source, name, 'SKILL.md'), 'new');
  assert.match(run(['--upgrade'], 2, 'throw new Error("simulated failure");'), /simulated failure/);
  function verifyOriginals() {
    for (const name of names) assert.equal(fs.readFileSync(join(dest, name, 'SKILL.md'), 'utf8'), name);
  }
  verifyOriginals();
  const backup = backupOf(run(['--upgrade'], 9, 'process.exit(9);'));
  assert.ok(!fs.existsSync(join(dest, 'jarvis-io')));
  run(['--restore', backup]);
  verifyOriginals();
});
