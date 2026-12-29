#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { homedir } from 'node:os';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const names = ['desk-io', 'win-io', 'web-io'];
const source = fileURLToPath(new URL('./skills/', import.meta.url));
const usage = `node install.mjs [--dest <skills directory>] [--check | --dry-run]
                 [--upgrade | --restore <backup directory>]
Copies three local skills to CODEX_HOME/skills (default ~/.codex/skills).
  --check    Read only. Exit 0 if current, 1 if changes needed, 2 on error.
  --dry-run  Preview changes without writing files.
  --upgrade  Back up and replace different existing skills.
  --restore  Undo a run using its backup and the same destination.
             Refuses to overwrite subsequent edits. Repeat after interruption.`;

function requireSafe(condition, message) {
  if (!condition) throw new Error(message);
}

const stat = file => fs.lstatSync(file, { throwIfNoEntry: false });

// Check each ancestor before entering it. OneDrive placeholders can be ordinary
// directories with a reparse point. Node distinguishes these from junctions.
function directory(dir) {
  const parent = path.dirname(dir);
  if (parent !== dir && !directory(parent)) return false;
  const info = stat(dir);
  if (!info) return false;
  requireSafe(info.isDirectory() && !info.isSymbolicLink(), `Expected real directory: ${dir}`);
  return true;
}

function safePath(value) {
  requireSafe(value?.trim(), 'Expected a nonempty path.');
  const dir = path.resolve(value);
  requireSafe(dir !== path.parse(dir).root, 'Refusing a filesystem root.');
  if (process.platform === 'win32') {
    requireSafe(/^[a-z]:\\/i.test(dir) && !/:|[. ](?:\\|$)/.test(dir.slice(2)),
      'Use a local drive path without aliases or alternate streams.');
  }
  directory(dir);
  return dir;
}

function contains(a, b) {
  const rel = path.relative(a, b);
  return !path.isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + path.sep);
}

// A null digest means absent. Hash names, empty directories and file bytes.
function digest(dir) {
  if (!directory(dir)) return null;
  const hash = createHash('sha256');
  function visit(sub) {
    for (const name of fs.readdirSync(path.join(dir, sub)).sort()) {
      const rel = path.join(sub, name);
      const file = path.join(dir, rel);
      const info = fs.lstatSync(file);
      requireSafe(!info.isSymbolicLink() && (info.isFile() || info.isDirectory()),
        `Unsupported link or special file: ${file}`);
      const value = info.isDirectory() ? null : createHash('sha256').update(fs.readFileSync(file)).digest('hex');
      hash.update(JSON.stringify([rel, value]));
      if (info.isDirectory()) visit(rel);
    }
  }
  visit('');
  return hash.digest('hex');
}

function readBackup(backup, root, dest) {
  requireSafe(path.dirname(backup) === root, `Expected a backup inside ${root}`);
  const file = path.join(backup, 'manifest.json');
  requireSafe(stat(file)?.isFile(), 'Backup manifest missing or unsafe.');
  const data = JSON.parse(fs.readFileSync(file, 'utf8'));
  requireSafe(data.version === 1 && data.dest === dest && Array.isArray(data.changes)
    && data.changes.length > 0, 'Invalid backup or destination mismatch.');
  const records = new Map();
  for (const entry of data.changes) {
    requireSafe(names.includes(entry.name) && !records.has(entry.name)
      && entry.before !== entry.after && [entry.before, entry.after].every(
        h => h === null || (typeof h === 'string' && /^[0-9a-f]{64}$/.test(h))),
      'Invalid backup entry.');
    records.set(entry.name, entry);
  }
  return records;
}

