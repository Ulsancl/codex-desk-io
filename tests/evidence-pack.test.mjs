import test from 'node:test';
import assert from 'node:assert/strict';
import {collectEvidence,readPublicEvidence} from '../skills/jarvis-io/web/scripts/evidence-pack.mjs';

const url='https://source.example/summary';
function client(id,idx=0){
  const state={url,calls:0};
  const tab={id,url:async()=>state.url,playwright:{evaluate:async(fn,q)=>{
    state.calls++;
    assert.equal(fn,collectEvidence);
    return {title:'Review',rows:q.rows.map(s=>[s,String(idx)]),excerpts:[],figures:[]};
  }}};
  return {job:{tab,url,title:'Review',rows:['2024','2025'],public:true},state};
}
test('each permission and row list must pass before any tab is read',async()=>{
  for(const invalid of [{public:false},{rows:[]},{rows:['one',' one ']},{phrases:['\n']},
    {title:''},{url:url+'?key=1'},{url:'http://source.example'},{images:'true'}]){
    const {job,state}=client('a');
    await assert.rejects(readPublicEvidence([job,{...client('b').job,...invalid}]));
    assert.equal(state.calls,0);
  }
  const {job}=client('a');
  await assert.rejects(readPublicEvidence([job,job]));
});
test('parallel order, a single read per page and stable request fields',async()=>{
  const xs=Array.from({length:6},(_,i)=>client('tab'+i,i));
  const work=readPublicEvidence(xs.map(a=>a.job));
  xs[4].job.rows[0]='wrong';
  const out=await work;
  assert.deepEqual(out.map(a=>a.rows[0]),xs.map((_,i)=>['2024',String(i)]));
  assert.ok(xs.every(x=>x.state.calls===1));
});
test('navigation or denial aborts instead of returning partial results',async()=>{
  const {job,state}=client('changed');
  const read=job.tab.playwright.evaluate;
  job.tab.playwright.evaluate=(...args)=>{state.url+='?wrong';return read(...args)};
  await assert.rejects(readPublicEvidence([job]),/CHECK_RESPONSE/);
  const other=client('blocked');
  other.job.tab.playwright.evaluate=()=>{throw Error('DENIED')};
  await assert.rejects(readPublicEvidence([other.job]),/DENIED/);
});
test('visible rows, figure coordinates and a bounded citation excerpt',()=>{
  const ui={getBoundingClientRect:()=>({x:44,y:80,width:440,height:229}),closest:()=>null};
  const cell=t=>({...ui,tagName:'TD',innerText:t,colSpan:1,rowSpan:1,querySelector:()=>null});
  const row={...ui,innerText:'Apr 01\t23',children:[cell('Apr  01'),cell('23')]};
  const rows=[row];
  const doc={title:'Review',querySelectorAll:s=>s==='table tr'?rows:s==='img,canvas'?
    [{...ui,tagName:'CANVAS'}]:[{...ui,innerText:'Start  hypothesis   with caveats.'}]};
  const fake=new Function('document','location','getComputedStyle','scrollX','scrollY',
    'return ('+collectEvidence.toString()+')');
  const read=fake(doc,{href:url},e=>({visibility:e.hidden?'hidden':'visible'}),2,12);
  const q={url,title:'Review',rows:['Apr 01'],phrases:['hypothesis'],images:true};
  const reply=read(q);
  assert.deepEqual(reply.rows,[['Apr 01','23']]);
  assert.equal(reply.excerpts[0],'Start hypothesis with caveats.');
  assert.deepEqual(reply.boundaries,[{leadingCut:false,trailingCut:false}]);
  assert.deepEqual(reply.figures[0].clip,{x:46,y:92,width:440,height:229});
  rows.push(row);assert.throws(()=>read(q),/AMBIGUOUS_ROW/);rows.pop();
  row.children[1].hidden=true;assert.throws(()=>read(q),/MERGED_OR_HIDDEN/);
  row.children[1].hidden=false;row.children[1].colSpan=2;assert.throws(()=>read(q));
  row.hidden=true;assert.throws(()=>read(q),/MISSING_ROW/);
});
