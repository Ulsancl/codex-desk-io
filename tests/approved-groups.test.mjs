// Deterministic request contracts. No Chrome profile, web connections, cookies or local server.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readApproved} from '../skills/jarvis-io/web/extension/auto-worker.mjs';
import {readTable} from '../skills/jarvis-io/web/extension/selection.mjs';

const west='https://example.org',east='https://example.com';
const a=west+'/west',b=east+'/east',c=west+'/more';
const pick=(url,index=1)=>({url,index});

function channel(){
  const listeners=new Set();
  return {
    addListener:listener=>listeners.add(listener),
    removeListener:listener=>listeners.delete(listener),
    emit(...args){for(const listener of listeners)listener(...args)},
    get size(){return listeners.size}
  };
}
function client(){
  const seen={grants:[],opened:[],scripts:[],removed:[],reads:[],time:0,live:true};
  const byId=new Map();
  const tabs={
    onActivated:channel(),onUpdated:channel(),onDetached:channel(),
    async create(input){
      assert.equal(input.active,false);
      assert.deepEqual(Object.keys(input).sort(),['active','url']);
      const tab={...input,id:100+seen.opened.length,windowId:6,status:'complete',incognito:false};
      seen.opened.push(input.url);
      byId.set(tab.id,tab);
      return {...tab};
    },
    async get(id){
      assert.ok(byId.has(id),'only request-owned tabs');
      seen.reads.push(id);
      const tab=byId.get(id);
      return {...tab,...seen.change?.(tab)};
    },
    async remove(id){
      assert.ok(byId.has(id));
      if(seen.cleanupError)throw Error('blocked');
      seen.removed.push(byId.get(id).url);
      byId.delete(id);
    }
  };
  const permissions={async contains({origins}){
    assert.equal(origins.length,1);
    seen.grants.push(origins[0]);
    return seen.grant?seen.grant(origins[0]):true;
  }};
  const scripting={async executeScript(request){
    const {target,func,args}=request;
    assert.deepEqual(Object.keys(target),['tabId']);
    assert.equal(func,readTable);
    const tab=byId.get(target.tabId);
    const [numbers,figures,whole,diagnose,url]=args;
    assert.equal(url,tab.url);
    assert.deepEqual([figures,whole,diagnose],[false,true,true]);
    seen.scripts.push({url,numbers});
    const pages=numbers.map(index=>({schema:1,url,index,table:{headers:['n'],rows:[[String(index)]]}}));
    const frame={frameId:0,documentId:'page-'+tab.id,result:{pages}};
    return seen.inject?seen.inject(frame,tab,tabs):[frame];
  }};
  const api={tabs,permissions,scripting};
  const clock={now:()=>seen.time,async pause(ms){seen.time+=ms;seen.tick?.(ms)}};
  const call=(requests=[pick(a)],sites=[west,east])=>readApproved(requests,sites,()=>seen.live,api,clock);
  const released=()=>{for(const event of [tabs.onActivated,tabs.onUpdated,tabs.onDetached])assert.equal(event.size,0)};
  return {call,tabs,seen,released};
}

test('one permission check per origin and one script per document in original request order',async()=>{
  const {call,seen,released}=client();
  const output=await call([pick(a,2),pick(b,3),pick(a,1)]);
  assert.deepEqual(output.pages.map(r=>[r.url,r.index]),[[a,2],[b,3],[a,1]]);
  assert.deepEqual(seen.grants,[west+'/*',east+'/*']);
  assert.deepEqual(seen.opened,[a,b]);
  assert.deepEqual(seen.scripts,[{url:a,numbers:[2,1]},{url:b,numbers:[3]}]);
  assert.deepEqual(new Set(seen.removed),new Set([a,b]));
  released();
});

test('a single document request for three tables runs the selection once',async()=>{
  const {call,seen,released}=client();
  await call([pick(a,1),pick(a,3),pick(a,2)]);
  assert.deepEqual(seen.scripts,[{url:a,numbers:[1,3,2]}]);
  assert.deepEqual(seen.removed,[a]);
  released();
});

test('a slow denial or a non-boolean grant blocks the whole batch before any tab opens',async()=>{
  for(const value of [false,1,'true',null,undefined]){
    const {call,seen,released}=client();
    seen.grant=async pattern=>{
      if(pattern===west+'/*')return true;
      await Promise.resolve();
      assert.equal(seen.opened.length,0);
      return value;
    };
    await assert.rejects(call([pick(a),pick(c),pick(b)]),/SITE_PERMISSION_REQUIRED/);
    assert.deepEqual(seen.grants,[west+'/*',east+'/*']);
    assert.equal(seen.opened.length,0);
    released();
  }
});

test('all URL and selection checks happen before touching permission or tab APIs',async()=>{
  for(const req of [[pick(a),pick(a)],[pick(a),pick('https://example.net/other')],
    [pick(a),{...pick(b),expanded:true}],[pick(a),pick(b,0)],[],[pick(a),pick(b),pick(c),pick(a,3)]]){
    const {call,seen,released}=client();
    await assert.rejects(call(req));
    assert.deepEqual([seen.opened,seen.grants],[[],[]]);
    released();
  }
});

