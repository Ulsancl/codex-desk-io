import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=name=>readFileSync(new URL('../skills/jarvis-io/web/https/'+name+'.mjs',import.meta.url),'utf8');
const {perform,webDocument,authMarker,taskSpec}=await import('data:text/javascript;base64,'+
  Buffer.from(source('worker')+'\n'+source('interaction')+'\n'+source('flow')).toString('base64'));
const url='https://news.example.org/report';
function model(){
  const metrics={allowed:true,removed:[],scripts:[],opened:[],now:0};
  const clock={now:()=>metrics.now,pause:async ms=>{metrics.now+=ms}};
  const event=()=>({addListener(fn){this.fn=fn},removeListener(fn){assert.equal(fn,this.fn);delete this.fn}});
  const own=new Map();
  const api={
    runtime:{getManifest:()=>({version:'22.0.0'})},
    permissions:{contains:async()=>metrics.allowed},
    tabs:{onUpdated:event(),onActivated:event(),onDetached:event(),
      async create(arg){metrics.opened.push(arg);const t={...arg,id:201+own.size,status:'complete',incognito:false};
        own.set(t.id,t);return {...t}},
      async get(id){assert(own.has(id));let t=own.get(id);return {...t,...metrics.change?.(t)}},
      async remove(id){assert(own.has(id));metrics.removed.push(id);own.delete(id)}
    },
    scripting:{async executeScript({target,func,args}){
      const t=own.get(target.tabId);assert(t);
      const [expected,phase]=args;
      metrics.scripts.push({target,phase});
      if(metrics.inject)return metrics.inject(t,phase,func,args);
      assert.equal(func,webDocument);
      assert.equal(expected,t.url);
      return [{frameId:0,documentId:'a',result:phase==='inspect'?{title:'Visible'}:
                phase==='act'?{sent:true,effect:'state_changed'}:{pinned:true}}];
    }}
  };
  const run=spec=>perform(spec,[],api,()=>true,()=>{},clock,71);
  return {api,metrics,run};
}
const request=task=>({op:'explore',tasks:[{url,...task}]});
const press={action:{kind:'expand',label:'Information'}};

