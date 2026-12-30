// Compare two explicitly selected trusted installations on generated text.
// node bench/find-batch.mjs <old folder> <new folder> [trial pairs]
import { strict as assert } from 'node:assert';
import { spawnSync } from 'node:child_process';
import { mkdtempSync,realpathSync,rmSync,writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join,resolve } from 'node:path';

const [before,after,arg='9']=process.argv.slice(2);
const runs=Number(arg);
assert(before&&after&&Number.isSafeInteger(runs)&&runs>=3&&runs<=31);
const roots=[before,after].map(d=>resolve(d,'jarvis.mjs'));
const folder=mkdtempSync(join(realpathSync(tmpdir()),'jarvis-batch-'));
function run(root,plan,args){
  const input=JSON.stringify(plan);
  const start=performance.now();
  const job=spawnSync(process.execPath,[root,'find','-',...args],{
    input,encoding:'utf8',windowsHide:true,cwd:folder,timeout:30000,maxBuffer:3*1024*1024});
  const ms=performance.now()-start;
  assert.equal(job.status,0,job.stderr);
  return {ms,json:JSON.parse(job.stdout)};
}
function summary(list){
  const sorted=[...list].sort((a,b)=>a-b);
  const n=sorted.length;
  const median=(sorted[(n-1)>>1]+sorted[n>>1])/2;
  return {median_ms:+median.toFixed(2),min_ms:+sorted[0].toFixed(2),max_ms:+sorted[n-1].toFixed(2)};
}
function test(count,lines,kind){
  const sources=[],args=[];
  for(let i=0;i<count;i++){
    const id='s'+i;
    const name=join(folder,id+'.txt');
    const shift=kind==='shifted'?i:0;
    const fill='임시 자료 '.repeat(20);
    const prefix=kind==='unique'?id:'공통';
    const content=Array.from({length:lines},(_,j)=>prefix+' '+fill+(j===lines-1?'한📊끝':'자료')).join('\r\n');
    writeFileSync(name,'선택 바깥\n'.repeat(shift)+content);
    sources.push({id,origin:'catalog',lines:[shift+1,shift+lines]});
    args.push('--source',id,name);
  }
  const terms=['임시','📊끝','선택 바깥',...Array.from({length:29},(_,i)=>'문구'+i)]
    .map((text,i)=>({id:'q'+i,text}));
  const plan={sources,terms};
  const reference=run(roots[0],plan,args).json;
  for(const [i,entry] of reference.terms[1].results.entries()){
    assert.equal(entry.status,'unique');
    assert.equal(entry.locations[0].line,lines+(kind==='shifted'?i:0));
  }
  assert(reference.terms[0].results.every(r=>r.status==='multiple'));
  assert(reference.terms.slice(2).every(t=>t.results.every(r=>r.status==='missing')));
  assert.deepEqual(run(roots[1],plan,args).json,reference);
  const times=[[],[]];
  for(let trial=0;trial<runs;trial++){
    for(const side of trial%2?[1,0]:[0,1]){
      const {ms,json}=run(roots[side],plan,args);
      assert.deepEqual(json,reference);
      times[side].push(ms);
    }
  }
  return {kind,sources:count,lines_each:lines,terms:terms.length,
    before:summary(times[0]),after:summary(times[1]),equal_pairs:runs};
}
try{
  console.log(JSON.stringify({unit:'ms per CLI invocation with file checks and process startup',
    fixtures:[test(1,12,'unique'),test(8,2800,'unique'),test(8,2800,'shifted'),test(8,2800,'replicas')]},null,2));
}finally{rmSync(folder,{recursive:true,force:true})}
