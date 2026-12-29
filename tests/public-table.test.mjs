import assert from 'node:assert/strict';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import { collectJarvisGrid, makeJarvisGrid, readJarvisTable } from '../skills/jarvis-io/web/scripts/public-table.mjs';

const td=(text,extra={})=>({text,kind:'TD',scope:null,rs:null,cs:null,...extra});
const th=(text,extra={})=>td(text,{kind:'TH',scope:'col',...extra});
const row=(cells,group=0,section='TBODY')=>({cells,group,section});
const fixture=()=>[
  row([td('',{rs:'2'}),th('도시',{cs:'2'}),th('농촌',{cs:'2'})]),
  row([th('신청'),th('등록'),th('신청'),th('등록')]),
  row([th('봄',{scope:'row'}),td('30,001'),td('0'),td(''),td('14.80')]),
  row([th('가을',{scope:'row'}),td('-1'),td('3'),td('25'),td('1')])
];
const url='https://example.org/report#enrollment';
const opts={public:true,address:url,title:'분기별 신청 현황',root:'main',headers:[
  ['','도시','농촌'],['신청','등록','신청','등록']]};

function mock(){
  const state={url,title:opts.title,tables:1,roots:1,reads:0,captures:0,caption:'',left:20,width:80,blocked:false,mutate:false};
  const visible={display:'block',visibility:'visible',opacity:'1'};
  const node=fields=>({
    closest:()=>null,getBoundingClientRect:()=>({width:state.width,height:60,left:state.left,top:36,right:state.left+state.width,bottom:96}),
    querySelector:()=>null,querySelectorAll:()=>[],...fields
  });
  const grid=fixture();
  const rows=()=>grid.map(r=>node({querySelectorAll:key=>key!=='th,td'?[]:r.cells.map(c=>node({
    innerText:c.text,tagName:c.kind,hidden:c.hidden,
    getAttribute:k=>({colspan:c.cs,rowspan:c.rs,scope:c.scope,headers:c.headers})[k]??null
  }))}));
  const table=node({
    querySelector:key=>key==='caption'?state.caption&&node({innerText:state.caption}):
      key==='table'?null:state.blocked?node({}):null,
    querySelectorAll:key=>key==='tr'?rows():[node({tagName:'TBODY',querySelectorAll:rows})]
  });
  const root=node({querySelectorAll:key=>key==='table'?Array(state.tables).fill(table):[]});
  const doc={URL:url,title:state.title,querySelectorAll:key=>key==='main'?Array(state.roots).fill(root):[]};
  const tab={id:'workspace',url:async()=>state.url,title:async()=>state.title,
    getScreenshot:async({emit})=>{
      assert.equal(emit,false);state.captures++;
      if(state.mutate)grid[2].cells[2].text='9';
      return Uint8Array.of(1,2,3);
    },
    playwright:{evaluate:async(fn,plan)=>{
      assert.equal(fn,collectJarvisGrid);state.reads++;
      const result=runInNewContext('('+fn.toString()+')(plan)',{
        plan,document:doc,getComputedStyle:e=>e.hidden?{...visible,opacity:'0'}:visible,
        window:{scrollX:0,scrollY:0,innerWidth:700,innerHeight:412}
      },{timeout:400});
      if(state.switch)state.url='https://example.org/elsewhere';
      return JSON.parse(JSON.stringify(result));
    }}
  };
  return {state,grid,tab,doc};
}

test('hierarchical labels preserve units, raw values, zero, blanks and merged origins',async()=>{
  const {state,tab}=mock();
  const result=await readJarvisTable(tab,opts);
  assert.deepEqual(result.columns,[[''],['도시','신청'],['도시','등록'],['농촌','신청'],['농촌','등록']]);
  assert.deepEqual(result.data[0].values,['봄','30,001','0','','14.80']);
  assert.deepEqual(result.spans,[[0,0,2,1],[0,1,1,2],[0,3,1,2]]);
  assert.deepEqual(result.data[1].rowHeaders,['가을']);
  assert.equal(state.reads,1);assert.equal(state.captures,0);
  assert.ok(!JSON.stringify(result).includes('https://'));
});

