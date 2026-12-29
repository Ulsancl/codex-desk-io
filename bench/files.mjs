// Local synthetic benchmarks. No desktop apps, existing documents or network.
import {execFileSync} from 'node:child_process';
import {mkdtempSync,writeFileSync,readFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {resolve,dirname,join,isAbsolute} from 'node:path';
import assert from 'node:assert/strict';
import {homedir} from 'node:os';
const base=dirname(fileURLToPath(import.meta.url));
const dir=resolve(base,'../skills/jarvis-io/scripts');
const python=process.env.JARVIS_IO_PYTHON || process.env.DESK_IO_PYTHON || join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/python',
  process.platform==='win32'?'python.exe':'bin/python3');
const parent=process.argv[2];
if(!parent||!existsSync(parent)||!isAbsolute(python)||!existsSync(python))
  throw Error('Usage: node bench/files.mjs EXISTING_WORK_DIRECTORY. Set DESK_IO_PYTHON to the absolute path of a Python executable with python-docx.');
const work=mkdtempSync(join(resolve(parent),'jarvis-io-'));
const plan=(name,obj)=>{const p=join(work,name+'.json');writeFileSync(p,JSON.stringify(obj),{flag:'wx'});return p};
const mat=Array.from({length:1000},(_,i)=>['품목 '+(i+1),'분류 '+(i%5+1),i+1,1000,1000*(i+1)]);
const cols=['품목','분류','수량','단가','금액'];
const sheet=plan('sheet',{sheet:'재고',title:'예시 재고',columns:cols.map((name,i)=>i<2?name:{name,format:i===2?'integer':'won',total:i!==3}),rows:mat});
const word=plan('word',{title:'예시 재고',blocks:[{table:{headers:cols,rows:mat}}]});
const txt=plan('text',{text:mat.map(r=>r.join('\t')+'\n').join('')});
const svg=join(base,'../examples/drawing.json');
const run=(engine,...args)=>{
  const call=engine==='word'?[python,'-I','-B','-X','utf8',join(dir,'word.py')]:[process.execPath,join(dir,engine+'.mjs')];
  const [bin,...fixed]=call;
  return execFileSync(bin,[...fixed,...args],{encoding:'utf8',windowsHide:true,timeout:120000,stdio:['ignore','pipe','pipe']});
};
const results={};
function timed(name,fn){
  const start=performance.now();
  const value=fn();
  (results[name]??=[]).push(+(performance.now()-start).toFixed(3));
  return value;
}
for(let i=1;i<=3;i++){
  const file=ext=>join(work,'sample-'+i+'.'+ext);
  timed('text',()=>run('text','create',txt,file('txt')));
  assert.equal(readFileSync(file('txt'),'utf8'),mat.map(r=>r.join('\t')+'\n').join(''));
  assert.equal(JSON.parse(run('scan',file('txt'))).lines,mat.length);
  timed('svg',()=>run('draw','create',svg,file('svg')));
  assert.match(readFileSync(file('svg'),'utf8'),/<svg [^>]*width="1200"[^>]*height="800"/);
  timed('word',()=>run('word','create',word,file('docx')));
  const record=JSON.parse(run('word','read',file('docx'),'--table','1','--rows','1001'));
  assert.deepEqual(record.rows[0].cells,['품목 1000','분류 5','1,000','1,000','1,000,000']);
  const excel=JSON.parse(timed('xlsx',()=>run('sheet','create',sheet,file('xlsx'))));
  assert.equal(excel.verified,true);
  const cells=['B2','B1005:F1005','F1006'];
  const read=(...ranges)=>JSON.parse(run('sheet','read',file('xlsx'),'재고',...ranges));
  const methods={batch:()=>read(...cells).areas.map(x=>x.values), separate:()=>cells.map(x=>read(x).values)};
  for (const n of (i===2?['batch','separate']:['separate','batch'])) {
    const data=timed(n,methods[n]);
    assert.deepEqual(data,[[['예시 재고']],[mat.at(-1)],[[500500000]]]);
  }
}
const medianMs=Object.fromEntries(Object.entries(results).map(([k,a])=>[k,[...a].sort((a,b)=>a-b)[1]]));
console.log(JSON.stringify({iterations:3,rows:1000,cols:5,results,medianMs,checks:'pass'},null,2));
