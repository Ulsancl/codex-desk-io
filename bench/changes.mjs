import {changes} from '../skills/jarvis-io/windows/scripts/changes.mjs';
import assert from 'node:assert/strict';
const w=1920,h=1080;
const a=Buffer.alloc(w*h*4,240), b=Buffer.from(a);
const a32=new Uint32Array(a.buffer,a.byteOffset,w*h);
const b32=new Uint32Array(b.buffer,b.byteOffset,w*h);
const scalar=()=>{
  let n=0,l=w,r=0,t=h,b=0;
  for(let y=0,i=0;y<h;y++) for(let x=0;x<w;x++,i++){
    if(a32[i]!==b32[i]){
      n++;l=Math.min(l,x);r=Math.max(r,x+1);t=Math.min(t,y);b=y+1;
    }
  }
  return {changedPixels:n,box:n?[l,t,r-l,b-t]:null};
};
const simd=()=>changes(a,b,w,h);
function measure(){
  const expected=scalar();
  const timings={scalar:[],simd:[]};
  for(let i=0;i<26;i++){
    for(const fn of i%2?[scalar,simd]:[simd,scalar]){
      const start=performance.now();
      const result=fn();
      const elapsed=performance.now()-start;
      assert.deepEqual(result,expected);
      if(i>=6)timings[fn.name].push(+elapsed.toFixed(4));
    }
  }
  const median=xs=>{const t=xs.slice().sort((a,b)=>a-b);return +((t[9]+t[10])/2).toFixed(4)};
  return {expected,medianMs:{scalar:median(timings.scalar),simd:median(timings.simd)},timings};
}
const equal=measure();
for(let y=40;y<120;y++)b32.fill(0xff000000,y*w+300,y*w+600);
const patch=measure();
b.fill(0);
const full=measure();
console.log(JSON.stringify({w,h,equal,patch,full},null,2));
