import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {describeApps} from '../skills/jarvis-io/scripts/apps.mjs';

const program=fileURLToPath(new URL('../jarvis.mjs',import.meta.url));
const run=(...args)=>spawnSync(process.execPath,[program,'apps',...args],{
  encoding:'utf8',windowsHide:true,timeout:20000
});
test('declared profiles are never counted as installed or approved apps',()=>{
  const r=run('--json');
  assert.equal(r.status,0,r.stderr);
  const data=JSON.parse(r.stdout);
  assert.equal(data.count,19);
  assert.deepEqual([data.installedAppsChecked,data.screenTested,data.inputTested,data.permissionChecked],
    [false,false,false,false]);
  assert.equal(data.applications.filter(a=>a.experimental).length,5);
  const probe=data.applications.find(a=>a.id==='vscode');
  assert.deepEqual(probe.actions,[]);
  assert.ok(probe.conditions.includes('접근성 지점 확인만 가능'));
  const calc=data.applications.find(a=>a.id==='lo_calc');
  assert.ok(calc.conditions.includes('click_guard 필수'));
  assert.ok(!calc.actions.includes('한 줄 입력')&&!calc.actions.includes('저장'));
  assert.ok(data.applications.find(a=>a.id==='hwp').actions.includes('HWPX 저장'));
  assert.deepEqual(data.applications.filter(a=>a.actions.includes('영역 안에서 드래그')).map(a=>a.id).sort(),
                   ['excel','notepad','paint','powerpoint','word']);
  assert.doesNotMatch(r.stdout,/\.exe|\\Users\\|\.bin|\/home\//i);
});
test('only named profiles with a verified health handshake',()=>{
  const r=run('excel');
  assert.equal(r.status,0);
  assert.match(r.stdout,/빈 셀/);
  assert.doesNotMatch(r.stdout,/LibreOffice/);
  assert.throws(()=>describeApps({communicated:false}),/CHECK_LOCAL_HEALTH/);
  for(const options of [['--launch'],['excel','--click'],['word','before'],['arbitrary']]){
    const err=run(...options);
    assert.equal(err.stdout,'');
    assert.notEqual(err.status,0);
  }
});