test('optional grant must still be effective before opening the first tab',async()=>{
 const {run,metrics}=model();metrics.allowed=false;
 await assert.rejects(run(request(press)),/HTTPS_ACCESS_REQUIRED/);
 assert.equal(metrics.opened.length,0);
});
test('a reviewed disclosure pins the document for action and observation',async()=>{
 const {run,metrics}=model();
 const r=await run(request(press));
 assert.equal(r.scenes[0].effect,'state_changed');
 assert.deepEqual(metrics.scripts.map(e=>e.phase),['pin','act','inspect']);
 assert.deepEqual(metrics.scripts.slice(1).map(e=>e.target.documentIds),[['a'],['a']]);
 assert.deepEqual(metrics.opened,[{url,active:false,windowId:71}]);
 assert.deepEqual(metrics.removed,[201]);
});
test('no duplicate action or arbitrary credential inputs',async()=>{
 for(const task of [{url,images:[1,1]},{url,images:[33]},{url,tables:[0]},{url,tabId:1},
                    {url,action:{kind:'submit',label:'Send'}},{url,action:{kind:'filter',query:'user@example.com'}},
                    {url,action:{kind:'select',label:'menu',selector:'*'}}])assert.throws(()=>taskSpec(task));
 const {run,metrics}=model();
 await assert.rejects(run({op:'explore',tasks:[{url,...press},{url:url+'s',...press}]}));
 assert.equal(metrics.opened.length,0);
});
test('an intervention with a pending click never repeats or closes the changed tab',async()=>{
 const {run,api,metrics}=model();
 metrics.inject=(t,phase)=>{
   if(phase==='act')api.tabs.onActivated.fn({tabId:t.id});
   return [{frameId:0,documentId:'old',result:{pinned:true}}];
 };
 const result=await run(request(press));
 assert.equal(result.scenes[0].problem,'WEB_ACTION_REVIEW_REQUIRED');
 assert.equal(metrics.scripts.filter(a=>a.phase==='act').length,1);
 assert.equal(metrics.removed.length,0);
});
test('a search must remain in the original site, with just its approved phrase',async()=>{
 for(const target of ['https://other.org/search?q=green','https://news.example.org/pay?q=green',
   'https://news.example.org/search?q=red','https://news.example.org/search?q=green&extra=1']){
  const {run,metrics}=model();
  metrics.inject=()=>[{frameId:0,documentId:'old',result:{destination:target}}];
  const r=await run(request({action:{kind:'search',query:'green'}}));
  assert.equal(r.scenes[0].problem,'UNSAFE_SEARCH');
  assert.deepEqual(metrics.scripts.map(m=>m.phase),['search']);
 }
});
test('verified GET result must have a fresh document and new observation',async()=>{
 const {run,metrics}=model();
 const destination='https://news.example.org/search?q=chart+facts';
 metrics.inject=(t,phase)=>{
  if(phase==='act')t.url=destination;
  return [{frameId:0,documentId:['act','search'].includes(phase)?'before':'after',
           result:phase==='search'?{destination}:phase==='act'?{sent:true}:{title:'Results'}}];
 };
 const r=await run(request({action:{kind:'search',query:'chart facts'}}));
 assert.equal(r.scenes[0].effect,'search_result');
 assert.equal(r.scenes[0].title,'Results');
 assert.deepEqual(metrics.scripts.map(m=>m.phase),['search','act','pin','inspect']);
});
test('isolated document fails closed on a password field, without reading it',async()=>{
 const root={};
 const doc={querySelector:()=>{return {get value(){throw Error('no values')}}}};
 const r=await vm.runInNewContext('('+webDocument.toString()+')(url,"inspect",{})',
   {url,document:doc,location:{href:url},window:Object.assign(root,{top:root})});
 assert.equal(r.problem,'LOGIN_REQUIRED');
});
test('a typed search is not accepted as evidence if the submit navigated to a different origin',async()=>{
 const {run,metrics}=model();
 metrics.inject=(t,phase)=>{
  if(phase==='act')t.url='https://other.org/';
  return [{frameId:0,documentId:'start',result:{destination:'https://news.example.org/search?q=chart'}}];
 };
 const out=await run(request({action:{kind:'search',query:'chart'}}));
 assert.equal(out.scenes[0].problem,'WEB_ACTION_REVIEW_REQUIRED');
 assert.equal(metrics.removed.length,0);
});
const login={op:'login',url,return_url:url+'s',marker:'Welcome'};
test('login observes presence then same-origin return twice, retaining the user tab',async()=>{
 const {run,metrics}=model();
 metrics.inject=(t,phase,func,args)=>{
  assert.equal(func,authMarker);
  if(phase==='start')t.url=login.return_url;
  return [{frameId:0,documentId:phase,result:true}];
 };
 const response=await run(login);
 assert.deepEqual(response,{login_seen:true,return_confirmed:true,credential_input:false,user_tab_open:true});
 assert.deepEqual(metrics.scripts.map(m=>m.phase),['start','end','end']);
 assert.equal(metrics.opened[0].active,true);
 assert.equal(metrics.removed.length,0);
});
test('login never treats an existing session as fresh authentication',async()=>{
 const {run,metrics}=model();metrics.change=()=>({url:login.return_url});
 await assert.rejects(run(login),/AUTH_HANDOFF_TIMEOUT/);
 assert.equal(metrics.scripts.length,0);
 assert.equal(metrics.removed.length,0);
});
test('unexpected origin and credential arguments are rejected',async()=>{
 const {run,metrics}=model();
 await assert.rejects(run({...login,return_url:'https://example.org/return'}),/CHECK_AUTH_SCOPE/);
 await assert.rejects(run({...login,username:'abc'}),/CHECK_AUTH_SCOPE/);
 assert.equal(metrics.opened.length,0);
 metrics.change=()=>({url:'https://other.org/'});
 await assert.rejects(run(login),/AUTH_ORIGIN_CHANGED/);
 assert.equal(metrics.removed.length,0);
});
test('login marker does not expose field contents or general document text',()=>{
 const el={getBoundingClientRect:()=>({width:90,height:28}),checkVisibility:()=>true,
  get value(){throw Error('never')},closest:()=>null,innerText:'Logout'};
 const context={window:{},location:{href:url},url,document:{querySelectorAll:s=>s.startsWith('input')?[el]:[]}};
 context.window.top=context.window;
 const invoke=stage=>vm.runInNewContext('('+authMarker.toString()+')(url,"'+stage+'","Logout")',context);
 assert.equal(invoke('start'),true);assert.equal(invoke('end'),false);
 context.document.querySelectorAll=s=>s.startsWith('input')?[]:[el];
 assert.equal(invoke('end'),true);
});
