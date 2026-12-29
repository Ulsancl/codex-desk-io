import test from 'node:test';
import assert from 'node:assert/strict';
import {changes} from '../skills/win-io/scripts/changes.mjs';

test('every SIMD lane, RGB/alpha and tail element',()=>{
  for(let w=1;w<=13;w++){
    const before=new Uint8Array(4*w*2);
    for(let i=0;i<w*8;i++){
      const after=before.slice();
      after[i]=255;
      assert.deepEqual(changes(before,after,w,2),{
        changedPixels:1,box:[Math.floor(i/4)%w,i>=4*w?1:0,1,1]});
    }
  }
});
test('first/last rows across memory blocks and unaligned buffers',()=>{
  for(const [w,h] of [[1920,73],[32768,2],[613,201],[1,65537]]){
    const a=new Uint8Array(w*h*4+3).subarray(3), b=a.slice();
    b[1]=25;b[b.length-1]=3;
    assert.deepEqual(changes(a,b,w,h),{changedPixels:2,box:[0,0,w,h]});
    assert.deepEqual(changes(b,b,w,h),{changedPixels:0,box:null});
    assert.deepEqual(changes(a,b.fill(1),w,h),{changedPixels:w*h,box:[0,0,w,h]});
  }
});
test('rejects unusable buffers and dimensions',()=>{
  const p=new Uint8Array(4);
  for(const w of [0,-1,1.5,32769,Infinity,2])assert.throws(()=>changes(p,p,w,1));
  assert.throws(()=>changes(p,p.slice(1),1,1));
});
