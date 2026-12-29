import test from 'node:test';
import assert from 'node:assert/strict';
import * as fs from 'node:fs';
import {spawnSync} from 'node:child_process';
import {tmpdir} from 'node:os';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';

const root=fileURLToPath(new URL('../', import.meta.url));
const aliases=['desk-io','web-io','win-io'];
const bundle='jarvis-io';
function fixture(t){
  const parent=fs.realpathSync(tmpdir());
  const home=fs.mkdtempSync(join(parent,'jarvis migration 한글 '));
  t.after(()=>{
    assert.equal(dirname(fs.realpathSync(home)),parent);
    fs.rmSync(home,{recursive:true,maxRetries:3});
  });
  const skills=join(home,'skills');
  const path=(name,file='SKILL.md')=>join(skills,name,file);
  const file=(p,val)=>{fs.mkdirSync(dirname(p),{recursive:true});fs.writeFileSync(p,val)};
  function run(args=[],status=0){
    const result=spawnSync(process.execPath,[join(root,'install.mjs'),...args],{
      encoding:'utf8',windowsHide:true,env:{...process.env,CODEX_HOME:home,NODE_OPTIONS:''},timeout:16000,
    });
    assert.ifError(result.error);
    assert.equal(result.status,status,result.stdout+result.stderr);
    return result.stdout+result.stderr;
  }
  const read=p=>fs.readFileSync(p,'utf8');
  return {skills,home,path,file,read,run};
}
const backup=out=>/^Backup: (.+)$/m.exec(out)[1];

test('fresh install provides one self-contained skill and no CLI or trust changes',t=>{
  const {run,skills,home,path,read}=fixture(t);
  run();
  assert.deepEqual(fs.readdirSync(skills),[bundle]);
  for (const module of ['windows','web']){
    assert.match(read(path(bundle,module+'/GUIDE.md')),/^# Jarvis IO /);
    assert.equal(fs.existsSync(path(bundle,module+'/SKILL.md')),false);
  }
  assert.equal(fs.readdirSync(home).some(p=>p.endsWith('.toml')),false);
  assert.equal(fs.readdirSync(path(bundle,'windows/scripts')).includes('jarvis_mcp.py'),true);
  run(['--check']);
});

test('upgrade identifies v7 commands, keeps previous config untouched, and rolls back the whole transaction',t=>{
  const {run,skills,home,path,file,read}=fixture(t);
  const markers={'win-io':'scripts/window-io.mjs','web-io':'references/guard.md','desk-io':'scripts/doctor.mjs'};
  const names={'win-io':'Win IO','web-io':'Web IO','desk-io':'Desk IO'};
  const profile=join(home,'desk-io.config.toml');
  file(profile,'# personal settings\n');
  for(const name of aliases){
    file(path(name),'---\r\nname: '+name+'\r\n---\r\n# '+names[name]+'\r\n');
    file(path(name,markers[name]),'old');
  }
  file(path('web-io','local.md'),'user notes');
  file(path('win-io','data/empty/.keep'),'');
  fs.mkdirSync(path('win-io','data/empty2'));
  assert.match(run([],2),/No changes made/);
  assert.deepEqual(fs.readdirSync(skills).sort(),aliases);
  const backupPath=backup(run(['--upgrade']));
  assert.equal(read(profile),'# personal settings\n');
  assert.equal(fs.existsSync(join(home,'jarvis-io.config.toml')),false);
  assert.equal(read(join(backupPath,'previous/web-io/local.md')),'user notes');
  assert.deepEqual(fs.readdirSync(skills).sort(),[...aliases,bundle].sort());
  for(const name of aliases) assert.match(read(path(name)),/jarvis-io:compat-v1/);
  for (const [name,canonical] of [['win-io','windows/'],['web-io','web/'],['desk-io','']]){
    assert.equal(read(path(name,markers[name])),read(path(bundle,canonical+markers[name])));
  }
  assert.match(read(path('win-io','scripts/desk_mcp.py')),/desk_native/);
  run(['--check']);
  run(['--restore',backupPath]);
  assert.equal(read(path('web-io','local.md')),'user notes');
  assert.ok(fs.statSync(path('win-io','data/empty2')).isDirectory());
  assert.deepEqual(fs.readdirSync(skills).sort(),aliases);
  for(const name of aliases)assert.equal(read(path(name,markers[name])),'old');
});

test('an unrelated existing skill with an old name is skipped by default',t=>{
  const {run,path,file,read}=fixture(t);
  file(path('win-io'),'# Not part of Jarvis');
  run(['--upgrade']);
  run(['--check']);
  assert.equal(read(path('win-io')),'# Not part of Jarvis');
  assert.equal(fs.existsSync(path('web-io')),false);
});

test('explicit compatibility installation remains idempotent and self-contained',t=>{
  const {run,skills,path,read}=fixture(t);
  const backupPath=backup(run(['--compat']));
  run(['--check']);
  run(['--compat','--check']);
  assert.match(read(path('desk-io','scripts/doctor.mjs')),/Jarvis IO/);
  assert.match(read(path('web-io','scripts/research.mjs')),/searchSources/);
  assert.match(read(path('win-io','scripts/jarvis_mcp.py')),/jarvis_io/);
  run(['--restore',backupPath]);
  assert.deepEqual(fs.readdirSync(skills),[]);
});

test('restore accepts an actual v1 backup path and file digest order, rejecting a changed destination',t=>{
  const {run,home,skills,path,file,read}=fixture(t);
  const name='web-io';
  const original=join(home,'.desk-io-backups','run-sample');
  const src=join(original,'previous',name);
  function digest(dir){
    const hash=createHash('sha256');
    function visit(sub){
      for(const v of fs.readdirSync(join(dir,sub)).sort()){
        const rel=join(sub,v),p=join(dir,rel);
        const d=fs.statSync(p).isDirectory();
        hash.update(JSON.stringify([rel,d?null:createHash('sha256').update(fs.readFileSync(p)).digest('hex')]));
        if(d)visit(rel);
      }
    }
    visit('');return hash.digest('hex');
  }
  file(join(src,'SKILL.md'),'prior');
  file(join(src,'a/b.md'),'v1 first');
  file(join(src,'a.ext'),'v1 second');
  file(path(name),'active');
  file(join(original,'manifest.json'),JSON.stringify({version:1,dest:skills,changes:[
    {name,before:digest(src),after:digest(join(skills,name))}
  ]}));
  file(path(name),'modified');
  assert.match(run(['--restore',original],2),/Edited since/);
  file(path(name),'active');
  run(['--restore',original]);
  assert.equal(read(path(name)),'prior');
  assert.equal(read(path(name,'a/b.md')),'v1 first');
});
