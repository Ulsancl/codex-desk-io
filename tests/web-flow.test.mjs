import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=name=>readFileSync(new URL('../skills/jarvis-io/web/https/'+name+'.mjs',import.meta.url),'utf8');
const {perform,performSteps,formDocument,taskSpec}=await import('data:text/javascript;base64,'+
  Buffer.from(['worker','interaction','flow'].map(source).join('\n')).toString('base64'));

const url='https://sample.example.org/demo';
const selection={kind:'select',label:'One'};
const letter={kind:'fill',label:'Caption',value:'Draft'};
const clock=()=>({time:0,now(){return this.time},async pause(ms){this.time+=ms}});
function event(){return {addListener(f){this.f=f},removeListener(f){assert.equal(this.f,f);delete this.f}}}
function browser(){
  const trace={granted:true,sent:0,requests:[],tabs:[],cleanup:[],check:0,content:'doc',active:false};
  const tabs={onActivated:event(),onUpdated:event(),onDetached:event(),async create(options){
    trace.tabs.push(options);
    return {id:17,windowId:61,url,active:false,incognito:false};
  },async get(id){
    assert.equal(id,17);
    return {id,url,windowId:61,incognito:false,status:'complete',active:trace.active};
  },async remove(id){trace.cleanup.push(id)}};
  const env={tabs,runtime:{getManifest:()=>({version:'23.1.0'})},permissions:{contains:async()=>trace.granted},
    scripting:{executeScript:async({target,func,args})=>{
      const [at,phase,options]=args;assert.equal(at,url);
      trace.requests.push({phase,target,func});
      if(phase!=='pin')assert.deepEqual(target,{tabId:17,documentIds:['doc']});
      let result;
      switch(phase){
        case 'pin':result={pinned:true};break;
        case 'apply':trace.sent++;result={sent:true};break;
        case 'check':trace.check++;result={matched:options.map(()=>trace.sent>0)};break;
        case 'catalog':result={items:[],truncated:false};break;
        case 'inspect':result={title:'Observed'};break;
        default:throw Error('unexpected phase');
      }
      trace.after?.(phase,trace,tabs);
      return [{frameId:0,documentId:trace.content,result}];
    }}};
  return {trace,run:(task)=>perform({op:'explore',tasks:[{url,...task}]},[],env,()=>true,()=>{},clock(),61)};
}

