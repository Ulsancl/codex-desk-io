// Run with node bench/v7-changes.mjs. Includes validation, copies, reduction
// and clearing in both versions. PNG decoding and disk access are excluded.
import assert from 'node:assert/strict';
import {changes as v6} from './v7-changes-v6.mjs';
import {changes as v7} from '../skills/jarvis-io/windows/scripts/changes.mjs';

const warmup=8, rounds=24;
const median=values=>{
  const ordered=values.slice().sort((a,b)=>a-b), mid=ordered.length/2;
  return (ordered[mid-1]+ordered[mid])/2;
};
function compare(w,h,pattern,repeat=1){
  const a=Buffer.alloc(w*h*4,240), b=Buffer.from(a);
  const pixels=new Uint32Array(b.buffer,b.byteOffset,w*h);
  if(pattern==='patch'){
    for(let y=40;y<120;y++)pixels.fill(0xff000000,y*w+300,y*w+600);
  }else if(pattern==='scattered'){
    let seed=0x1097;
    for(let i=0;i<pixels.length;i++){
      seed=(Math.imul(seed,1664525)+1013904223)>>>0;
      if(seed<0x10000000)pixels[i]^=0xff000000;
    }
  }else if(pattern==='full')b.fill(0);
  const expected=v6(a,b,w,h);
  const samples={v6:[],v7:[]};
  for(let i=0;i<warmup+rounds;i++){
    for(const fn of (i%2?[v6,v7]:[v7,v6])){
      let result;
      const start=performance.now();
      for(let j=0;j<repeat;j++)result=fn(a,b,w,h);
      const ms=(performance.now()-start)/repeat;
      assert.deepEqual(result,expected);
      if(i>=warmup)samples[fn===v6?'v6':'v7'].push(ms);
    }
  }
  const v6ms=median(samples.v6),v7ms=median(samples.v7);
  const paired=median(samples.v6.map((ms,i)=>ms/samples.v7[i]));
  return {w,h,pattern,repeat,expected,v6ms,v7ms,paired,samples};
}
const results=[];
for(const pattern of ['equal','patch','scattered','full'])results.push(compare(1920,1080,pattern));
results.push(compare(3840,2160,'patch'),compare(1919,1081,'scattered'),
             compare(1,65537,'full'),compare(127,63,'scattered',64),
             compare(320,180,'equal',32),compare(320,180,'full',32));
console.log(JSON.stringify({node:process.version,platform:process.platform,arch:process.arch,
  warmup,rounds,results},null,2));
