import {test} from 'node:test';
import assert from 'node:assert/strict';
import {checkRequest,accept,groupTables,probe} from '../skills/jarvis-io/web/extension/auto-worker.mjs';
import {readFileSync} from 'node:fs';

test('a single tab owns all requested tables at one URL, retaining original order',()=>{
  const a='https://example.org/report',b='https://example.org/other';
  assert.deepEqual(groupTables([{url:a,index:2},{url:b,index:1},{url:a,index:1}]),[
    {url:a,items:[{index:2,position:0},{index:1,position:2}]},
    {url:b,items:[{index:1,position:1}]}]);
});

test('automatic reading accepts exact origins only',()=>{
  const testURL=(url,index=1)=>checkRequest({url,index},['https://example.org']);
  testURL('https://example.org/data');
  for(const url of ['https://example.org/page#hash','https://example.org/?x','https://example.org:443/data',
    'http://example.org/','https://user@example.org/','https://a.example.org/','chrome://settings/',
    'https://example.org.attacker.net/','file:///inside'])assert.throws(()=>testURL(url));
  for(const value of [0,31,true])assert.throws(()=>testURL('https://example.org/',value));
});

test('probe only checks exact paired grants without opening pages',async()=>{
  const a='https://example.org',b='https://example.net',calls=[];
  const api={runtime:{getManifest:()=>({version:'20.1.0'})},permissions:{
    contains:async request=>{calls.push(request.origins[0]);return request.origins[0]===a+'/*'}
  }};
  const result=await probe({op:'status',sites:[a,b]},[a,b],api);
  assert.deepEqual(result,{version:'20.1.0',granted:[true,false]});
  assert.deepEqual(calls,[a+'/*',b+'/*']);
  for(const sites of [[a,a],[],['https://unselected.org'],[a+'/personal']])
    await assert.rejects(probe({op:'status',sites},[a,b],api));
  assert.equal(calls.length,2);
});
test('wrong origin, frame and private contexts cannot request a table',()=>{
  const origin='http://127.0.0.1:51510';
  const base={url:origin+'/jarvis-io/'+'f'.repeat(48),origin,frameId:0,tab:{id:2}};
  for(const props of [{origin:'http://localhost:51510'},{url:origin+'/not-jarvis'},
    {frameId:1},{tab:{id:2,incognito:true}},{tab:null},{url:origin+'/jarvis-io/short'}]){
    let closed=false;
    accept({name:'jarvis-local-v1',sender:{...base,...props},disconnect(){closed=true}});
    assert.ok(closed);
  }
});
test('no tab enumeration, arbitrary code, history, cookies or debugger support',()=>{
  const src=readFileSync(new URL('../skills/jarvis-io/web/extension/auto-worker.mjs',import.meta.url),'utf8');
  assert.doesNotMatch(src,/eval\(|tabs\.query|tabs\.update|chrome\.(?:cookies|history|debugger)|allFrames|active:true/);
  assert.match(src,/tabs.create\(\{active:false,url\}\)/);
});
