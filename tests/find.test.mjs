import {test} from 'node:test';
import assert from 'node:assert/strict';
import {writeFileSync,mkdtempSync,realpathSync,rmSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {searchScope} from '../skills/jarvis-io/scripts/find.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const term=(id,text,match='contains')=>({id,text,match});
const source=(id,segments)=>({id,scope:'lines',segments:segments.map((text,i)=>[{line:i+10},text])});

test('SIMD and JS agree across multi-byte segments and original positions',async()=>{
  const segments=['large '.repeat(3500),'한 줄 📊 표','동일 동일','0','00','0','1,000','끝'];
  const scope={sources:[source('copy',segments),source('also',segments)],mode:'literal',
    terms:[term('a','표'),term('b','0','entire'),term('c','1','entire'),term('d','동일')]};
  const exact=await searchScope(scope,{backend:'js'});
  const fast=await searchScope(scope,{backend:'wasm-simd'});
  assert.deepEqual(exact.terms,fast.terms);
  assert.equal(fast.sources[1].same_selection_as,'copy');
  assert.deepEqual(fast.terms[0].results[0].locations,[{line:11,offset_utf16:7}]);
  assert.equal(fast.terms[1].results[0].status,'multiple');
  assert.deepEqual(fast.terms[1].results[0].locations.map(x=>x.line),[13,15]);
  assert.equal(fast.terms[2].results[0].status,'missing');
  assert.deepEqual(fast.terms[3].results[0].locations.map(x=>x.offset_utf16),[0,3]);
  assert.ok(!JSON.stringify(fast).includes('한 줄'));
});

test('identical selected text reuses offsets, never source locators or origin',async()=>{
  const a={id:'alpha',scope:'lines',segments:[[{line:12},'새 📊 문구'],[{line:15},'문구']]};
  const b={id:'beta',scope:'select',segments:[[{row:21,column:3},'새 📊 문구'],[{row:22,column:4},'문구']]};
  const scope={mode:'literal',sources:[a,b],terms:[term('p','문구'),term('q','문구','entire'),
    term('repeat','문구'),term('e','📊')]};
  for(const backend of ['js','wasm-simd']){
    const {sources,terms}=await searchScope(scope,{backend});
    assert.equal(sources[1].same_selection_as,'alpha');
    assert.deepEqual(terms[0].results,terms[2].results);
    assert.equal(terms[1].results[0].status,'unique');
    assert.deepEqual(terms[1].results[1].locations,[{row:22,column:4,offset_utf16:0}]);
    assert.deepEqual(terms[0].results[0].locations,[{line:12,offset_utf16:5},{line:15,offset_utf16:0}]);
    assert.deepEqual(terms[3].results[1].locations,[{row:21,column:3,offset_utf16:2}]);
    assert.notEqual(terms[0].results,terms[2].results);
  }
  const malformed=source('malformed',['새 📊 문구\n문구']);
  await assert.rejects(searchScope({...scope,sources:[a,malformed]}),/BAD_SEARCH_SEGMENT/);
});

test('CLI replica of a second selection preserves the second location',t=>{
  const dir=mkdtempSync(join(realpathSync(tmpdir()),'jarvis-find-'));
  t.after(()=>rmSync(dir,{force:true,recursive:true}));
  const file=join(dir,'in.txt');
  writeFileSync(file,'skip\n보류\n보류');
  const sources=['a','b','c'].map((id,i)=>({id,origin:id,lines:i?[3,3]:[2,2]}));
  const r=spawnSync(process.execPath,[join(root,'jarvis.mjs'),'find','-',
    ...sources.flatMap(s=>['--source',s.id,file])],{windowsHide:true,encoding:'utf8',
    input:JSON.stringify({sources,terms:[term('p','보류')]})});
  assert.equal(r.status,0,r.stderr);
  const {terms,sources:meta}=JSON.parse(r.stdout);
  assert.deepEqual(terms[0].results.map(x=>x.locations[0].line),[2,3,3]);
  assert.deepEqual(meta.map(x=>x.origin),['a','b','c']);
  assert.equal(meta[2].same_file_as,'a');
  assert.equal(meta[2].same_selection_as,'a');
  assert(!r.stdout.includes('보류')&&!r.stdout.includes('skip')&&!r.stdout.includes('selection_ref'));
});

test('context does not break surrogate pairs or stitch separate cells together',async()=>{
  const scope={mode:'literal',sources:[source('a',['intro 😀yes🎈 end','C','D','sensitive'])],
               terms:[term('yes','yes'),term('joined','CD')]};
  const output=await searchScope(scope,{context:1});
  assert.deepEqual(output.terms[0].results[0].locations[0].context,
    {text:'😀yes🎈',leadingCut:true,trailingCut:true});
  assert.equal(output.terms[1].results[0].status,'missing');
  assert.ok(!JSON.stringify(output).includes('sensitive'));
  for(const context of [-1,97,1.1,true])await assert.rejects(searchScope(scope,{context}));
});

test('explicit file selection, normalized matching and no hidden paths through CLI',t=>{
  const dir=mkdtempSync(join(realpathSync(tmpdir()),'jarvis-find-'));
  t.after(()=>rmSync(dir,{force:true,recursive:true}));
  const file=join(dir,'비공개 이름.txt');
  writeFileSync(file,'outside\n서울   접수'.normalize('NFD')+'\n데이터\noutside');
  const data={sources:[{id:'a',lines:[2,3]},{id:'b',lines:[2,2]}],
    terms:[term('target','서울 접수','entire'),term('out','outside')],mode:'nfc_spaces'};
  const invoke=(opts,extras=[])=>spawnSync(process.execPath,[join(root,'jarvis.mjs'),'find','-',
      '--source','a',file,'--source','b',file,...extras],
      {cwd:dir,encoding:'utf8',windowsHide:true,input:JSON.stringify(opts),timeout:11000});
  const result=invoke(data);
  assert.equal(result.status,0,result.stderr);
  const response=JSON.parse(result.stdout);
  assert.equal(response.sources[1].same_file_as,'a');
  assert.equal(response.sources[1].same_selection_as,undefined);
  assert.ok(response.terms[0].results.every(x=>x.status==='unique'&&x.locations[0].line===2));
  assert.ok(response.terms[1].results.every(x=>x.status==='missing'));
  assert.ok(!result.stdout.includes('비공개')&&!result.stdout.includes('서울'));
  const original=JSON.parse(invoke({...data,mode:'literal'}).stdout);
  assert.equal(original.terms[0].results[0].status,'missing');
  for(const extra of [['--context','99'],['--context','0'],['--context','3','--context','2'],['--shell','open']]){
    const bad=invoke(data,extra);assert.notEqual(bad.status,0);
    assert.equal(bad.stdout,'');assert.ok(!bad.stderr.includes('비공개'));
  }
});
