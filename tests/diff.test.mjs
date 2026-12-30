import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {Readable} from 'node:stream';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {resolve} from 'node:path';
import {comparePixels} from '../skills/jarvis-io/windows/scripts/changes.mjs';
import {summarizeStream} from '../skills/jarvis-io/scripts/difference.mjs';
import {scalar} from '../bench/diff_pixels.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const cli=resolve(root,'jarvis.mjs');
const single={id:'demo',crop:[0,0,7,1],visible_pixels:7,tolerance:8,expect:'changed'};
function packed(area=single){
  const raw=Buffer.from(JSON.stringify({size:[47,27],regions:[area]}));
  const length=Buffer.alloc(4);length.writeUInt32LE(raw.length);
  return Buffer.concat([length,raw]);
}

test('SIMD counts original changes independently of the inclusive channel cutoff',()=>{
  let seed=1837;
  const next=()=>seed=(Math.imul(seed,1664525)+1013904223)>>>0;
  for(const [w,h] of [[1,1],[2,3],[3,4],[4,5],[7,33],[16,31],[32,32],[513,171],[1,65536],[32768,3]]){
    const a=Buffer.alloc(w*h*4),b=Buffer.alloc(a.length);
    for(let j=0;j<a.length;j++){a[j]=next()>>>24;b[j]=next()%8?a[j]:next()>>>24}
    const cleanA=a.slice().toString('hex'),cleanB=b.slice().toString('hex');
    for(const tolerance of [0,1,2,6,38,64,120,224,254,255]){
      const baseline=scalar(a,b,w,h,tolerance);
      assert.deepEqual(comparePixels(a,b,w,h,tolerance),baseline);
      assert.deepEqual(comparePixels(b,a,w,h,tolerance),baseline);
    }
    assert.equal(a.toString('hex'),cleanA);assert.equal(b.toString('hex'),cleanB);
  }
});

test('every lane, RGB and alpha, unaligned starts, threshold edge and scalar tail',()=>{
  for(let n=1;n<=35;n++){
    for(let k=0;k<n*4;k++){
      const a=new Uint8Array(4*n+3).fill(90).subarray(3),b=a.slice();
      b[k]=97;
      assert.deepEqual(comparePixels(a,b,n,1,7),{changedPixels:0,rawChangedPixels:1,box:null});
      assert.deepEqual(comparePixels(a,b,n,1,6),{changedPixels:1,rawChangedPixels:1,box:[k>>2,0,1,1]});
    }
  }
  for(const bad of [-1,256,1.2,NaN,true,null])assert.throws(()=>comparePixels(new Uint8Array(4),new Uint8Array(4),1,1,bad));
});

test('fixed staging bounds and tail do not write past selected data',()=>{
  const src=readFileSync(resolve(root,'skills/jarvis-io/windows/scripts/changes.mjs'),'utf8');
  const mod=new WebAssembly.Module(Buffer.from(/^const CORE = '([^']+)';/m.exec(src)[1],'base64'));
  const {memory,applyThreshold}=new WebAssembly.Instance(mod).exports;
  const stage=new Uint8Array(memory.buffer);
  for(const args of [[0,1],[32769,1],[-1,4],[1,-3],[2,256]])assert.throws(()=>applyThreshold(...args),WebAssembly.RuntimeError);
  stage.fill(9);stage.fill(18,131072);
  assert.equal(applyThreshold(13,9),13);
  assert.equal(stage[131072+13*4-1],9);assert.equal(stage[131072+13*4],18);
  assert.equal(stage[6],9);
});

test('sliced worker packets; withheld pixels; global box on translated regions',async()=>{
  for(const size of [1,2,3,4,7,77,1024]){
    const payload=Buffer.alloc(56);payload[28+4]=9;payload[28+26]=8;
    const data=Buffer.concat([packed({...single,crop:[5,4,7,1]}),payload]);
    const parts=[];
    for(let i=0;i<data.length;i+=size)parts.push(data.subarray(i,i+size));
    const result=await summarizeStream(Readable.from(parts));
    assert.deepEqual(result.regions[0].box,[6,4,1,1]);
    assert.equal(result.regions[0].raw_changed_pixels,2);
    assert.equal(result.regions[0].changed_pixels,1);
    assert.equal(result.regions[0].matched,true);
    assert.equal(result.semantic_result_checked,false);
  }
  const hidden=await summarizeStream(Readable.from([packed({...single,visible_pixels:0})]));
  assert.equal(hidden.regions[0].status,'masked');
  assert.equal(hidden.regions[0].matched,false);
  assert.deepEqual(hidden.review,['demo']);
  const noise=Buffer.alloc(56);noise[28+4]=8;
  const result=await summarizeStream(Readable.from([packed({...single,expect:'same'}),noise]));
  assert.equal(result.regions[0].matched,false);
  assert.equal(result.regions[0].status,'below_threshold');
  assert.deepEqual(result.review,['demo']);
});

test('no success on partial reads, extra bytes or bogus geometry',async()=>{
  for(const buf of [Buffer.alloc(1),packed(),Buffer.concat([packed(),Buffer.alloc(57)]),
                    packed({...single,crop:[41,2,7,1]}),packed({...single,tolerance:65536}),
                    packed({...single,id:'<secret>'}),packed({...single,visible_pixels:8})]){
    await assert.rejects(summarizeStream(Readable.from([buf])));
  }
});

test('public CLI decodes a masked selection without sending pixels, path or portal commands',()=>{
  const image=resolve(root,'examples/markers.png');
  const command=(plan,after=image)=>spawnSync(process.execPath,[cli,'diff',image,after,'-'],
    {windowsHide:true,timeout:15000,encoding:'utf8',input:JSON.stringify(plan)});
  const plan={regions:[{id:'public',all:true,expect:'same'}],masks:[[0,0,12,12],[4,4,12,12]]};
  const result=command(plan);
  assert.equal(result.status,0,result.stderr);
  const report=JSON.parse(result.stdout);
  assert.equal(report.regions[0].masked_pixels,224);
  assert.equal(report.regions[0].matched,true);
  assert.ok(!result.stdout.includes(image)&&!result.stdout.includes('base64'));
  const changed=command(plan,resolve(root,'examples/plot.png'));
  assert.notEqual(changed.status,0);
  assert.equal(JSON.parse(changed.stderr).error,'COMPARE_DIMENSIONS_DIFFER');
  assert.equal(changed.stdout,'');
  assert.notEqual(command({...plan,path:image}).status,0);
  assert.notEqual(command(plan,'--execute').status,0);
});