function apply(dest, root, changes, input) {
  fs.mkdirSync(dest, { recursive: true });
  fs.mkdirSync(root, { recursive: true, mode: 0o700 });
  const backup = fs.mkdtempSync(path.join(root, 'run-'));
  const stage = path.join(backup, 'stage');
  const previous = path.join(backup, 'previous');
  fs.mkdirSync(stage);
  fs.mkdirSync(previous);
  for (const { name, after } of changes) {
    if (after === null) continue;
    const temp = path.join(stage, name);
    fs.cpSync(path.join(input, name), temp, { recursive: true, force: false, errorOnExist: true });
    requireSafe(digest(temp) === after, `Copy verification failed: ${name}`);
  }
  fs.writeFileSync(path.join(backup, 'manifest.json'),
    JSON.stringify({ version: 1, dest, changes }, null, 2), { flag: 'wx' });
  console.log(`Backup: ${backup}`);

  // All moves stay on the same filesystem. Never delete an existing tree.
  // If the process is killed between moves, --restore can resume from the manifest.
  const undo = [];
  function move(from, to, expected) {
    requireSafe(digest(from) === expected && digest(to) === null, `Path changed: ${from}`);
    fs.renameSync(from, to);
    undo.push(() => {
      requireSafe(!stat(from), `Path already in use: ${from}`);
      fs.renameSync(to, from);
    });
    requireSafe(digest(to) === expected, `Move verification failed: ${to}`);
  }
  try {
    for (const { name, before } of changes) {
      if (before !== null) move(path.join(dest, name), path.join(previous, name), before);
    }
    for (const { name, after } of changes) {
      if (after !== null) move(path.join(stage, name), path.join(dest, name), after);
    }
  } catch (error) {
    for (const reverse of undo.reverse()) {
      try { reverse(); }
      catch (failure) { console.error(`Rollback incomplete: ${failure.message}. Use --restore "${backup}"`); }
    }
    throw error;
  }
}

function main() {
  const { values: args } = parseArgs({ args: process.argv.slice(2), options: {
    dest: { type: 'string' }, restore: { type: 'string' },
    check: { type: 'boolean' }, 'dry-run': { type: 'boolean' },
    upgrade: { type: 'boolean' }, help: { type: 'boolean', short: 'h' },
  } });
  if (args.help) return console.log(usage);
  requireSafe(!(args.check && args['dry-run']) && !(args.upgrade && args.restore !== undefined), usage);
  const home = process.env.CODEX_HOME || path.join(homedir(), '.codex');
  const defaultSkills = path.resolve(home, 'skills');
  const dest = safePath(args.dest ?? defaultSkills);
  const root = safePath(path.join(path.dirname(dest), '.desk-io-backups'));
  requireSafe(!contains(source, dest) && !contains(dest, source) && !contains(root, dest)
    && !contains(root, source) && !contains(defaultSkills, root)
    && !dest.split(path.sep).some(part => part.toLowerCase() === '.desk-io-backups'),
    'Source, destination and backups must be separate.');
  const backup = args.restore === undefined ? null : safePath(args.restore);
  const records = backup && readBackup(backup, root, dest);
  const input = backup ? path.join(backup, 'previous') : source;
  const changes = [];
  let conflict = false;
  console.log(`Destination: ${dest}`);
  for (const name of names) {
    const record = records?.get(name);
    if (records && !record) continue;
    const target = path.join(dest, name);
    if (!record && directory(target)) {
      requireSafe(stat(path.join(target, 'SKILL.md'))?.isFile(),
        `Refusing to replace a directory without SKILL.md: ${target}`);
    }
    const before = digest(target);
    let after;
    if (record) {
      after = record.before;
      if (before !== after) {
        requireSafe(before === null || before === record.after, `Edited since installation: ${name}`);
        if (after !== null) requireSafe(digest(path.join(input, name)) === after,
          `Missing or modified backup: ${name}`);
      }
    } else {
      const dir = path.join(input, name);
      after = digest(dir);
      const skill = after && stat(path.join(dir, 'SKILL.md'));
      requireSafe(skill?.isFile() && skill.size > 0, `Missing SKILL.md in ${dir}`);
    }
    const blocked = before !== after && !record && before !== null && !args.upgrade;
    const status = before === after ? 'unchanged' : record ? 'restore' : before === null
      ? 'install' : blocked ? 'different (requires --upgrade)' : 'upgrade';
    console.log(`${name}: ${status}`);
    if (before !== after) changes.push({ name, before, after });
    conflict ||= blocked;
  }
  if (args.check) {
    process.exitCode = changes.length ? 1 : 0;
    return;
  }
  if (args['dry-run'] || !changes.length) return;
  requireSafe(!conflict, 'No changes made. Review differences before using --upgrade.');
  apply(dest, root, changes, input);
  console.log(backup ? 'Restored.' : 'Installed.');
}

try { main(); }
catch (error) {
  console.error(error.message);
  process.exitCode = 2;
}
