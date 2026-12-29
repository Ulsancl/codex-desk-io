// Synthetic UTF-8 with a mix of CRLF and LF. No existing files are scanned.
import { mkdtempSync,writeFileSync,unlinkSync,rmdirSync,realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { readLineRanges } from '../skills/jarvis-io/scripts/scan.mjs';

export function run(count=64) {
  if(!Number.isInteger(count)||count<1||count>128)throw Error('Choose 1 to 128 ranges');
  const size=190000;
  const line=i=>String(i).padStart(6,'0')+' 시험용 한국어 자료, recorded measurement: '+String(193*i%1257)+' '+('x'.repeat(i%40))+
    (i===size?'':i%3===0?'\r\n':'\n');
  const path=mkdtempSync(join(realpathSync(tmpdir()),'jarvis-read-'));
  const source=join(path,'random.txt');
  const text=Array.from({length:size},(_,i)=>line(i+1)).join('');
  writeFileSync(source,text,{flag:'wx'});
  const indexes=Array.from({length:count},(_,i)=>size-Math.floor(i*size/count));
  const ranges=indexes.map(n=>(n-2)+':'+n);
  const expected=indexes.map(n=>line(n-2)+line(n-1)+line(n));
  function measure(key){
    const started=performance.now();
    const rows=key==='separate'?ranges.map(s=>readLineRanges(source,[s]).ranges[0]):
      readLineRanges(source,ranges,{backend:key}).ranges;
    const ms=performance.now()-started;
    if(rows.length!==expected.length||rows.some((row,i)=>row.text!==expected[i]))throw Error('text mismatch');
    return Number(ms.toFixed(3));
  }
  const order=[['separate','js','wasm-simd'],['js','wasm-simd','separate'],['wasm-simd','separate','js']];
  try{
    order[0].forEach(measure);
    const times=[];
    for(let i=0;i<6;i++){
      const sequence=[...order[i%3]];
      if(i>=3)sequence.reverse();
      times.push(Object.fromEntries(sequence.map(key=>[key,measure(key)])));
    }
    const median=Object.fromEntries(order[0].map(key=>{
      const sorted=times.map(x=>x[key]).sort((a,b)=>a-b);
      return [key,Number(((sorted[2]+sorted[3])/2).toFixed(4))];
    }));
    return {fileBytes:Buffer.byteLength(text),ranges:count,lines:size,linesPerRange:3,verified:true,median,times};
  }finally{
    unlinkSync(source);
    rmdirSync(path);
  }
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)
  console.log(JSON.stringify(run(process.argv[2]?Number(process.argv[2]):64),null,2));
