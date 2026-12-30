// The worker decodes only the two selected images. No paths or pixels in the result.
import {spawn} from 'node:child_process';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {here,home,resolvePython} from './runtime.mjs';

const requireValue=(ok,code='BAD_PIXEL_STREAM')=>{if(!ok)throw Error(code)};
const bounded=(n,upper)=>Number.isSafeInteger(n)&&n>=0&&n<=upper;
const STRIP=32768;

function header(data){
  const h=JSON.parse(data.toString('utf8'));
  requireValue(Array.isArray(h?.size)&&h.size.length===2&&h.size.every(n=>bounded(n,65536)&&n>0));
  const [w,hg]=h.size;
  requireValue(w*hg<=16777216&&Array.isArray(h.regions)&&h.regions.length>0&&h.regions.length<=12);
  const ids=new Set();
  let used=0;
  for(const area of h.regions){
    requireValue(typeof area?.id==='string'&&/^[a-zA-Z][a-zA-Z0-9_-]{0,39}$/.test(area.id)&&!ids.has(area.id));
    ids.add(area.id);
    requireValue(Array.isArray(area.crop)&&area.crop.length===4&&area.crop.every(n=>bounded(n,65536)));
    const [x,y,width,height]=area.crop;
    used+=width*height;
    requireValue(width>0&&height>0&&width<=STRIP&&x+width<=w&&y+height<=hg&&used<=33554432);
    requireValue(bounded(area.visible_pixels,width*height)&&bounded(area.tolerance,64)&&
                 [null,'same','changed'].includes(area.expect));
  }
  return h;
}

export async function summarizeStream(stream){
  const {comparePixels}=await import(pathToFileURL(resolve(home,'windows/scripts/changes.mjs')).href);
  const iterator=stream[Symbol.asyncIterator]();
  let pending=Buffer.alloc(0),at=0;
  const read=async(out,n)=>{
    let p=0;
    while(p<n){
      if(pending.length===at){
        const chunk=await iterator.next();
        requireValue(!chunk.done&&chunk.value?.length,'INCOMPLETE_PIXEL_STREAM');
        pending=Buffer.from(chunk.value.buffer,chunk.value.byteOffset,chunk.value.byteLength);
        at=0;
      }
      const take=Math.min(n-p,pending.length-at);
      pending.copy(out,p,at,at+take);
      pending.fill(0,at,at+take);
      at+=take;p+=take;
    }
  };
  const stage=Buffer.alloc(STRIP*8);
  try{
    await read(stage,4);
    const length=stage.readUInt32LE(0);
    requireValue(length>0&&length<=32768);
    await read(stage,length);
    const {size,regions}=header(stage.subarray(0,length));
    const results=[];
    for(const {id,crop,visible_pixels,tolerance,expect} of regions){
      const [x,y,w,h]=crop;
      const step=Math.floor(STRIP/w);
      let exact=0,changed=0,l=w,t=h,r=0,b=0;
      if(visible_pixels)for(let offset=0;offset<h;offset+=step){
        const height=Math.min(h-offset,step);
        const n=w*height*4;
        await read(stage,n*2);
        const delta=comparePixels(stage.subarray(0,n),stage.subarray(n,n*2),w,height,tolerance);
        exact+=delta.rawChangedPixels;
        changed+=delta.changedPixels;
        if(delta.box){
          const [xx,yy,width,dy]=delta.box;
          l=Math.min(l,xx);t=Math.min(t,offset+yy);
          r=Math.max(r,xx+width);b=Math.max(b,offset+yy+dy);
        }
      }
      requireValue(exact<=visible_pixels&&changed<=exact);
      const status=visible_pixels===0?'masked':changed?'changed':exact?'below_threshold':'same';
      const result={id,crop,visible_pixels,masked_pixels:w*h-visible_pixels,tolerance,status,
        raw_changed_pixels:exact,changed_pixels:changed,box:changed?[x+l,y+t,r-l,b-t]:null};
      if(expect)Object.assign(result,{expect,matched:status===expect});
      results.push(result);
    }
    requireValue(at===pending.length&&(await iterator.next()).done,'EXTRA_PIXEL_DATA');
    return {size,regions:results,review:results.filter(row=>row.matched===false||
      ['masked','below_threshold'].includes(row.status)).map(row=>row.id),
      backend:'wasm-simd',read_only:true,semantic_result_checked:false};
  }finally{
    stage.fill(0);
    pending.fill(0);
    if(iterator.return)await iterator.return();
  }
}

export async function difference(args){
  requireValue(args.length===3&&args.every((s,i)=>typeof s==='string'&&s&&
    (!s.startsWith('-')||(i===2&&s==='-'))),'CHECK_DIFF_ARGUMENTS');
  const py=resolvePython().vision;
  requireValue(py,'CHECK_VISION_PYTHON');
  const start=performance.now();
  const child=spawn(py,['-I','-B','-X','utf8',resolve(here,'difference_input.py'),'--worker',...args],{
    stdio:[args[2]==='-'?'inherit':'ignore','pipe','pipe'],timeout:45000,windowsHide:true,shell:false
  });
  let message='';
  child.stderr.on('data',chunk=>{if(message.length<2048)message+=chunk.toString('utf8').slice(0,2048)});
  const end=new Promise(resolve=>{
    child.once('error',()=>resolve(1));
    child.once('close',code=>resolve(code));
  });
  let output;
  try{output=await summarizeStream(child.stdout)}
  catch(error){
    child.stdout.destroy();
    const code=await end;
    if(code!==0){
      let reason;
      try{reason=JSON.parse(message).error}catch{}
      throw Error(typeof reason==='string'&&/^[A-Z_]{2,64}$/.test(reason)?reason:'CHECK_PIXEL_INPUTS');
    }
    throw error;
  }
  requireValue(await end===0,'CHECK_PIXEL_INPUTS');
  return {...output,ms:Number((performance.now()-start).toFixed(3))};
}
