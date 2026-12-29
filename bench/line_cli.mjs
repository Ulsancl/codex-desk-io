// End-to-end CLI comparison using public commands. Never reads a user-supplied file.
import { spawnSync } from 'node:child_process';
import { mkdtempSync,realpathSync,writeFileSync,unlinkSync,rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const count=Number(process.argv[2]||64),repeats=Number(process.argv[3]||4);
if(!Number.isInteger(count)||count<1||count>128||!Number.isInteger(repeats)||repeats<2||repeats>8)
  throw Error('Use 1 to 128 ranges and 2 to 8 pairs');
const size=190000;
const file=mkdtempSync(join(realpathSync(tmpdir()),'jarvis-cli-'));
const path=join(file,'synthetic.txt');
const cli=fileURLToPath(new URL('../jarvis.mjs',import.meta.url));
const line=i=>String(i).padStart(6,'0')+' 시험용 한국어 자료, recorded measurement: '+String(193*i%1257)+' '+('x'.repeat(i%40))+
  (i===size?'':i%3===0?'\r\n':'\n');
const body=Array.from({length:size},(_,i)=>line(i+1)).join('');
const indexes=Array.from({length:count},(_,i)=>size-Math.floor(i*size/count));
const requests=indexes.map(n=>String(n-2)+':'+n);
const reference=indexes.map(n=>line(n-2)+line(n-1)+line(n));

function launch(args){
  const result=spawnSync(process.execPath,[cli,...args],{
    timeout:15000,maxBuffer:2*1024*1024,shell:false,windowsHide:true,encoding:'utf8'});
  if(result.status!==0)throw Error('CLI failed');
  return result.stdout;
}
function trial(batch,ranges){
  const now=performance.now();
  const answers=batch?JSON.parse(launch(['lines',path,...ranges])).ranges.map(r=>r.text):
    ranges.map(r=>launch(['text','read',path,r]));
  const elapsed=performance.now()-now;
  if(answers.length!==ranges.length||!answers.every((s,i)=>s===reference[i]))throw Error('Invalid output');
  return Number(elapsed.toFixed(3));
}
const runs=[];
writeFileSync(path,body,{flag:'wx'});
try{
  for(const batch of [false,true])trial(batch,requests.slice(0,1));
  for(let i=0;i<repeats;i++){
    const row={};
    for(const batch of i%2?[true,false]:[false,true])row[batch?'batch':'separate']=trial(batch,requests);
    runs.push(row);
  }
}finally{
  unlinkSync(path);rmdirSync(file);
}
function median(k){
  const sorted=runs.map(row=>row[k]).sort((a,b)=>a-b);
  return Number(((sorted[(repeats-1)>>1]+sorted[repeats>>1])/2).toFixed(4));
}
console.log(JSON.stringify({ranges:count,fileBytes:Buffer.byteLength(body),repeats,linesPerRange:3,
  ms:runs,median:{separate:median('separate'),batch:median('batch')},allMatched:true},null,2));
