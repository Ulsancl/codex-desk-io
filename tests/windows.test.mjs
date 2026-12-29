import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createWinIO } from '../skills/jarvis-io/windows/scripts/window-io.mjs';
const id='Calc!App', first={app:id,id:11,title:'비공개 창'}, second={app:id,id:12,title:'새 창'};
const setup=()=>{
  const s={wins:[{...first}],focus:'[7] 수량',tree:'선택 A\n수량 12',queries:0,observations:0,rehydrates:0,shots:0};
  const sky={
    list_windows:async()=>{s.queries++;return s.last=s.wins.map(w=>({...w}))},
    get_window:async({id,app})=>{
      s.rehydrates++;
      const w=s.wins.find(x=>x.id===id&&x.app===app);
      return w?{...w}:null;
    },
    get_window_state:async({window,include_text,include_screenshot})=>{
      s.observations++;
      assert.ok(s.last.includes(window));
      assert.equal(typeof include_screenshot,'boolean');
      if(include_screenshot) s.shots++;
      return {window,accessibility:include_text?{tree:s.tree,focused_element:s.focus,
        selected_elements:s.selected,selected_text:s.selection,document_text:s.doc}:null,
        screenshots:include_screenshot?[{id:'shot',width:300,height:200,url:'secret'}]:[]};
    }
  };
  return {s,io:createWinIO(sky),sky};
};
const pick=io=>io.select({app:id});
const typed={focus:'[7] 수량',verify:(tree,focus)=>tree==='선택 A\n수량 12'&&focus==='[7] 수량'};
test('no fuzzy matching, no default tab, no leaking titles',async()=>{
  const {io,s}=setup();
  await assert.rejects(io.select({app:'Cal'}),/not found/);
  s.wins.push({...second});
  await assert.rejects(pick(io),e=>e.message==='Ambiguous target');
  assert.equal((await io.select({app:'calc!app',title:second.title})).id,second.id);
  assert.equal(s.observations,0);
});
test('filter old ID even when title changes',async()=>{
  const {io,s}=setup(), after=await io.baseline();
  s.wins[0].title=second.title;
  s.wins.push({...second});
  const ref=await io.select({app:id,after});
  assert.equal(ref.id,second.id);
  await assert.rejects(io.select({app:id,after:{has:()=>false}}));
  await assert.rejects(io.current({id:ref.id}),/Unknown/);
});
test('argument typos, empty app, wrong ID, unsafe timeout stop',async()=>{
  const {io}=setup();
  for (const q of [{ap:id},{app:id,ID:11},{app:''},{app:id,id:'11'},{app:id,title:null},{app:id,timeout:Infinity}])
    await assert.rejects(io.select(q));
});
test('wait for delayed window without relaunching',async()=>{
  const {s,io}=setup(), after=await io.baseline();
  setTimeout(()=>s.wins.push({...second}),5);
  assert.equal((await io.select({app:id,after,timeout:850})).id,12);
});
test('locked surface fails closed',async()=>{
  const {io,s}=setup();s.wins.push({id:3,app:'process:LockApp.exe'});
  await assert.rejects(pick(io),/locked/);
});
test('observation summary masks AX and screenshot payload',async()=>{
  const {io}=setup(), v=await io.observe(await pick(io),{screenshot:true});
  assert.equal(v.tree,'선택 A\n수량 12');
  assert.deepEqual(JSON.parse(JSON.stringify(v)),{ticket:{id:11},regions:['shot']});
});
test('single-use ticket rejects replay and fake ticket',async()=>{
  const {io}=setup(), v=await io.observe(await pick(io));
  await assert.rejects(io.take({id:11}));
  assert.equal((await io.take(v.ticket)).id,11);
  await assert.rejects(io.take(v.ticket),/Expired/);
});
test('concurrent consumers only succeed once',async()=>{
  const {io}=setup(), v=await io.observe(await pick(io));
  const results=await Promise.allSettled([io.take(v.ticket),io.take(v.ticket)]);
  assert.equal(results.filter(r=>r.status==='fulfilled').length,1);
});
test('new observation and manual invalidation revoke prior tickets',async()=>{
  const {io}=setup(), ref=await pick(io), a=await io.observe(ref), b=await io.observe(ref);
  await assert.rejects(io.take(a.ticket),/Expired/);
  io.invalidate(); await assert.rejects(io.take(b.ticket),/Expired/);
});
test('target title change rejects even if app and ID are unchanged',async()=>{
  const {io,s}=setup(), v=await io.observe(await pick(io));
  s.wins[0].title='다른 문서';
  await assert.rejects(io.take(v.ticket),/Window changed/);
});
test('selection drift, lost focus and wrong field all fail',async()=>{
  for(const next of [{focus:'[8] 수량'},{focus:''},{tree:'선택 C\n수량 12'}]){
    const {io,s}=setup(), v=await io.observe(await pick(io));Object.assign(s,next);
    await assert.rejects(io.take(v.ticket,typed),/changed/);
    await assert.rejects(io.take(v.ticket,typed),/Expired/);
  }
});
test('typing needs explicit context match and same field twice',async()=>{
  const {io,s}=setup(), ref=await pick(io);
  for(const opts of [{focus:s.focus},{...typed,verify:()=>false},{...typed,verify:async()=>true},{...typed,focus:'other'}]){
    const v=await io.observe(ref); await assert.rejects(io.take(v.ticket,opts));
  }
  const v=await io.observe(ref); assert.equal((await io.take(v.ticket,typed)).id,11);
});
test('quantity 12 is not 2; delayed exact match and bounded wait',async()=>{
  const {io,s}=setup(),ref=await pick(io);
  const exact=tree=>/^선택 A\n수량 2$/u.test(tree);
  assert.equal(await io.waitFor(ref,exact,0),false);
  setTimeout(()=>s.tree='선택 A\n수량 2',5);
  assert.equal(await io.waitFor(ref,exact,900),true);
});
test('empty tree and async predicates cannot false-pass',async()=>{
  const {io,s}=setup(),ref=await pick(io);
  await assert.rejects(io.waitFor(ref,async()=>false,0),/Boolean/);
  s.tree='';await assert.rejects(io.waitFor(ref,()=>true,0),/No accessibility/);
});
test('bounded close check keeps existing window and forgets ended target',async()=>{
  const {io,s}=setup(), ref=await pick(io);
  assert.equal(await io.waitClosed(ref,0),false);
  setTimeout(()=>s.wins=[{...second}],5);
  assert.equal(await io.waitClosed(ref,900),true);
  await assert.rejects(io.current(ref));
});
test('lock after selection stops capture and action independently',async()=>{
  const {s,io}=setup(), ref=await pick(io), v=await io.observe(ref);
  s.wins.push({id:18,app:'process:LockApp.exe'});
  await assert.rejects(io.take(v.ticket,typed),/locked/);
  await assert.rejects(io.observe(ref,{screenshot:true}),/locked/);
  assert.equal(s.observations,1);
});
test('cancelling before an awaited handle resolves prevents capture',async()=>{
  const {s,io}=setup(), ref=await pick(io);
  const task=io.observe(ref,{screenshot:true});
  io.invalidate();
  await assert.rejects(task,/superseded/i);
  assert.equal(s.observations,0);
});
test('old wait cannot wake up and invalidate a newer ticket',async()=>{
  const {s,io}=setup(), ref=await pick(io);
  let ready; const started=new Promise(resolve=>{ready=resolve});
  const waiting=io.waitFor(ref,()=>{ready();return false},500);
  await started;
  const newer=await io.observe(ref);
  await assert.rejects(waiting,/superseded/i);
  assert.equal(s.observations,2);
  assert.equal((await io.take(newer.ticket)).id,11);
});
test('superseded select and waitClosed stop polling',async()=>{
  const {io,s}=setup(), ref=await pick(io);
  for(const start of [()=>io.select({app:'missing',timeout:500}),()=>io.waitClosed(ref,500)]){
    const waiting=start();
    await new Promise(resolve=>setTimeout(resolve,10));
    const queries=s.queries;
    io.invalidate();
    await assert.rejects(waiting,/superseded/i);
    assert.equal(s.queries,queries);
  }
});
test('same window can replace Save by Delete or change selection',async()=>{
  for(const apply of [s=>s.tree='[5] Delete',s=>s.selected[0]='B',s=>s.selection='B',s=>s.focus='[2] Cancel']){
    const {s,io}=setup();s.tree='[5] Save';s.selected=['A'];s.selection='A';
    const v=await io.observe(await pick(io));apply(s);
    await assert.rejects(io.take(v.ticket),/changed/);
  }
});
test('another session on the same Sky client revokes old observations',async()=>{
  const {io,sky}=setup(), v=await io.observe(await pick(io));
  const other=createWinIO(sky);await other.observe(await pick(other));
  await assert.rejects(io.take(v.ticket),/Expired|superseded/);
});
test('coordinate target must belong to the inspected screenshot and fit its bounds',async()=>{
  const {io,s}=setup(), ref=await pick(io);
  const screen=()=>io.observe(ref,{text:false,screenshot:true});
  const good={x:299,y:0,screenshotId:'shot'};
  for(const change of [{x:300},{x:-1},{y:200},{x:0.5},{screenshotId:'old'},{window:{id:11}}]){
    const v=await screen();await assert.rejects(io.point(v.ticket,{...good,...change}));
    await assert.rejects(io.point(v.ticket,good),/Expired/);
  }
  const v=await screen(), count=s.observations;
  const result=await io.point(v.ticket,good);
  assert.deepEqual(result,{window:first,...good});
  assert.equal(s.observations,count);
  await assert.rejects(io.point(v.ticket,good),/Expired/);
});
test('empty AX does not permit an index operation or guessed screenshot',async()=>{
  const {io,s}=setup(),ref=await pick(io);s.tree='';
  await assert.rejects(io.take((await io.observe(ref)).ticket),/accessibility/);
  await assert.rejects(io.point((await io.observe(ref)).ticket,{screenshotId:'shot',x:0,y:0}));
});
test('brief missing window does not confirm an actual close',async()=>{
  const {io,s,sky}=setup(),ref=await pick(io);
  let n=0;sky.list_windows=async()=>++n===1?[]:s.wins;
  assert.equal(await io.waitClosed(ref,350),false);
  assert.equal((await io.current(ref)).id,11);
});
test('same window with a different app is not considered closed',async()=>{
  const {io,s}=setup(),ref=await pick(io);
  s.wins[0].app='Other!App';await assert.rejects(io.waitClosed(ref,0),/changed/);
});
test('a new view has no stale screenshot when only text was requested',async()=>{
  const {io}=setup(),ref=await pick(io), a=await io.observe(ref,{screenshot:true});
  const b=await io.observe(ref);
  await assert.rejects(io.point(b.ticket,{x:1,y:1,screenshotId:a.regions[0]}));
});
test('confirmed close expires every prior reference, even after ID reuse',async()=>{
  const {io,s,sky}=setup(),a=await pick(io),b=await pick(io);
  const later=createWinIO(sky),other=await pick(later);
  s.wins=[];
  assert.equal(await io.waitClosed(a,700),true);
  s.wins=[{...first}];
  const fresh=await pick(io);
  await assert.rejects(io.observe(b),/Unknown|expired/);
  await assert.rejects(later.observe(other),/Unknown|expired/);
  assert.equal(s.observations,0);
  assert.equal((await io.current(fresh)).id,11);
});
test('lookup selects a real window in one call and keeps its title out of JSON',async()=>{
  const {io,s}=setup();
  s.wins.push({...second});
  const hit=await io.lookup({app:id,id:12,title:second.title});
  assert.equal(hit.window,s.last[1]);
  assert.deepEqual(JSON.parse(JSON.stringify(hit)),{ref:{id:12}});
  assert.deepEqual([s.queries,s.rehydrates,s.observations],[1,0,0]);
  const now=await io.current(hit.ref);
  assert.equal(now,s.last[1]);
  assert.notEqual(now,hit.window);
  assert.deepEqual([s.queries,s.rehydrates],[2,0]);
});
test('inspect with a baseline uses one list plus one AX request, then takes a fresh snapshot',async()=>{
  const {io,s}=setup(), after=await io.baseline();
  s.wins.push({...second});
  const start=s.queries;
  const result=await io.inspect({app:id,after});
  const {ref,view}=result;
  assert.equal(ref.id,12);
  assert.equal(view.tree,s.tree);
  assert.deepEqual(JSON.parse(JSON.stringify(result)),{ref:{id:12},view:{ticket:{id:12},regions:[]}});
  assert.deepEqual([s.queries-start,s.observations,s.rehydrates,s.shots],[1,1,0,0]);
  assert.equal((await io.take(view.ticket,typed)).id,12);
  assert.deepEqual([s.queries-start,s.observations,s.rehydrates,s.shots],[2,2,0,0]);
  await assert.rejects(io.take(view.ticket,typed),/Expired/);
});
test('invalid or ambiguous queries and locked desktop never start capture',async()=>{
  const {io,s}=setup();
  for (const q of [{title:first.title},{id:11},{app:id,id:12},{app:id,title:'비공개'}])
    await assert.rejects(io.inspect(q));
  await assert.rejects(io.inspect({app:id},{screen:true}));
  s.wins.push({...second});
  await assert.rejects(io.inspect({app:id}),/Ambiguous/);
  s.wins.push({...first,app:'Other!App'});
  await assert.rejects(io.lookup({app:id,id:11}),/Ambiguous/);
  s.wins.push({id:3,app:'LockApp.exe'});
  await assert.rejects(io.inspect({app:id,id:12}),/locked/);
  assert.equal(s.observations,0);
});
test('a window switched during inspect cannot issue a ticket',async()=>{
  const {io,sky}=setup();
  const real=sky.get_window_state;
  sky.get_window_state=async opts=>({...await real(opts),window:{...first,title:'changed'}});
  await assert.rejects(io.inspect({app:id}),/Window changed/);
});
test('focus and document drift invalidate one-shot typing, without taking a screenshot',async()=>{
  for(const next of [{focus:'[9] 검색'},{doc:'pending edit'}]){
    const {io,s}=setup(), {view}=await io.inspect({app:id});
    Object.assign(s,next);
    await assert.rejects(io.take(view.ticket,typed),/changed/);
    await assert.rejects(io.take(view.ticket,typed),/Expired/);
    assert.equal(s.shots,0);
  }
});
test('a pending capture cannot replace a more recent observation',async()=>{
  const {io,sky}=setup();
  let release,begin;
  const hold=new Promise(done=>{release=done});
  const started=new Promise(done=>{begin=done});
  const real=sky.get_window_state;
  sky.get_window_state=async opts=>{
    const result=await real(opts);
    begin();
    await hold;
    return result;
  };
  const old=io.inspect({app:id});
  await started;
  sky.get_window_state=real;
  const {view}=await io.inspect({app:id});
  release();
  await assert.rejects(old,/superseded/i);
  assert.equal((await io.take(view.ticket,typed)).id,11);
});

