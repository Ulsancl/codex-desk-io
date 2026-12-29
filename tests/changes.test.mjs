import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {changes} from '../skills/jarvis-io/windows/scripts/changes.mjs';

test('every SIMD lane, RGB/alpha and tail element',()=>{
  for(const w of [1,2,3,4,5,7,8,13,15,16,17,31,32,33,47,48,49,63,64,65]){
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
test('scattered changes agree with a byte-by-byte reference on odd widths',()=>{
  let seed=2027;
  const next=()=>seed=(Math.imul(seed,1664525)+1013904223)>>>0;
  for(const w of [1,3,15,16,17,31,32,33,47,48,49,63,64,65,613,1919,32767,32768]){
    const h=2*Math.floor(32768/w)+3;
    const a=Buffer.alloc(4*w*h+5).subarray(5),b=new Uint8Array(a.length+1).subarray(1);
    let n=0,l=w,t=h,r=0,d=0;
    for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++){
      let changed=false;
      for(let c=0;c<4;c++,i++){
        a[i]=next()>>>24;
        b[i]=next()<0x10000000?a[i]^255:a[i];
        changed ||= a[i]!==b[i];
      }
      if(changed){n++;l=Math.min(l,x);r=Math.max(r,x+1);t=Math.min(t,y);d=y+1}
    }
    const expected={changedPixels:n,box:n?[l,t,r-l,d-t]:null};
    assert.deepEqual(changes(a,b,w,h),expected);
    assert.deepEqual(changes(b,a,w,h),expected);
  }
});

test('equal blocks between changes, partial last block and one-pixel column',()=>{
  for(const w of [1,49,1280,32768]){
    const rows=Math.floor(32768/w), h=4*rows+1;
    const a=new Uint8Array(w*h*4),b=a.slice();
    const left=Math.floor(w/4),right=w-1-left;
    b[(rows*w+right)*4+3]=13;
    b[((h-1)*w+left)*4]=9;
    assert.deepEqual(changes(a,b,w,h),{changedPixels:2,box:[left,rows,right-left+1,h-rows]});
    b.fill(0);
    assert.deepEqual(changes(a,b,w,h),{changedPixels:0,box:null});
  }
});

test('maximum image size and pixel count',()=>{
  const w=4096,h=4096,a=new Uint8Array(w*h*4), b=a.slice().fill(255);
  assert.deepEqual(changes(a,b,w,h),{changedPixels:w*h,box:[0,0,w,h]});
  assert.throws(()=>changes(a,b,w,h+1));
});

test('embedded assembly has fixed memory, no imports and strict block bounds',()=>{
  const source=readFileSync(new URL('../skills/jarvis-io/windows/scripts/changes.mjs',import.meta.url),'utf8');
  const data=Buffer.from(/^const CORE = '([^']+)';/m.exec(source)[1],'base64');
  const mod=new WebAssembly.Module(data);
  assert.deepEqual(WebAssembly.Module.imports(mod),[]);
  const {block,memory}=new WebAssembly.Instance(mod).exports;
  assert.equal(memory.buffer.byteLength,262144);
  assert.throws(()=>memory.grow(1),RangeError);
  for(const args of [[0,1],[1,0],[1,-1],[-1,1],[1,32769],[32769,1],[181,182],[65536,65536]])
    assert.throws(()=>block(...args),WebAssembly.RuntimeError);
  const bytes=new Uint8Array(memory.buffer);
  assert.deepEqual(block(32,1024),[0,32,1024,0,0]);
  bytes[bytes.length-1]=255;
  assert.deepEqual(block(32,1024),[1,31,1023,32,1024]);
  assert.deepEqual(block(1,32768),[1,0,32767,1,32768]);
});
