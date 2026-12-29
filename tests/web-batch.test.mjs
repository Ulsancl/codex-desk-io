import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

// Execute the two published snippets, including the page callback. No browser.
const snippet=name=>readFileSync(new URL('../skills/jarvis-io/web/references/'+name+'.md',import.meta.url),'utf8')
  .split(/```js\r?\n/)[1].split(/\r?\n```/)[0];
const {readSources,bindWebIO}=runInNewContext(
  snippet('guard')+'\n'+snippet('research')+'\n;({readSources,bindWebIO})',{}, {timeout:500});
const json=value=>JSON.parse(JSON.stringify(value));
function sample(id,phrases=['마감']) {
  const state={address:'https://example.test/'+id+'?token=secret',title:'내부용 '+id,
    body:'마감 10일\n대상 12세 이상\n행사 🎈🎈',urls:0,titles:0,reads:0,queries:[]};
  const tab={id,
    url:async()=>{state.urls++;await state.onUrl?.();return state.address},
    title:async()=>{state.titles++;return state.title},
    playwright:{evaluate:async(fn,input)=>{
      state.reads++;
      state.queries.push(...(input.queries??[]));
      await state.before?.();
      const document={URL:state.address,title:state.domTitle??state.title,contentType:state.mime,body:{innerText:state.body}};
      const parts=runInNewContext('('+fn.toString()+')(input)',{document,input},{timeout:500});
      await state.after?.();
      return parts;
    }}};
  return {state,request:{public:true,tab,address:state.address,title:state.title,phrases}};
}

test('plain text title fallback is scoped to already verified query-free HTTPS .txt sources',async()=>{
  const {state,request}=sample('tab');
  state.address=request.address='https://example.test/data.txt';
  state.title=request.title='example.test/data.txt';
  state.mime='text/plain';state.domTitle='';
  const io=await bindWebIO(request.tab,state.address,{expectedTitle:state.title});
  assert.deepEqual(json(await io.passages(['마감'])),['마감 10일']);
  state.mime='text/html';
  await assert.rejects(io.passages(['마감']),/Page changed/);
  state.mime='text/plain';state.domTitle='other';
  await assert.rejects(io.passages(['마감']),/Page changed/);
  state.domTitle='';
  state.address+='?token=secret';state.title+='?token=secret';
  const bad=await bindWebIO(request.tab,state.address,{expectedTitle:state.title});
  await assert.rejects(bad.passages(['마감']),/Page changed/);
});
test('numericRows preserves precision and fails closed on malformed, excessive or stale results',async()=>{
  const {state,request}=sample('num');
  Object.assign(state,{address:'https://example.test/monthly.txt',title:'example.test/monthly.txt',mime:'text/plain',
    domTitle:'',body:'# note\n2023 12 0 412.34\n2024 01 0 422.80\n2024 02 0 424.55'});
  const io=await bindWebIO(request.tab,state.address,{expectedTitle:state.title});
  const plan={public:true,yearFrom:2024,yearTo:2024,columns:[1,3]};
  assert.deepEqual(json(await io.numericRows(plan)),[['01','422.80'],['02','424.55']]);
  for(const options of [{public:false},{columns:[1,1]},{columns:[-1]},{yearTo:2023},{maxRows:0}])
    await assert.rejects(io.numericRows({...plan,...options}),/Invalid/);
  await assert.rejects(io.numericRows({...plan,maxRows:1}),/Check table/);
  state.body+='\n2024 03 0 =5+4';
  await assert.rejects(io.numericRows(plan),/Check table/);
  state.after=()=>{state.title='next'};
  await assert.rejects(io.numericRows(plan),/Page changed/);
});