test('catalog operation has no dispatch and closes just the owned tab',async()=>{
  const {trace,run}=browser();
  const out=await run({catalog:true});
  assert.equal(trace.sent,0);
  assert.equal(out.scenes[0].sent,false);
  assert.deepEqual(trace.tabs,[{url,windowId:61,active:false}]);
  assert.deepEqual(trace.cleanup,[17]);
});
test('one owned document is rechecked on all operations',async()=>{
  const {trace,run}=browser();
  const result=await run({catalog:true,steps:[letter]});
  assert.equal(trace.sent,1);
  assert.equal(result.scenes[0].workflow.form_confirmed,1);
  assert.deepEqual(trace.requests.map(x=>x.phase),['pin','check','apply','check','check','check','check','inspect','catalog']);
  for(const r of trace.requests.filter(x=>['apply','catalog','check'].includes(x.phase)))assert.equal(r.func,formDocument);
  assert.deepEqual(trace.cleanup,[17]);
});
test('unsupported requests and submission-like calls do not enter the browser',async()=>{
  const {trace,run}=browser();
  for(const opts of [{steps:[]},{steps:[letter],action:{kind:'expand',label:'foo'}},{steps:[{kind:'submit',label:'Send'}]},
    {steps:Array(13).fill(letter)},{steps:[{...letter,password:'nonsecret'}]},{steps:[{...letter,value:'a@b.org'}]},
    {steps:[{...letter,selector:'*'}]},{catalog:'1'},{ocr:true}]){
    await assert.rejects(run(opts));
  }
  assert.deepEqual(trace.tabs,[]);
});
test('mixed mutation tabs rejected before access',async()=>{
  const env={runtime:{getManifest:()=>({version:'23.1.0'})}};
  await assert.rejects(perform({op:'explore',tasks:[{url,steps:[letter]},{url:url+'2',steps:[selection]}]},
    [],env,()=>true,()=>{},clock(),61),/CHECK_WEB_TASK/);
});
test('user takes over while entering text: no repeat and no tab closure',async()=>{
  const {trace,run}=browser();
  trace.after=(phase,_,tabs)=>{if(phase==='apply')tabs.onActivated.f({tabId:17})};
  assert.equal((await run({steps:[letter,selection]})).scenes[0].problem,'WEB_ACTION_REVIEW_REQUIRED');
  assert.equal(trace.sent,1);
  assert.deepEqual(trace.cleanup,[]);
});
test('a permission withdrawn between two steps revokes the entire response',async()=>{
  const {trace,run}=browser();
  trace.after=(phase,t)=>{if(phase==='apply')t.granted=false};
  await assert.rejects(run({steps:[letter,selection]}),/HTTPS_ACCESS_REQUIRED/);
  assert.equal(trace.sent,1);
});
test('a different document id cannot succeed after delivery',async()=>{
  const {trace,run}=browser();
  trace.after=(phase,t)=>{if(phase==='apply')t.content='replacement'};
  const r=await run({steps:[letter,selection]});
  assert.equal(r.scenes[0].problem,'WEB_ACTION_REVIEW_REQUIRED');
  assert.equal(trace.sent,1);
});
test('no automatic repeat after uncertain delivery',async()=>{
  let n=0;
  const call=async phase=>{if(phase==='apply'){n++;throw Error('UNKNOWN_DELIVERY')}return {matched:[false]}};
  const result=await performSteps([letter,selection],call,clock(),2000);
  assert.equal(result.complete,false);
  assert.equal(result.review,true);
  assert.equal(result.receipts[0].delivery,'unknown');
  assert.equal(n,1);
});
test('a late value conflict invalidates the final confirmation, even after a matching pair',async()=>{
  let observations=0;
  const call=async phase=>phase==='apply'?{sent:true}:{matched:[++observations>1&&observations<=3]};
  const result=await performSteps([letter],call,clock(),3200);
  assert.equal(result.form_confirmed,0);
  assert.equal(result.receipts[0].verified,true);
  assert.equal(result.problem,'FORM_CHANGED');
  assert.equal(result.review,true);
});
test('two matching polls require consistent panel visibility',async()=>{
  let checks=0;
  const call=async phase=>{assert.equal(phase,'check');checks++;
    return {matched:[true],panels:[checks<3?'background':'visible']}};
  const result=await performSteps([selection],call,clock(),3200);
  assert.equal(checks,4);
  assert.equal(result.receipts[0].panel,'visible');
  assert.equal(result.receipts[0].delivery,'not_sent');
});
test('ambiguous name and nonempty field do not trigger apply',async()=>{
  for(const problem of ['AMBIGUOUS_CONTROL','NONEMPTY_FIELD','INVALID_FIELD_VALUE','CONTROL_CHANGED']){
    const result=await performSteps([letter],async phase=>{assert.equal(phase,'check');return {problem}},clock(),2400);
    assert.equal(result.problem,problem);
    assert.equal(result.receipts[0].delivery,'not_sent');
  }
});
test('an isolated frame with a password control is refused before field enumeration',async()=>{
  const ctx={location:{href:url},window:{},document:{querySelector:()=>({get value(){throw Error('unexpected')}})},url};
  ctx.window.top=ctx.window;
  const r=await vm.runInNewContext('('+formDocument.toString()+')(url,"catalog",[])',ctx);
  assert.equal(r.problem,'LOGIN_REQUIRED');
});
test('valid action shape does not contain arbitrary selectors or page code',()=>{
  taskSpec({url,steps:[letter,{kind:'check',checked:false,label:'Opt'},selection,{kind:'radio',label:'Item'},
    {kind:'toggle',pressed:true,label:'Outline'},{kind:'choose',label:'Units',option:'cm'}]});
  assert.doesNotMatch(source('flow'),/\.submit\(|requestSubmit|chrome\.tabs|\.cookie|fetch\(|innerHTML|eval\(/);
});
