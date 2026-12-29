// Offline replay of public facts. Reads no browser, user settings or existing documents.
// Keep the two document writers independent. Only the supplied public dataset is accepted.
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import assert from 'node:assert/strict';
import {homedir} from 'node:os';
import {readFileSync,writeFileSync,mkdtempSync} from 'node:fs';
import {dirname,join,resolve,isAbsolute} from 'node:path';
import {fileURLToPath} from 'node:url';

const base=dirname(fileURLToPath(import.meta.url));
const scripts=resolve(base,'../skills/jarvis-io/scripts');
const py=process.env.JARVIS_IO_PYTHON || process.env.DESK_IO_PYTHON || join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/python',
  process.platform==='win32'?'python.exe':'bin/python3');
const [parent,mode='combined',input]=process.argv.slice(2);
if(!parent||!isAbsolute(py)||!['parallel','serial','combined'].includes(mode))
  throw Error('Usage: node bench/v6-research.mjs WORK_DIRECTORY [serial|parallel|combined] [PUBLIC_RESULT.json]');
const start=performance.now();
const expected=JSON.parse(readFileSync(join(base,'v6-sources.json'),'utf8')).rows;
const rows=input?JSON.parse(readFileSync(input,'utf8').replace(/^\uFEFF/,'')).rows:expected;
if(!Array.isArray(rows)||rows.length!==5||!rows.every((r,i)=>Array.isArray(r)&&r.length===9&&
    r.every((v,j)=>v===expected[i][j]))) throw Error('Result did not match all 45 public reference values');
for(const r of rows){
  assert.equal(r[4],r[5]);
  assert.equal((Date.parse(r[4])-Date.parse(r[2]))/86400000,r[6]);
}
const work=mkdtempSync(join(resolve(parent),'research-'));
const file=name=>join(work,name);
const plan=(name,content)=>{
  const path=file(name+'.json');
  writeFileSync(path,JSON.stringify(content),{flag:'wx'});
  return path;
};
const run=promisify(execFile);
const call=async(engine,...args)=>{
  const cmd=engine==='word'?[py,'-I','-B','-X','utf8',join(scripts,'word.py')]:
    [process.execPath,join(scripts,engine+'.mjs')];
  const {stdout}=await run(cmd[0],[...cmd.slice(1),...args],
    {encoding:'utf8',windowsHide:true,timeout:90000,maxBuffer:1024*1024});
  return JSON.parse(stdout);
};
const title='Python 정식 출시 일정';
const columns=['버전','릴리스 담당자','첫 베타','첫 출시 후보','PEP 정식일','공식 배포일','경과 일수','공식 일정','배포 페이지'];
const sheet='출시 일정';
const short=rows.map(r=>[r[0],r[2],r[3],r[4],r[6]]);
const sources=rows.map(r=>[r[0],r[1],'PEP '+Number(r[7].split('-').at(-1).slice(0,-1))]);
const days=rows.map(r=>r[6]);
const longest=rows[days.indexOf(Math.max(...days))],shortest=rows[days.indexOf(Math.min(...days))];
const overview='첫 베타부터 정식 출시까지 '+shortest[0]+'이 '+shortest[6]+'일로 가장 짧고, '+
  longest[0]+'이 '+longest[6]+'일로 가장 길었다. 다섯 버전 모두 공식 일정과 실제 배포일이 일치했다.';
const book=plan('sheet',{sheet,title,columns:columns.map((name,i)=>i===6?{name,format:'integer'}:name),rows});
const doc=plan('word',{title,blocks:[
  {text:overview},{heading:'베타부터 정식 배포까지'},
  {table:{headers:['버전','첫 베타','첫 출시 후보','정식 출시','일수'],rows:short,widths:[22,40,40,40,18]}},
  {heading:'버전별 담당자와 출처'},
  {table:{headers:['버전','릴리스 담당자','공식 일정'],rows:sources,widths:[3,8,4]}},
  {note:'경과 일수는 첫 베타 날짜와 정식 출시 날짜의 차이다. Excel 파일에 Python 공식 일정과 배포 페이지의 링크를 수록했다.'}
]});
const note=plan('text',{text:[title,overview,'',...rows.map(r=>r[0]+'  '+r[7]+'  '+r[8])].join('\n')+'\n'});
const ms={};
const tasks={
  async xlsx(){
    const target=file('조사 결과.xlsx');
    const combined=mode==='combined';
    const result=combined?await call('sheet','create-read',book,target,'B5:J10'):
                          await call('sheet','create',book,target);
    assert.equal(result.verified,true);
    if(combined)assert.equal(result.copyMatched,true);
    const read=combined?result:await call('sheet','read',target,sheet,'B5:J10');
    assert.deepEqual(read.values,[columns,...rows]);
  },
  async docx(){
    const target=file('조사 요약.docx');
    await call('word','create',doc,target);
    for(const [i,table] of [short,sources].entries()){
      const read=await call('word','read',target,'--table',String(i+1),'--rows','2:6');
      assert.deepEqual(read.rows.map(r=>r.cells),table.map(r=>r.map(String)));
    }
  },
  async text(){
    const target=file('출처.txt');
    await call('text','create',note,target);
    assert.equal(readFileSync(target,'utf8'),JSON.parse(readFileSync(note,'utf8')).text);
  }
};
const timed=async key=>{
  const t=performance.now();
  await tasks[key]();
  ms[key]=+(performance.now()-t).toFixed(2);
};
if(mode!=='serial')await Promise.all(Object.keys(tasks).map(timed));
else for(const k of Object.keys(tasks))await timed(k);
console.log(JSON.stringify({mode,verified:true,fields:45,sourceUrls:10,ms,elapsedMs:+(performance.now()-start).toFixed(2)}));
