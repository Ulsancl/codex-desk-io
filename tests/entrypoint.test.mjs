import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync,readFileSync,readdirSync,realpathSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import test from 'node:test';
import {executable,releaseVersion,resolvePython} from '../skills/jarvis-io/scripts/runtime.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const name=join(root,'jarvis.mjs');
const installed=join(root,'skills/jarvis-io/scripts/jarvis.mjs');
const example=x=>join(root,'examples',x);
const invoke=(args,opts={})=>spawnSync(process.execPath,[name,...args],{
  windowsHide:true,timeout:30000,encoding:'utf8',...opts});
const outcome=r=>{assert.equal(r.status,0,r.stderr.slice(-200));return JSON.parse(r.stdout)};
function temp(t){
  const dir=mkdtempSync(join(realpathSync(tmpdir()),'jarvis ui 문서 '));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  return dir;
}

test('folder and installed entry points identify the same live release',()=>{
  const checked=invoke(['--version']);
  assert.equal(checked.status,0);
  assert.equal(checked.stdout.trim(),'Jarvis IO v'+releaseVersion());
  const local=spawnSync(process.execPath,[installed,'version'],{encoding:'utf8',windowsHide:true});
  assert.equal(local.stdout,checked.stdout);
  assert.match(invoke(['help','grid']).stdout,/BOOK\.xlsx/);
});
test('file inventory never claims a working permission or launches an app',()=>{
  const quick=outcome(invoke(['doctor','--quick']));
  assert.equal(quick.version,releaseVersion());
  assert.equal(quick.mode,'files');
  for(const key of ['windowsUI','chrome','server'])assert.equal(quick[key],'not tested');
  assert.ok(quick.publicTables&&quick.nativeWindows.files&&quick.fileModules.report&&quick.fileModules.grid);
  assert.equal(quick.xlsx,undefined);
  assert.equal(quick.nativeWindows.pillow,undefined);
  assert.equal(quick.nativeWindows.input,'not tested');
  assert.doesNotMatch(JSON.stringify(quick),/\\Users\\|\/home\/|file:\/\//i);
});
test('direct health uses the real server transport, never an observation',()=>{
  const h=outcome(invoke(['health']));
  assert.equal(h.communicated,true);
  assert.deepEqual(h.tools,['health','chrome_tables','research_set','study_workflow','compare_pdf','review_files','plan_goals','document_progress','document_batch','document_set','run_goals','locate','observe','act','desktop_plan','desktop_run','desktop_scan','desktop_progress','desktop_seek','desktop_table','desktop_target','desktop_acquire','desktop_scene','desktop_step','chrome_pages','chrome_access','chrome_explore','chrome_login']);
  assert.deepEqual(h.desktopProgress,{read_only:true,opt_in:true,live_recheck:true,issues_ticket:false});
  assert.equal(h.researchSet.max_tables,12);
  assert.equal(h.documentSet.max_apps,3);
  assert.equal(h.windowAccess,false);assert.equal(h.inputTested,false);
  assert.equal(h.version,releaseVersion());
  assert.equal(h.connection,'fresh_stdio');
  assert.deepEqual(h.runtimeVersions,{process:h.version,disk:h.version,matches:true});
  assert.equal(h.sessionComparison,null);
  assert.ok(h.applications.hwp.editor_only);
  assert.equal(h.applications.hpdf.folder_required,true);
});
test('an observed version is caller supplied and distinguishes a previously started process',()=>{
  const seen=outcome(invoke(['health','--observed-version','1.2.3']));
  assert.deepEqual(seen.sessionComparison,{reported:'1.2.3',fresh:releaseVersion(),matches:false});
  const now=outcome(invoke(['health','--observed-version',releaseVersion()]));
  assert.equal(now.sessionComparison.matches,true);
  assert.notEqual(invoke(['health','--observed-version','unknown']).status,0);
});
test('synthetic checks distinguish local work and missing dependencies from UI access',t=>{
  const cwd=temp(t);
  const env={...process.env,JARVIS_IO_NATIVE_PYTHON:'./missing',JARVIS_IO_PYTHON:'./missing'};
  const quick=outcome(invoke(['selftest','--quick'],{cwd,env}));
  assert.equal(quick.scope,'memory');assert.equal(quick.status,'passed');
  assert.equal(quick.totals.passed,4);
  const r=invoke(['selftest'],{cwd,env});
  assert.equal(r.status,2);
  const data=JSON.parse(r.stdout);
  assert.equal(data.status,'partial');assert.equal(data.totals.skipped,8);
  assert.equal(data.checks.server.status,'skipped');
  assert.equal(data.checks.documents.status,'skipped');
  assert.ok(!data.inputTested&&!data.browserTested&&!data.screenTested);
  assert.ok(!r.stdout.includes(cwd));
  assert.notEqual(invoke(['selftest','--execute'],{cwd,env}).status,0);
});
test('full local diagnostic checks a disposable pair without writing to the caller directory',t=>{
  const cwd=temp(t);
  const result=invoke(['selftest'],{cwd,timeout:60000});
  assert.ok(result.status===0||result.status===2);
  const data=JSON.parse(result.stdout);
  assert.equal(data.totals.failed,0);
  assert.equal(data.checks.documents.status,'passed');
  assert.equal(data.checks.documents.cleaned,true);
  assert.equal(data.checks.documents.overwrite_refused,true);
  assert.equal(data.checks.hwp_records.section_records,true);
  assert.equal(data.checks.opendocument.repeated_rows,true);
  assert.equal(data.checks.server.guardedClickDeclared,true);
  assert.equal(data.checks.server.communicated,true);
  assert.deepEqual(readdirSync(cwd),[]);
});
test('only fixed operations, no executable or input forwarding',()=>{
  for(const command of ['act','__proto__','constructor','native','-e','../install.mjs','--execute']){
    const r=invoke([command,'not-a-real-file']);
    assert.notEqual(r.status,0);assert.equal(r.stdout,'');
    assert.equal(JSON.parse(r.stderr).error,'CHECK_COMMAND');
  }
  assert.notEqual(invoke(['health','--execute']).status,0);
  assert.notEqual(invoke(['--ocr','text','read','unused','1:3']).status,0);
});
test('relative and network overrides are never interpreted as commands',()=>{
  assert.equal(executable('python.exe'),false);
  assert.equal(executable('\\\\server\\share\\python.exe'),false);
  assert.equal(executable('https://example.org/python.exe'),false);
  const env={...process.env,JARVIS_IO_NATIVE_PYTHON:'./portable/python.exe',JARVIS_IO_PYTHON:'relative'};
  assert.equal(resolvePython(env).files,undefined);assert.equal(resolvePython(env).vision,undefined);
  const r=invoke(['health'],{env});
  assert.notEqual(r.status,0);assert.equal(JSON.parse(r.stderr).error,'CHECK_VISION_PYTHON');
});

test('arguments stay literal and paths stay relative to caller',t=>{
  const dir=temp(t);
  const path='notes & other $local (1).txt';
  const plan='자료.json';
  const initial=readFileSync(example('text.json'),'utf8');
  writeFileSync(join(dir,plan),initial);
  const created=outcome(invoke(['text','create',plan,path],{cwd:dir}));
  assert.equal(readFileSync(join(dir,path)).length,created.bytes);
  const scan=outcome(invoke(['scan',path],{cwd:dir}));
  assert.equal(scan.bytes,created.bytes);
  assert.notEqual(invoke(['text','create',plan,path],{cwd:dir}).status,0);
  const draw=invoke(['draw','create',example('drawing.json'),'그림.svg'],{cwd:dir});
  assert.equal(draw.status,0,draw.stderr);
  assert.equal(readFileSync(resolve(dir,'그림.svg'),'utf8'),readFileSync(example('drawing.svg'),'utf8').replace(/\r\n/g,'\n'));
  const input=readFileSync(example('evidence.json'),'utf8');
  assert.equal(outcome(invoke(['evidence','-'],{cwd:dir,input})).review,2);
});
test('UTF-8, standard input and shell-free file tools work outside the release tree',t=>{
  const cwd=temp(t);
  const args=['report','create',example('evidence.json'),'검증'];
  const out=outcome(invoke(args,{cwd}));
  assert.equal(out.verified,true);
  assert.equal(out.workbook.rows,5);
  assert.equal(out.brief.citations,2);
  const saved=outcome(invoke(['report','verify',...args.slice(2)],{cwd}));
  assert.equal(saved.verified,true);
  const x=outcome(invoke(['cached','검증/comparison.xlsx','대조','B9:C10'],{cwd}));
  assert.deepEqual(x.areas[0].values,[['그림',32],['공예',20]]);
  const word=invoke(['word','read','검증/brief.docx','--table','1','--rows','2:3'],{cwd});
  assert.equal(word.status,0,word.stderr);
  assert.match(word.stdout,/공예/);
});