test('a temporary activation, move or navigation preserves the user-touched tab',async()=>{
  for(const change of ['activated','detached','redirected','reloaded']){
    const {call,seen,released}=client();
    seen.inject=(frame,tab,tabs)=>{
      if(change==='activated'){
        tabs.onActivated.emit({tabId:tab.id});
        tabs.onActivated.emit({tabId:99});
      }else if(change==='detached')tabs.onDetached.emit(tab.id);
      else tabs.onUpdated.emit(tab.id,change==='reloaded'?{status:'loading'}:{url:b});
      return [frame];
    };
    await assert.rejects(call(),/TAB_CHANGED/);
    assert.equal(seen.scripts.length,1);
    assert.deepEqual(seen.removed,[]);
    released();
  }
});

test('events for unrelated tabs do not inspect titles, URLs or tab objects',async()=>{
  const {call,seen,released}=client();
  seen.inject=(frame,tab,tabs)=>{
    const noRead=new Proxy({},{get(){throw Error('unrelated tab inspected')}});
    tabs.onUpdated.emit(17,noRead,noRead);
    tabs.onActivated.emit({tabId:18});
    tabs.onDetached.emit(19);
    return [frame];
  };
  assert.equal((await call()).pages.length,1);
  assert.deepEqual(seen.removed,[a]);
  released();
});

test('an untrusted or already active target is neither read nor closed',async()=>{
  for(const changed of [{active:true},{url:b},{pendingUrl:b},{incognito:true},{windowId:88}]){
    const {call,seen,released}=client();
    seen.change=()=>changed;
    await assert.rejects(call(),/TAB_CHANGED/);
    assert.deepEqual([seen.scripts,seen.removed],[[],[]]);
    released();
  }
});

test('a changed tab on the final check does not return collected data and stays open',async()=>{
  const {call,seen,released}=client();
  seen.change=()=>seen.reads.length===3?{active:true}:{};
  await assert.rejects(call(),/TAB_CHANGED/);
  assert.deepEqual(seen.removed,[]);
  released();
});

test('a failed listener setup releases earlier listeners without creating a tab',async()=>{
  const {call,tabs,seen,released}=client();
  tabs.onUpdated.addListener=()=>{throw Error('interface unavailable')};
  await assert.rejects(call(),/TAB_GUARD_UNAVAILABLE/);
  assert.deepEqual(seen.opened,[]);
  released();
});

test('failure to confirm cleanup never reports success',async()=>{
  const {call,seen,released}=client();
  seen.cleanupError=true;
  await assert.rejects(call(),/TAB_CLEANUP_UNCONFIRMED/);
  released();
});

test('an initially hidden table may appear naturally with the same document id',async()=>{
  const {call,seen,released}=client();
  seen.inject=frame=>seen.time<500?[{...frame,result:{problem:'overview'}}]:[frame];
  assert.equal((await call()).pages[0].url,a);
  assert.equal(seen.time,540);
  assert.equal(seen.scripts.length,4);
  assert.deepEqual(seen.removed,[a]);
  released();
});

test('a permanently unavailable table cannot produce partial results',async()=>{
  for(const issue of ['overview','missing','position','controls','clipped','shape']){
    const {call,seen,released}=client();
    seen.inject=(frame,tab)=>tab.url===a?[{...frame,result:{problem:issue}}]:[frame];
    await assert.rejects(call([pick(a),pick(c)]),new RegExp('TABLE_'+issue.toUpperCase()));
    assert.ok(seen.time<=3600);
    if(['controls','clipped','shape'].includes(issue))assert.equal(seen.time,0);
    assert.deepEqual(new Set(seen.removed),new Set([a,c]));
    released();
  }
});

test('same address reload across observations is never combined with an earlier document',async()=>{
  const {call,seen,released}=client();
  seen.inject=frame=>!seen.time?[{...frame,result:{problem:'missing'}}]:[{...frame,documentId:'new'}];
  await assert.rejects(call(),/DOCUMENT_CHANGED/);
  assert.deepEqual(seen.removed,[]);
  released();
});

test('main frame identity, expected address and table count are mandatory',async()=>{
  for(const [edit,reason] of [
    [f=>[{...f,frameId:1}],'READ_UNAVAILABLE'],[f=>[f,f],'READ_UNAVAILABLE'],
    [f=>[{...f,documentId:''}],'DOCUMENT_UNAVAILABLE'],
    [f=>[{...f,result:{pages:[]}}],'CHECK_COUNT'],
    [f=>[{...f,result:{pages:[{url:b}]}}],'TAB_CHANGED'],
    [f=>[{...f,result:{problem:'address'}}],'TAB_CHANGED']]){
    const {call,seen,released}=client();
    seen.inject=edit;
    await assert.rejects(call(),new RegExp(reason));
    if(reason==='TAB_CHANGED')assert.deepEqual(seen.removed,[]);
    released();
  }
});

