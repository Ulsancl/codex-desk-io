import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
// Run the actual skill snippet against synthetic tabs only.
const doc=readFileSync(new URL('../skills/jarvis-io/web/references/guard.md',import.meta.url),'utf8');
const snippet=doc.split(/```js\r?\n/)[1].split(/\r?\n```/)[0];
const bind=runInNewContext(snippet+'\nbindWebIO;',Object.create(null),{timeout:500});
const url='https://example.com/data';
function sample(){
  const s={url,title:'업무',row:'A',quantity:12,enabled:true,count:1,visible:true,pressed:false,events:[],text:'비공개 접두사   원하는   문구 뒤의 텍스트'};
  const loc={
    count:async()=>s.count,isVisible:async()=>s.visible,isEnabled:async()=>s.enabled,
    innerText:async()=>s.text,getAttribute:async name=>name==='aria-pressed'?String(s.pressed):null,
    click:async()=>{s.events.push('click');if(s.fail)throw Error('unknown outcome')},
    press:async k=>{s.events.push(k);s.pressed=!s.pressed},
    fill:async text=>s.events.push(text)
  };
  const role=(r,opts)=>{
    assert.equal(opts.exact,true);
    if (r==='row')return {getByRole:role,count:async()=>Number(s.row===opts.name),isVisible:async()=>true};
    return loc;
  };
  const tab={url:async()=>s.url,title:async()=>s.title,playwright:{getByText:()=>loc,getByRole:role}};
  return {tab,s,loc,scope:()=>s.row==='A'&&s.quantity===12};
}
test('reject mixed destination and privileged schemes before reading',async()=>{
  const {tab,s}=sample();
  await assert.rejects(bind(tab,url+'2'),/destination/);
  for(const bad of ['file:///private','javascript:alert(1)','chrome://extensions','https://user:pass@example.com/']){
    s.url=bad;await assert.rejects(bind(tab,bad),/destination/);
  }
});
test('reads real phrase only and respects limits',async()=>{
  const {tab}=sample(), io=await bind(tab,url);
  assert.equal(await io.read('원하는 문구',6),'원하는 문구');
  await assert.rejects(io.read('누락'));
  for(const n of [0,1.5,501]) await assert.rejects(io.read('원하는',n));
});
test('ambiguous, hidden, disabled, and missing targets veto input',async()=>{
  for(const state of [{count:2},{count:0},{visible:false},{enabled:false}]){
    const {tab,s,scope}=sample(), io=await bind(tab,url);
    Object.assign(s,state);await assert.rejects(io.prepare('button','저장',scope));
    assert.deepEqual(s.events,[]);
  }
});
test('same URL and title cannot hide changing account, row or selection',async()=>{
  for (const delta of [{row:'C'},{quantity:2},{url:url+'2'},{title:'결제'},{count:2},{visible:false},{enabled:false}]){
    const {tab,s,scope}=sample(), io=await bind(tab,url);
    const run=await io.prepare('button','저장',scope);
    Object.assign(s,delta);await assert.rejects(run('click'));
    assert.deepEqual(s.events,[]);
  }
});
test('row scoped actions cannot silently switch parent',async()=>{
  const {tab,s}=sample(),io=await bind(tab,url);
  const run=await io.prepare('button','수정',async loc=>await loc.isEnabled(),{role:'row',name:'A'});
  s.row='C';await assert.rejects(run('click'));assert.equal(s.events.length,0);
});
test('no verifier or nonboolean verifier stops',async()=>{
  const {tab}=sample(),io=await bind(tab,url);
  for(const verify of [undefined,()=>1,async()=>false]) await assert.rejects(io.prepare('button','저장',verify));
});
test('single action only, with foreground-independent tab scope',async()=>{
  const {tab,s,scope}=sample(), io=await bind(tab,url);
  const run=await io.prepare('button','저장',scope);
  assert.deepEqual(s.events,[]);
  const results=await Promise.allSettled([run('click'),run('click')]);
  assert.equal(results.filter(x=>x.status==='fulfilled').length,1);assert.deepEqual(s.events,['click']);
});
test('unknown side effect never silently retried',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  const run=await io.prepare('button','저장',scope);s.fail=true;
  await assert.rejects(run('click'),/unknown outcome/);
  s.fail=false;await assert.rejects(run('click'));assert.deepEqual(s.events,['click']);
});
test('newer preparation and explicit invalidation revoke action',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  const a=await io.prepare('button','첫 번째',scope), b=await io.prepare('button','두 번째',scope);
  await assert.rejects(a('click'));io.invalidate();await assert.rejects(b('click'));
  assert.deepEqual(s.events,[]);
});
test('text and submit stay separate, no implicit newline',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  const fresh=()=>io.prepare('textbox','수량',scope);
  await assert.rejects((await fresh())('fill','2\n'));
  const fill=await fresh();await fill('fill','2');await assert.rejects(fill('press','Enter'));
  assert.deepEqual(s.events,['2']);
});
test('toggle only when observed state matches',async()=>{
  const {tab,s}=sample(),io=await bind(tab,url);
  const ready=()=>io.prepare('button','Mute',async l=>await l.getAttribute('aria-pressed')==='false');
  await (await ready())('press','Space'); assert.equal(s.pressed,true);
  await assert.rejects(ready());assert.deepEqual(s.events,['Space']);
});
test('query or fragment @ is not a credential; userinfo is rejected',async()=>{
  const {tab,s}=sample();
  for(const address of ['https://example.com?mail=test@example.com','https://example.com#@help']){
    s.url=address;assert.ok(await bind(tab,address));
  }
  for(const address of ['https://u@example.com','https://u:p@example.com/?ref=ok','https://@example.com/']){
    s.url=address;await assert.rejects(bind(tab,address));
  }
});
test('rebind invalidates old handle, including a new wrapper for same tab ID',async()=>{
  const {tab,s,scope}=sample();tab.id='sample-1';
  const a=await bind(tab,url), old=await a.prepare('button','저장',scope);
  const b=await bind({...tab},url);
  await assert.rejects(old('click'));await assert.rejects(a.prepare('button','저장',scope));
  await (await b.prepare('button','저장',scope))('click');
  assert.deepEqual(s.events,['click']);
});
test('pending click blocks preparation or rebind on this tab only',async()=>{
  const {tab,s,scope,loc}=sample(),io=await bind(tab,url);
  let started,finish;
  const entered=new Promise(r=>{started=r}),done=new Promise(r=>{finish=r});
  loc.click=async()=>{s.events.push('sent');started();await done};
  const run=await io.prepare('button','저장',scope);
  const task=run('click'); await entered;
  try{
    await assert.rejects(io.prepare('button','저장',scope),/progress/);
    await assert.rejects(bind(tab,url),/progress/);
    const independent=sample();assert.ok(await bind(independent.tab,url));
  }finally{finish();await task}
  assert.deepEqual(s.events,['sent']);
});
test('page or row changed while verifying cannot be used',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  let switchNow=false;
  tab.title=async()=>{if(switchNow) s.row='C';return s.title};
  const run=await io.prepare('button','저장',scope);
  switchNow=true;await assert.rejects(run('click'));assert.deepEqual(s.events,[]);
});
test('batch passages verified with one pair of boundary checks',async()=>{
  const {tab,s,loc}=sample();let calls=0;
  tab.url=async()=>{calls++;return s.url};tab.title=async()=>{calls++;return s.title};
  tab.playwright.getByText=phrase=>({...loc,innerText:async()=>'앞 '+phrase+' 끝'});
  const io=await bind(tab,url);calls=0;
  const output=await io.readMany(['항목A','항목B','항목C'],3);
  assert.deepEqual([...output],['항목A','항목B','항목C']);assert.equal(calls,4);
  await assert.rejects(io.readMany([],10));
});
test('one failed passage prevents a partial or misleading comparison',async()=>{
  const {tab,s}=sample(),io=await bind(tab,url);
  await assert.rejects(io.readMany(['원하는 문구','누락']));
  s.text='한글 🚀 실험'; assert.equal(await io.read('한글',4),'한글 🚀');
});
test('return confirmation separately from action dispatch, no accidental success',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  const after=async l=>await l.getAttribute('aria-pressed')==='true';
  const fresh=()=>io.prepare('button','Mute',scope);
  assert.equal((await (await fresh())('click',undefined,after)).verified,false);
  assert.equal((await (await fresh())('press','Space',after)).verified,true);
  assert.equal((await (await fresh())('click')).verified,false);
  assert.equal(s.events.length,3);
});
test('validation drift during a read cancels all passages',async()=>{
  const {tab,s,loc}=sample(),io=await bind(tab,url);
  loc.innerText=async()=>{s.url+='/moved';return s.text};
  await assert.rejects(io.readMany(['원하는 문구']),/changed/);
});
test('replacement in last metadata check cancels a pending action',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  const run=await io.prepare('button','저장',scope);
  let i=0;
  tab.title=async()=>{if(++i===2)s.row='C';return s.title};
  await assert.rejects(run('click'));assert.deepEqual(s.events,[]);
});
test('disposal does not close a user tab or revoke a newer binding',async()=>{
  const {tab,s,scope}=sample();let closed=false;tab.close=async()=>{closed=true};
  const first=await bind(tab,url), second=await bind(tab,url);
  first.dispose();const run=await second.prepare('button','저장',scope);
  second.dispose();await assert.rejects(run('click'));assert.equal(closed,false);assert.deepEqual(s.events,[]);
});
test('one batch runs at most four independent reads at once',async()=>{
  const {tab,loc}=sample();let running=0,peak=0;
  tab.playwright.getByText=q=>({...loc,innerText:async()=>{
    peak=Math.max(peak,++running);await Promise.resolve();running--;return q;
  }});
  const io=await bind(tab,url);
  const phrases=['AA','BB','CC','DD','EE','FF','GG','HH','II'];
  assert.deepEqual([...await io.readMany(phrases)],phrases);
  assert.equal(peak,4);
});
test('after itself cannot approve a redirect as an in-place result',async()=>{
  const {tab,s,scope}=sample(),io=await bind(tab,url);
  const run=await io.prepare('button','저장',scope);
  await assert.rejects(run('click',undefined,()=>{s.url+='/other';return true}),/changed/);
  await assert.rejects(run('click'));assert.deepEqual(s.events,['click']);
});
test('a late record switch with unchanged page cannot retarget a shared button',async()=>{
  const {s,tab,scope}=sample(),io=await bind(tab,url);
  const send=await io.prepare('button','저장',scope,undefined,()=>s.row);
  let n=0;
  tab.url=async()=>{if(++n===2)s.row='B';return s.url};
  await assert.rejects(send('click'));assert.deepEqual(s.events,[]);
});
test('a generic completion toast for a different record is never confirmation',async()=>{
  const {s,tab,scope,loc}=sample(),io=await bind(tab,url);
  loc.click=async()=>{s.events.push('save');s.row='B'};
  const send=await io.prepare('button','저장',scope,undefined,()=>s.row);
  const result=await send('click',undefined,async()=>true);
  assert.equal(result.verified,false);assert.deepEqual(s.events,['save']);
});
test('record identity must be nonempty and remain stable during verification',async()=>{
  const {s,tab,scope}=sample(),io=await bind(tab,url);
  await assert.rejects(io.prepare('button','저장',scope,undefined,()=>''));
  const send=await io.prepare('button','저장',scope,undefined,()=>s.row);
  s.row='B';await assert.rejects(send('click'));assert.deepEqual(s.events,[]);
});
test('public passages use one visible read, honor line boundaries and reject duplicate or absent text',async()=>{
  const {tab}=sample();let calls=0;
  tab.playwright.evaluate=async (fn,input)=>{
    calls++;
    return runInNewContext('('+fn.toString()+')(input)',{input,document:{URL:url,title:'업무',body:{innerText:'첫 번째 내용\n두 번째 장\n내용 🌐'}}});
  };
  const io=await bind(tab,url);
  assert.deepEqual([...await io.passages(['두 번째','첫 번째'],12)],['두 번째 장','첫 번째 내용']);
  assert.equal(calls,1);
  await assert.rejects(io.passages(['내용']),/target/);
  await assert.rejects(io.passages(['missing']),/target/);
});
test('a toggle checks eligibility, initial state, completion and replay',async()=>{
  const {tab,s}=sample(), io=await bind(tab,url);
  await assert.rejects(io.toggle('Mute',true));
  const run=await io.toggle('Mute',false);
  assert.equal((await run('Enter')).verified,true);
  await assert.rejects(run('Enter'));
  const undo=await io.toggle('Mute',true);
  assert.equal((await undo('Space')).verified,true);
  assert.deepEqual(s.events,['Enter','Space']);
});
test('changed, disabled, ambiguous or hidden toggle does not dispatch',async()=>{
  for (const delta of [{enabled:false},{count:2},{visible:false},{pressed:true},{url:url+'/replaced'}]){
    const {tab,s}=sample(),io=await bind(tab,url),run=await io.toggle('Mute',false);
    Object.assign(s,delta);await assert.rejects(run('Enter'));assert.deepEqual(s.events,[]);
  }
});
test('new toggle selection revokes a previously prepared save',async()=>{
  const {tab,s,scope}=sample(), io=await bind(tab,url);
  const save=await io.prepare('button','Save',scope);await io.toggle('Mute',false);
  await assert.rejects(save('click'));assert.equal(s.events.length,0);
});
