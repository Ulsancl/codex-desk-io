import {test} from 'node:test';
import {strict as assert} from 'node:assert';
import {mkdtempSync,realpathSync,writeFileSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {readLineRanges} from '../skills/jarvis-io/scripts/scan.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
function file(t,body){
  const base=mkdtempSync(join(realpathSync(tmpdir()),'jarvis-lines-'));
  const name=join(base,'줄 자료.txt');
  t.after(()=>rmSync(base,{force:true,recursive:true}));
  writeFileSync(name,body);
  return name;
}
const both=(name,req)=>{
  const a=readLineRanges(name,req,{backend:'wasm-simd'});
  const b=readLineRanges(name,req,{backend:'js'});
  assert.equal(a.backend,'wasm-simd');
  assert.deepEqual(a.ranges,b.ranges);
  return a.ranges;
};

test('Korean, emoji, CRLF, BOM and unterminated tail preserve exact bytes and original request order',t=>{
  const lines=['\ufeff한글 😀\r\n','\r\n','lorem\n','마지막'];
  const value=lines.join('');
  const name=file(t,value);
  const items=both(name,['4','1:3','3','2:3','4']);
  assert.deepEqual(items.map(x=>x.text),[lines[3],lines.slice(0,3).join(''),lines[2],lines[1]+lines[2],lines[3]]);
  for(const row of items)assert.equal(Buffer.from(value).subarray(row.start,row.end).toString(),row.text);
  assert.deepEqual(items[0],items.at(-1));
  assert.equal(readFileSync(name,'utf8'),value);
});

test('vector lanes and partial buffers do not inspect stale bytes at LF boundaries',t=>{
  const name=file(t,'');
  for(const length of [14,15,16,17,31,63,64,65,262141,262142,262143,262144,262145,524286,524288]){
    const text='p'.repeat(length)+'\r\n가나다\n\n\n😃\nend';
    writeFileSync(name,text);
    assert.deepEqual(both(name,['5:6','2','3:4']).map(r=>r.text),['😃\nend','가나다\n','\n\n']);
    writeFileSync(name,'A\nB\n');
    assert.equal(both(name,['2'])[0].text,'B\n');
    for(const backend of ['wasm-simd','js'])assert.throws(()=>readLineRanges(name,['3'],{backend}),/OUT_OF_RANGE/);
  }
});
test('multiple LF bytes in one vector and many alternating ranges',t=>{
  const name=file(t,'\n'.repeat(550000)+'마지막');
  const requests=Array.from({length:128},(_,i)=>String(550001-i*4001));
  const rows=both(name,requests);
  assert.equal(rows[0].text,'마지막');
  for(let i=1;i<rows.length;i++)assert.equal(rows[i].text,'\n');
  assert.equal(rows[0].start,550000);
});

test('randomized independent slices match the source without reordering',t=>{
  let state=86723;
  const rand=()=>((state=Math.imul(state,1664525)+1013904223>>>0)/4294967296);
  const name=file(t,'');
  for(let iteration=0;iteration<30;iteration++){
    const lines=Array.from({length:600},(_,i)=>'가'.repeat(Math.floor(rand()*7))+'o'.repeat(Math.floor(rand()*50))+
      (iteration%2&&i===599?'last':rand()>.4?'\n':'\r\n'));
    writeFileSync(name,lines.join(''));
    const ranges=Array.from({length:48},()=>{const p=Math.floor(rand()*lines.length);return [p,Math.min(600,p+1+Math.floor(rand()*25))]});
    const out=both(name,ranges.map(([a,b])=>a+1+':'+b));
    out.forEach((r,i)=>assert.equal(r.text,lines.slice(...ranges[i]).join('')));
  }
});
test('rejects incomplete plans, overflowing ranges, control characters and oversized results',t=>{
  const name=file(t,'one\nprivate\nlast');
  for(const req of [[],['0'],['01'],['1:'],['3:2'],['4'],['2','5'],['2147483648'],['2','2x'],[true],new Array(2),Array(129).fill('1')]){
    assert.throws(()=>readLineRanges(name,req));
  }
  for(const val of ['\0','\u202E','\r','\x1b',Buffer.from([0xff,0xef])]){
    writeFileSync(name,Buffer.concat([Buffer.from('before\n'),Buffer.from(val),Buffer.from('bad\nafter\n')]));
    assert.equal(both(name,['3'])[0].text,'after\n');
    assert.throws(()=>readLineRanges(name,['2']));
  }
  writeFileSync(name,'x'.repeat(1024*1024+1));
  assert.throws(()=>readLineRanges(name,['1','1']),/TOO_LARGE/);
  writeFileSync(name,'');
  assert.throws(()=>readLineRanges(name,['1']),/OUT_OF_RANGE/);
});
test('CLI emits no partial content or sensitive paths on error',t=>{
  const name=file(t,'title\nNOT FOR OUTPUT\nselected\n');
  const run=(...args)=>spawnSync(process.execPath,[join(root,'jarvis.mjs'),'lines',name,...args],
    {encoding:'utf8',windowsHide:true,timeout:5000});
  const a=run('3','1');
  assert.equal(a.status,0);assert.ok(!a.stdout.includes('NOT FOR OUTPUT'));
  assert.deepEqual(JSON.parse(a.stdout).ranges.map(q=>q.text),['selected\n','title\n']);
  const b=run('2','4');
  assert.notEqual(b.status,0);assert.equal(b.stdout,'');assert.ok(!b.stderr.includes(name));
  assert.doesNotMatch(b.stderr,/NOT FOR OUTPUT/);
});