test('disconnect and timeout stop observation and remove only an untouched tab',async()=>{
  for(const stage of ['pre','late','delayed','timeout']){
    const {call,seen,released}=client();
    if(stage==='pre')seen.live=false;
    if(stage==='late')seen.inject=f=>{seen.live=false;return [f]};
    if(stage==='delayed')seen.inject=f=>{seen.time=22501;return [f]};
    if(stage==='timeout')seen.change=()=>({status:'loading'});
    await assert.rejects(call(),stage==='timeout'||stage==='delayed'?/PAGE_TIMEOUT/:/DISCONNECTED/);
    assert.deepEqual(seen.removed,stage==='pre'?[]:[a]);
    released();
  }
});

function dom(){
  const hits={table:0,h1:0,figcaption:0,body:0};
  function block(innerText,extra={}){
    return {tagName:'TD',colSpan:1,rowSpan:1,innerText,
      checkVisibility:()=>true,closest:()=>null,querySelector:()=>null,
      getBoundingClientRect:()=>({width:120,height:22,top:4,left:6,bottom:26,right:126}),...extra};
  }
  const data=['one','two','three'].map(x=>{
    const value=block('');
    Object.defineProperty(value,'innerText',{get:()=>{hits.body++;return x}});
    return block('',{rows:[{cells:[block('field',{tagName:'TH'})]},{cells:[value]}]});
  });
  const hidden=block('',{checkVisibility:()=>false,rows:[{},{}]});
  const source={table:[hidden,...data],h1:[block('Title')],figcaption:[block('Optional')]};
  const scope={location:{hostname:'example.org',href:a},innerWidth:800,innerHeight:600,
    document:{querySelectorAll:tag=>{hits[tag]++;return source[tag]}}};
  const fn=vm.runInNewContext('('+readTable.toString()+')',scope);
  const take=(indexes=[3,1,2],url=a)=>JSON.parse(JSON.stringify(fn(indexes,false,true,true,url)));
  return {data,hits,take,scope};
}

test('a grouped isolated-world function returns selected visible tables in order in a single pass',()=>{
  const {take,hits}=dom();
  const out=take();
  assert.deepEqual(out.pages.map(p=>p.table.rows[0][0]),['three','one','two']);
  assert.deepEqual(hits,{table:1,h1:1,figcaption:0,body:3});
  assert.ok(out.pages.every(p=>p.heading==='Title'&&p.url===a&&p.figures.length===0));
});
test('an inaccessible slot is rejected before any requested cell is read',()=>{
  const {take,hits}=dom();
  assert.deepEqual(take([1,4,3]),{problem:'position'});
  assert.equal(hits.body,0);
});
test('invalid or duplicate groups and a different page fail before touching the DOM',()=>{
  const {take,hits}=dom();
  for(const list of [[1,2,3,4],[0],[1,true],['2'],[1,1],[31],[]])assert.deepEqual(take(list),{problem:'address'});
  assert.deepEqual(take([1,2],b),{problem:'address'});
  assert.equal(hits.table,0);
});
test('an invalid later table cancels the whole selection',()=>{
  const {take,data}=dom();
  data[1].rows[1].cells[0].rowSpan=2;
  assert.deepEqual(take([1,2]),{problem:'shape'});
});
test('a transparent descendant is refused before reading its containing cell text',()=>{
  const {take,data,hits}=dom();
  const c=data[0].rows[1].cells[0];
  c.childElementCount=1;
  c.querySelectorAll=()=>[{checkVisibility:()=>false}];
  assert.deepEqual(take([1]),{problem:'clipped'});
  assert.equal(hits.body,0);
});
test('hidden tables and content are never opened, clicked or expanded',()=>{
  const {take,data,hits,scope}=dom();
  scope.location.hostname='www.usgs.gov';
  scope.location.href='https://www.usgs.gov/example';
  for(const table of data)table.checkVisibility=()=>false;
  assert.deepEqual(take([1,2],scope.location.href),{problem:'overview'});
  assert.equal(hits.body,0);
});
test('the manual read still returns a single page rather than a list',()=>{
  const {take}=dom();
  assert.deepEqual(take(1).table,{rows:[['one']],headers:['field']});
  assert.equal(take(1).pages,undefined);
});
test('one request failure cancels pending collection and no partial pages are exposed',async()=>{
  const {call,seen,released}=client();
  seen.change=tab=>tab.url===b?{status:'loading'}:{};
  seen.inject=frame=>[{...frame,result:{problem:'controls'}}];
  await assert.rejects(call([pick(a),pick(b)]),/TABLE_CONTROLS/);
  assert.ok(seen.time<22500);
  assert.deepEqual(new Set(seen.removed),new Set([a,b]));
  released();
});