test('same tab and normalized phrases read once, mapped back without titles or signed links',async()=>{
  const a=sample('a',['마감','대상']), b=sample('b',['마감']);
  const results=json(await readSources([a.request,b.request,{...a.request,phrases:[' 대상 ','마감']}]));
  assert.equal(a.state.reads,1);
  assert.deepEqual(a.state.queries,['마감','대상']);
  assert.equal(b.state.reads,1);
  assert.deepEqual(results.map(r=>r.source),[1,2,3]);
  assert.deepEqual(results[2].parts.map(x=>x.text),['대상 12세 이상','마감 10일']);
  assert.deepEqual(results[1].parts[0].sameTextAs,[1,1]);
  assert.deepEqual(results[2].parts[0].sameTextAs,[1,2]);
  assert.equal(results[2].sameAddressAs,1);
  assert.equal(results[2].observedAt,results[0].observedAt);
  assert.ok(Number.isFinite(Date.parse(results[1].observedAt)));
  assert.doesNotMatch(JSON.stringify(results),/secret|내부용|example\.test/);
});
test('distinct tabs at the same address remain separate and subsequent reads are fresh',async()=>{
  const a=sample('a'), b=sample('b');
  b.request.address=b.state.address=a.state.address;
  b.state.body='마감 19일';
  const rows=await readSources([a.request,b.request]);
  assert.equal(rows[1].sameAddressAs,1);
  assert.equal(rows[1].parts[0].text,'마감 19일');
  assert.equal(rows[1].parts[0].sameTextAs,undefined);
  a.state.body='마감 13일';
  assert.equal((await readSources([a.request]))[0].parts[0].text,'마감 13일');
  assert.equal(a.state.reads,2);
});
test('truncated identical prefixes do not imply identical evidence, Unicode stays intact',async()=>{
  const a=sample('a',['행사']), b=sample('b',['행사']);
  b.state.body='행사 🎈23';
  const rows=await readSources([a.request,b.request],{limit:4});
  for (const row of rows) assert.deepEqual(json(row.parts),[{text:'행사 🎈',truncated:true}]);
});
test('one ambiguous or missing phrase withholds the whole source while independent results survive',async()=>{
  const a=sample('a',['대상','마감']), b=sample('b',['대상','정원']), c=sample('c');
  a.state.body+='\n마감 11일';
  const rows=json(await readSources([a.request,b.request,c.request,{...a.request,phrases:['대상']}]));
  assert.deepEqual(rows.map(r=>r.status),['unresolved','unresolved','ok','unresolved']);
  for(const i of [0,1,3]) assert.equal('parts' in rows[i],false);
});
test('all invalid plans are rejected before the first tab call',async()=>{
  const {request,state}=sample('a');
  for (const delta of [
    {public:false},{public:undefined},{title:''},{tab:{playwright:{}}},{tab:{...request.tab}},
    {address:'file:///data'},{address:'https://u:p@example.test/'},{address:'https://example.test/\\foo'},
    {phrases:[]},{phrases:['']},{phrases:['x'.repeat(101)]},{phrases:Array(9).fill('대상')},
    {phrases:Array.from({length:8},(_,i)=>String(i))},
  ]) await assert.rejects(readSources([request,{...request,...delta}]));
  for (const options of [{parallel:0},{parallel:5},{limit:241},{parallel:1.5},{limit:0}])
    await assert.rejects(readSources([request],options));
  for (const list of [[],Array(13).fill(request)]) await assert.rejects(readSources(list));
  assert.equal(state.urls+state.titles+state.reads,0);
});
test('title and URL drift before, inside, and after evaluation discard the source',async()=>{
  for (const key of ['title','address']) for (const phase of ['start','before','after']) {
    const {request,state}=sample('a');
    if (phase==='start') state[key]+='changed';
    else state[phase]=()=>{state[key]+='changed'};
    assert.deepEqual(json(await readSources([request])),[{source:1,status:'changed'}]);
    if (phase==='start') assert.equal(state.reads,0);
  }
});
test('concurrency cap holds with out-of-order completions and queued plans cannot be retargeted',async()=>{
  const pages=Array.from({length:12},(_,i)=>sample(i));
  let peak=0,active=0,release;
  const first=new Promise(resolve=>{release=resolve});
  for (const [i,{state}] of pages.entries()) {
    state.before=async()=>{
      peak=Math.max(peak,++active);
      if (i===0) await first;
      if (i===3) release();
      active--;
    };
  }
  const run=readSources(pages.map(x=>x.request),{parallel:2});
  pages[11].request.phrases[0]='다른 검색어';
  await assert.rejects(readSources([pages[1].request]),/progress/);
  const rows=await run;
  assert.equal(peak,2);
  assert.ok(rows.every((row,i)=>row.source===i+1&&row.status==='ok'));
  assert.deepEqual(pages[11].state.queries,['마감']);
});
test('access and tool failures propagate intact and halt queued and in-flight reads',async()=>{
  for (const reason of [Error('Approval required'),Error('Page changed'),Error('Check target')]) {
    const a=sample('a'),b=sample('b'),c=sample('c');
    a.state.onUrl=()=>{throw reason};
    b.state.onUrl=()=>new Promise(resolve=>setImmediate(resolve));
    await assert.rejects(readSources([a.request,b.request,c.request],{parallel:2}),e=>e===reason);
    assert.equal(c.state.urls,0);
    assert.equal(b.state.titles+b.state.reads,0);
    assert.equal(a.state.urls,1);
  }
});
test('guard replacement cancels the old read without disposing a newer handle',async()=>{
  const {state,request}=sample('a');
  let fresh;
  state.after=async()=>{fresh=await bindWebIO(request.tab,request.address)};
  await assert.rejects(readSources([request]),/Inspect again/);
  state.after=undefined;
  assert.deepEqual(json(await fresh.passages(['마감'])),['마감 10일']);
  fresh.dispose();
});
test('tab identity drift or lost evaluation support never changes the read path',async()=>{
  const {state,request}=sample('a');
  state.after=()=>{request.tab.id='new'};
  await assert.rejects(readSources([request]),/Inspect again/);
  const b=sample('b');
  b.state.onUrl=()=>{delete b.request.tab.playwright.evaluate};
  await assert.rejects(readSources([b.request]),/unavailable/);
  assert.equal(b.state.reads,0);
});