test('grouped row headers carry context but do not double count values',()=>{
  const parsed=makeJarvisGrid([
    row([th('구역'),th('기간'),th('값')],0,'THEAD'),
    row([th('동부',{rs:'2',scope:'rowgroup'}),th('봄',{scope:'row'}),td('42',{rs:'2'})],1),
    row([th('여름',{scope:'row'})],1),
    row([th('서부',{scope:'row'}),td('가을'),td('')],2)
  ],1);
  assert.deepEqual(parsed.data[1].values,[null,'여름',null]);
  assert.deepEqual(parsed.data[1].rowHeaders,['동부','여름']);
  assert.equal(parsed.data[2].values[2],'');
  assert.deepEqual(parsed.spans,[[1,0,2,1],[1,2,2,1]]);
});

test('ambiguous, stale, hidden, complex, and truncated tables are withheld',async()=>{
  for(const [key,value,reason] of [['tables',2,'AMBIGUOUS'],['roots',2,'ROOT'],
    ['tables',0,'TABLE_NOT_FOUND'],['caption','other','TABLE_NOT_FOUND'],['switch',true,'PAGE_CHANGED'],
    ['blocked',true,'NON_TEXT_TABLE']]){
    const {state,tab}=mock();state[key]=value;
    await assert.rejects(readJarvisTable(tab,opts),new RegExp(reason));
    assert.equal(state.captures,0);
  }
  for(const change of [{headers:'a'},{hidden:true}]){
    const {grid,tab}=mock();Object.assign(grid[3].cells[2],change);
    await assert.rejects(readJarvisTable(tab,opts),/COMPLEX_CELL/);
  }
  const {tab}=mock();
  await assert.rejects(readJarvisTable(tab,{...opts,limit:1}),/CHECK_ROWS/);
});

test('image request must cover an authorized viewport with the table stable and fully visible',async()=>{
  const {tab,state}=mock();
  const plan={...opts,viewport:true};
  const result=await readJarvisTable(tab,plan);
  assert.equal(state.reads,2);assert.equal(state.captures,1);
  assert.deepEqual(result.image,Uint8Array.of(1,2,3));
  state.left=680;
  await assert.rejects(readJarvisTable(tab,plan),/TABLE_NOT_IN_VIEW/);
  assert.equal(state.captures,1);
  state.left=20;state.mutate=true;
  await assert.rejects(readJarvisTable(tab,plan),/TABLE_CHANGED/);
  assert.equal(state.captures,2);
});

test('unapproved and unbounded plans do not inspect a tab',async()=>{
  const {state,tab}=mock();
  for(const change of [{public:false},{public:undefined},{viewport:'true'},{title:''},{headers:[['']]},
    {headers:[]},{limit:401},{root:'main table'},{selector:'*'},
    {address:'https://who:pass@example.org/data'},{address:url+'?query=test'},
    {address:'http://example.org/document'},{address:'file:///dummy'}]){
    await assert.rejects(readJarvisTable(tab,{...opts,...change}),/CHECK_SCOPE/);
  }
  const cancelled=new AbortController();cancelled.abort();
  await assert.rejects(readJarvisTable(tab,opts,cancelled.signal),/abort/i);
  assert.equal(state.reads,0);
  const {doc}=mock();assert.equal(doc.URL,url);
});

test('bad geometry, ambiguous row groups and hostile sizes never produce a partial result',()=>{
  for(const invalid of ['0','-1','500','1e3','+2','02',1,NaN]){
    const rows=fixture();rows[2].cells[1].rs=invalid;
    assert.throws(()=>makeJarvisGrid(rows,2),/BAD_SPAN/);
  }
  const ragged=fixture();ragged[2].cells.pop();
  assert.throws(()=>makeJarvisGrid(ragged,2),/RAGGED/);
  const c=fixture();c[0].cells[0].rs='3';
  assert.throws(()=>makeJarvisGrid(c,2),/SPAN_LIMIT/);
  const d=fixture();d[2].cells[1].rs='2';d[3].group=1;
  assert.throws(()=>makeJarvisGrid(d,2),/GROUP_BOUNDARY/);
  const e=fixture();e[2].cells[2].rs='2';e[3].cells[1].cs='2';
  assert.throws(()=>makeJarvisGrid(e,2),/OVERLAP/);
  const f=fixture();f[2].cells[1].text='a'.repeat(513);
  assert.throws(()=>makeJarvisGrid(f,2),/BAD_CELL/);
});
