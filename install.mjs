#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { homedir } from 'node:os';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';

const product='jarvis-io';
const aliases=new Map([['desk-io',''],['win-io','windows'],['web-io','web']]);
const names=[product,...aliases.keys()];
const source = fileURLToPath(new URL('./skills/', import.meta.url));
const compat = fileURLToPath(new URL('./compat/', import.meta.url));
const usage = `node install.mjs [--dest <skills directory>] [--check | --dry-run]
                 [--upgrade | --restore <backup directory>]
Installs Jarvis IO into CODEX_HOME/skills (default ~/.codex/skills).
  --compat   Include the optional v7 command aliases. Existing Jarvis IO
             aliases and recognized previous modules are maintained on upgrade.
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

// Keep the v1 backup hash order (depth first, sorted by path component).
function index(dir, {skip=[], clean=false}={}) {
  const files=new Map();
  requireSafe(directory(dir),'Source folder missing: '+dir);
  function visit(sub) {
    for (const name of fs.readdirSync(path.join(dir, sub)).sort()) {
      if (!sub && skip.includes(name)) continue;
      const rel = path.join(sub, name);
      const file = path.join(dir, rel);
      const info = fs.lstatSync(file);
      requireSafe(!info.isSymbolicLink() && (info.isFile() || info.isDirectory()),
        `Unsupported link or special file: ${file}`);
      if(clean && (name==='__pycache__'||/\.py[co]$/i.test(name)))continue;
      if(info.isDirectory()){
        files.set(rel,null);
        const size=files.size;
        visit(rel);
        if(clean&&files.size===size)files.delete(rel);
      }else files.set(rel,file);
    }
  }
  visit('');
  return files;
}

function fingerprint(files){
  const hash=createHash('sha256');
  const sorted=Array.from(files.keys(),rel=>[rel.split(path.sep).join('\0'),rel])
    .sort(([a],[b])=>a<b?-1:a>b?1:0);
  for(const [,rel] of sorted){
    const from=files.get(rel);
    const value=from===null?null:createHash('sha256').update(fs.readFileSync(from)).digest('hex');
    hash.update(JSON.stringify([rel,value]));
  }
  return hash.digest('hex');
}

function digest(dir) {
  return directory(dir)?fingerprint(index(dir)):null;
}

// A live directory scanner can temporarily deny a rename on Windows.
// Never adjust permissions, force-close handles, or copy over a conflict.
function moveChecked(from,to,expected) {
  const waits=[45,110,250,500];
  for(let attempt=0;;attempt++){
    requireSafe(digest(from)===expected&&digest(to)===null, 'Path changed: '+from);
    try{
      fs.renameSync(from,to);
      return;
    }catch(error){
      const busy=error.code==='EBUSY'||(process.platform==='win32'&&error.code==='EPERM');
      if(!busy||attempt===waits.length)throw error;
      // The next pass re-checks both endpoints and hashes the whole source.
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,waits[attempt]);
    }
  }
}

// On a fresh PC only the unified skill is installed. Older local command
// paths receive the same, current module sources and a small routing alias.
function packageFiles(name){
  const dir=path.join(source,product);
  const src=name===product?dir:path.join(dir,aliases.get(name));
  const files=index(src,{clean:true,skip:name==='desk-io'?['windows','web','agents','SKILL.md']:[]});
  if(name!==product){
    for(const [rel,file] of index(path.join(compat,name),{clean:true})){
      requireSafe(!files.has(rel)||(!files.get(rel)&&!file),'Conflicting compatibility file: '+rel);
      files.set(rel,file);
    }
  }
  requireSafe(files.get('SKILL.md')&&stat(files.get('SKILL.md'))?.size>0,'Missing SKILL.md in '+name);
  return files;
}

function isLegacy(dir,name){
  const skill=path.join(dir,'SKILL.md');
  if(!directory(dir)||!stat(skill)?.isFile())return false;
  const doc=fs.readFileSync(skill,'utf8');
  if(!doc.split(/\r?\n/).includes('name: '+name))return false;
  if(doc.includes('<!-- jarvis-io:compat-v1 -->'))return true;
  const marker={'desk-io':'# Desk IO','win-io':'# Win IO','web-io':'# Web IO'}[name];
  const script={'desk-io':'scripts/doctor.mjs','win-io':'scripts/window-io.mjs','web-io':'references/guard.md'}[name];
  const file=path.join(dir,script);
  return doc.split(/\r?\n/).includes(marker)&&directory(path.dirname(file))&&stat(file)?.isFile();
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

function apply(dest, root, changes, planned) {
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
    fs.mkdirSync(temp);
    for(const [rel,file] of planned.get(name)){
      const out=path.join(temp,rel);
      requireSafe(contains(temp,out),'Invalid package path.');
      if(file===null)fs.mkdirSync(out,{recursive:true});
      else{
        requireSafe(stat(file)?.isFile(),'Package source changed.');
        fs.copyFileSync(file,out,fs.constants.COPYFILE_EXCL);
      }
    }
    requireSafe(digest(temp) === after, `Copy verification failed: ${name}`);
  }
  fs.writeFileSync(path.join(backup, 'manifest.json'),
    JSON.stringify({ version: 1, dest, changes }, null, 2), { flag: 'wx' });
  console.log(`Backup: ${backup}`);

  // All moves stay on the same filesystem. Never delete an existing tree.
  // If the process is killed between moves, --restore can resume from the manifest.
  const undo = [];
  function move(from, to, expected) {
    moveChecked(from,to,expected);
    undo.push(() => {
      moveChecked(to,from,expected);
      requireSafe(digest(from)===expected,'Restored contents changed: '+from);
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
    upgrade: { type: 'boolean' }, compat:{ type:'boolean' }, help: { type: 'boolean', short: 'h' },
  } });
  if (args.help) return console.log(usage);
  requireSafe(!(args.check && args['dry-run']) && !((args.upgrade||args.compat) && args.restore !== undefined), usage);
  const home = process.env.CODEX_HOME || path.join(homedir(), '.codex');
  const defaultSkills = path.resolve(home, 'skills');
  const dest = safePath(args.dest ?? defaultSkills);
  const backup = args.restore === undefined ? null : safePath(args.restore);
  const legacyRoot=path.join(path.dirname(dest),'.desk-io-backups');
  const root = safePath(backup&&path.dirname(backup)===legacyRoot?legacyRoot:path.join(path.dirname(dest), '.jarvis-io-backups'));
  requireSafe([source,compat].every(d=>!contains(d,dest)&&!contains(dest,d)&&!contains(root,d)&&!contains(d,root))
    && !contains(root,dest) && !contains(defaultSkills, root)
    && !dest.split(path.sep).some(part => ['.jarvis-io-backups','.desk-io-backups'].includes(part.toLowerCase())),
    'Source, destination and backups must be separate.');
  const records = backup && readBackup(backup, root, dest);
  const planned=new Map();
  const changes = [];
  let conflict = false;
  console.log(`Destination: ${dest}`);
  for (const name of names) {
    const record = records?.get(name);
    if (records && !record) continue;
    const target = path.join(dest, name);
    if(!record && name!==product && !args.compat && !isLegacy(target,name))continue;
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
        if(after!==null){
          const old=path.join(backup,'previous',name);
          requireSafe(digest(old)===after,`Missing or modified backup: ${name}`);
          planned.set(name,index(old));
        }
      }
    } else {
      const files=packageFiles(name);
      planned.set(name,files);
      after=fingerprint(files);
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
  apply(dest, root, changes, planned);
  console.log(backup ? 'Restored.' : 'Installed.');
}

try { main(); }
catch (error) {
  console.error(error.message);
  process.exitCode = 2;
}