const quantity={field:'line',prefix:'수량 ',equals:'수량 12'};
const focusCheck={field:'focused_element',equals:'[7] 수량'};
test('check returns exact facts only, using one inventory and one text-only AX snapshot',async()=>{
  const {s,io}=setup();
  s.selection='선택한 값'; s.selected=['[2] 항목']; s.doc='접근이 허용된 문서';
  s.tree='메모 수량 2\r\n수량 12\r\n\t수량 2\r\n저장 완료 ';
  const facts=await io.check({app:id},[
    quantity,{...quantity,equals:'수량 2'},
    {...quantity,prefix:'\t수량 ',equals:'\t수량 2'},
    {field:'line',prefix:'저장 ',equals:'저장 완료'},
    focusCheck,{field:'selected_elements',equals:s.selected[0]},
    {field:'selected_text',equals:s.selection},{field:'document_text',equals:s.doc}
  ]);
  assert.deepEqual(facts,['match','mismatch','match','mismatch','match','match','match','match']);
  assert.deepEqual(Reflect.ownKeys(facts),[...facts.keys()].map(String).concat('length'));
  assert.ok(Object.isFrozen(facts));
  assert.deepEqual([s.queries,s.observations,s.shots,s.rehydrates],[1,1,0,0]);
});
test('duplicate and missing lines are inconclusive even with an exact expected value',async()=>{
  const {s,io}=setup();
  s.tree='수량 12\n수량 12\n상태 A\r상태 B\n\t이름 A'; s.selected=['선택 A','선택 B'];
  const facts=await io.check({app:id},[quantity,
    {field:'line',prefix:'상태 ',equals:'상태 A'},
    {field:'line',prefix:'이름 ',equals:'이름 A'},
    {field:'selected_elements',equals:'선택 A'}, {field:'selected_text',equals:'A'}
  ]);
  assert.deepEqual(facts,['ambiguous','ambiguous','missing','ambiguous','missing']);
  assert.equal(s.observations,1);
});
test('overlapping prefixes retain independent uniqueness across a long tree',async()=>{
  const {s,io}=setup();
  const rows=Array.from({length:5000},(_,i)=>'\t[항목 '+i+'] 값 '+i);
  s.tree=rows.join('\r\n');
  const checks=rows.slice(0,128).map((equals,i)=>({field:'line',prefix:'\t[항목 '+i+']',equals}));
  checks.push({field:'line',prefix:'\t[항목 1',equals:rows[1]},
    {field:'line',prefix:rows.at(-1),equals:rows.at(-1)});
  assert.deepEqual(await io.check({app:id},checks),[...Array(128).fill('match'),'ambiguous','match']);
  assert.deepEqual([s.queries,s.observations,s.shots],[1,1,0]);
});
test('unavailable tree does not erase evidence in independent AX fields or authorize an input',async()=>{
  const {s,io,sky}=setup();
  s.tree=''; s.focus=' '; s.doc='안내문';
  const checks=[quantity,focusCheck,{field:'document_text',equals:s.doc}];
  const {ref,view}=await io.inspect({app:id});
  assert.deepEqual(await io.check(ref,checks),['missing','missing','match']);
  await assert.rejects(io.take(view.ticket),/Expired/);
  const real=sky.get_window_state;
  sky.get_window_state=async opts=>({...await real(opts),accessibility:null});
  assert.deepEqual(await io.check(ref,checks),['missing','missing','missing']);
  assert.deepEqual([s.queries,s.observations,s.shots],[3,3,0]);
});
test('check rejects malformed requests before I/O, never guesses the app or retries with pixels',async()=>{
  const {s,io}=setup();
  for (const checks of [null,[],Array(1),[{}],[{field:'tree',equals:'A'}],[{...quantity,prefix:''}],
    [{...quantity,equals:'수량 12\n선택 A'}],[{...quantity,prefix:'다른 '}],
    [{...focusCheck,equals:' '}],[{...focusCheck,screenshot:true}],[{...focusCheck,equals:/수량/}]])
    await assert.rejects(io.check({app:id},checks));
  assert.equal(s.queries,0);
  s.wins.push(second);
  await assert.rejects(io.check({app:id},[quantity]),/Ambiguous/);
  await assert.rejects(io.check({id:11},[quantity]),/application/);
  s.wins.push({app:'process:LockApp.exe',id:13});
  await assert.rejects(io.check({app:id,id:11},[quantity]),/locked/);
  assert.equal(s.observations,0);
});
test('check snapshots its conditions, re-reads changed fields and invalidates prior pixel tickets',async()=>{
  const {s,io}=setup();
  const {ref,view}=await io.inspect({app:id},{screenshot:true,text:false});
  const checks=[{...quantity}];
  const pending=io.check(ref,checks);
  checks[0].equals='수량 2';
  assert.deepEqual(await pending,['match']);
  await assert.rejects(io.point(view.ticket,{x:0,y:1,screenshotId:'shot'}),/Expired/);
  assert.deepEqual(await io.check(ref,checks),['mismatch']);
  s.tree='수량 2';
  assert.deepEqual(await io.check(ref,checks),['match']);
  assert.deepEqual([s.queries,s.observations,s.shots],[4,4,1]);
});
test('a changed, missing or duplicated window permanently revokes previous aliases across clients',async()=>{
  for (const wins of [[],[first,first],[{...first,title:'다른 창'}],[{...first,app:'Other'}]]) {
    const {s,io,sky}=setup(), a=await pick(io), later=createWinIO(sky), b=await pick(later);
    s.wins=wins;
    await assert.rejects(io.check(a,[quantity]),/changed/);
    s.wins=[first];
    const fresh=await pick(later);
    await assert.rejects(io.current(a),/expired/);
    await assert.rejects(later.observe(b),/expired/);
    assert.equal(s.observations,0);
    assert.deepEqual(await later.check(fresh,[quantity]),['match']);
  }
});
test('a switch seen in another lookup or during AX capture also expires prior references',async()=>{
  const {s,io,sky}=setup(), a=await pick(io);
  s.wins=[{...first,title:'다른 창'}];
  await io.lookup({app:id});
  s.wins=[first];
  const b=await pick(io);
  await assert.rejects(io.check(a,[quantity]),/expired/);
  const real=sky.get_window_state;
  sky.get_window_state=async opts=>({...await real(opts),window:second});
  await assert.rejects(io.check(b,[quantity]),/changed/);
  await assert.rejects(io.current(b),/expired/);
  assert.equal(s.observations,1);
});
test('late check cannot publish old facts or revoke a newer view',async()=>{
  const {io,sky}=setup(), ref=await pick(io), real=sky.get_window_state;
  let begin,release;
  const started=new Promise(resolve=>{begin=resolve}), hold=new Promise(resolve=>{release=resolve});
  sky.get_window_state=async opts=>{
    const result=await real(opts);
    begin();
    await hold;
    return {...result,window:second};
  };
  const stale=io.check(ref,[quantity]);
  await started;
  sky.get_window_state=real;
  const view=await io.observe(ref);
  release();
  await assert.rejects(stale,/superseded/);
  assert.equal((await io.take(view.ticket,typed)).id,11);
});
test('superseding a sleeping poll cancels it before the next timer tick',async()=>{
  const {s,io}=setup(),ref=await pick(io);
  let ready;
  const started=new Promise(resolve=>{ready=resolve});
  const wait=io.waitFor(ref,()=>{ready();return false},15000);
  await started;
  let cancelled=false;
  const stopped=assert.rejects(wait,/superseded/).then(()=>{cancelled=true});
  io.invalidate();
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(cancelled);
  await stopped;
  assert.equal(s.observations,1);
});
