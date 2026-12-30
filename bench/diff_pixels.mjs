// A typed-array reference and the actual WebAssembly processor receive identical in-memory frames.
import assert from 'node:assert/strict';
import {performance} from 'node:perf_hooks';
import {pathToFileURL} from 'node:url';
import {comparePixels} from '../skills/jarvis-io/windows/scripts/changes.mjs';

export function scalar(a,b,w,h,threshold){
  const previous=new Uint32Array(a.buffer,a.byteOffset,w*h);
  const current=new Uint32Array(b.buffer,b.byteOffset,w*h);
  let raw=0,n=0,left=w,top=h,right=0,bottom=0,pos=0;
  for(let y=0;y<h;y++){
    let first=-1,last=0;
    for(let x=0;x<w;x++,pos++){
      if(previous[pos]===current[pos])continue;
      raw++;
      const i=pos*4;
      if(Math.abs(a[i]-b[i])<=threshold&&Math.abs(a[i+1]-b[i+1])<=threshold&&
         Math.abs(a[i+2]-b[i+2])<=threshold&&Math.abs(a[i+3]-b[i+3])<=threshold)continue;
      if(first<0)first=x;
      last=x+1;n++;
    }
    if(first>=0){
      left=Math.min(left,first);right=Math.max(right,last);
      top=Math.min(top,y);bottom=y+1;
    }
  }
  return {rawChangedPixels:raw,changedPixels:n,box:n?[left,top,right-left,bottom-top]:null};
}

function middle(list){
  const sorted=[...list].sort((a,b)=>a-b),i=sorted.length/2;
  return Number(((sorted[i-1]+sorted[i])/2).toFixed(3));
}

function trial(width,height,mode){
  const count=width*height;
  const x=new Uint8Array(count*4).fill(101),y=x.slice();
  if(mode==='patch'){
    for(let r=height>>1;r<(height>>1)+32;r++){
      const first=(width*r+17)*4;
      y.fill(107,first,first+240);y.fill(111,first+4,first+80);
    }
  }else if(mode==='noisy'){
    for(let i=0;i<count;i++){
      y[4*i]=i%11===0?115:104;
      y[4*i+2]=i%53===0?81:102;
    }
  }
  const measurements={js:[],simd:[]};
  let value;
  for(let i=0;i<14;i++){
    for(const k of (i%2?['js','simd']:['simd','js'])){
      const op=k==='js'?scalar:comparePixels;
      const start=performance.now();
      const result=op(x,y,width,height,8);
      const time=performance.now()-start;
      if(value)assert.deepEqual(result,value);
      value=result;
      if(i>=2)measurements[k].push(Number(time.toFixed(3)));
    }
  }
  return {width,height,mode,pairs:12,tolerance:8,matched:true,
    js_ms:middle(measurements.js),simd_ms:middle(measurements.simd),value,samples_ms:measurements};
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const all=[];
  for(const [w,h] of [[1920,1080],[3840,2160]])for(const mode of ['patch','noisy','same'])all.push(trial(w,h,mode));
  console.log(JSON.stringify(all));
}
