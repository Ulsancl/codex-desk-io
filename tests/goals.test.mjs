import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {readTable,endpoint} from '../skills/jarvis-io/web/extension/selection.mjs';

const read=file=>readFileSync(new URL('../skills/jarvis-io/web/extension/'+file,import.meta.url),'utf8');
test('extension permissions are scoped and no background tasks are installed',()=>{
  const manifest=JSON.parse(read('manifest.json'));
  assert.deepEqual(manifest.permissions,['activeTab','scripting']);
  assert.deepEqual(manifest.optional_host_permissions,['http://127.0.0.1/*']);
  for(const key of ['host_permissions','background','content_scripts','externally_connectable'])assert.ok(!(key in manifest));
  assert.doesNotMatch(read('popup.mjs'),/innerHTML|eval\(|cookies|captureVisibleTab|allFrames|\.storage\./);
});

test('pairing never accepts a remote host or an extra path',()=>{
  const token='a'.repeat(30)+'_-';
  assert.deepEqual(endpoint('52048-'+token),{url:'http://127.0.0.1:52048/table',key:token});
  for(const item of ['https://example.org','80-'+token,'65536-'+token,'10000-'+token+'/x','54001-a'])
    assert.throws(()=>endpoint(item));
});

function element(innerText,extra={}){
  return {innerText,tagName:'TD',colSpan:1,rowSpan:1,
    checkVisibility:()=>true,closest:()=>null,querySelector:()=>null,
    getBoundingClientRect:()=>({left:1,top:1,right:201,bottom:22,width:200,height:21}),...extra};
}
function fixture(){
  const selected=element('',{rows:[
    {cells:['Code','Count'].map(s=>element(s,{tagName:'TH'}))},
    {cells:[element(' 한글  표 '),element('03')]}
  ]});
  const lists={table:[element('',{checkVisibility:()=>false}),selected],h1:[element('Report')],
    figcaption:[element('Example chart')]};
  const scope={document:{querySelectorAll:s=>lists[s]},innerHeight:900,innerWidth:1400,
    location:{href:'https://example.org/report',hostname:'example.org'}};
  return {scope,selected,read:(figures=true)=>vm.runInNewContext('('+readTable.toString()+')(1,'+figures+')',scope)};
}
test('isolated function reads one visible table, header and explicitly requested captions',()=>{
  const {read}=fixture();
  const page=JSON.parse(JSON.stringify(read()));
  assert.deepEqual(page,{schema:1,url:'https://example.org/report',heading:'Report',figures:['Example chart'],
    table:{headers:['Code','Count'],rows:[['한글 표','03']]}});
  assert.equal(read(false).figures.length,0);
});
test('page table opt-in includes below-fold rows but never CSS-hidden rows',()=>{
  const {scope,selected}=fixture();
  const evaluate=(mode)=>vm.runInNewContext('('+readTable.toString()+')(1,false,'+mode+',true)',scope);
  selected.rows[1].cells[0].getBoundingClientRect=()=>({left:1,top:1200,right:101,bottom:1250,width:100,height:50});
  assert.equal(evaluate(false).problem,'clipped');
  assert.equal(evaluate(true).table.rows[0][0],'한글 표');
  selected.rows[1].cells[0].checkVisibility=()=>false;
  assert.equal(evaluate(true).problem,'clipped');
});
test('USGS hidden accordion yields local diagnostic without opening a panel',()=>{
  const {scope,selected}=fixture();
  scope.location={hostname:'www.usgs.gov',href:'https://www.usgs.gov/topic'};
  selected.checkVisibility=()=>false;
  const result=vm.runInNewContext('('+readTable.toString()+')(1,false,true,true)',scope);
  assert.equal(result.problem,'overview');
  assert.equal(result.table,undefined);
});
test('explicitly styled labels can serve as headers, unmarked data cannot',()=>{
  const {selected,read}=fixture();
  selected.rows[0].cells.forEach(c=>{c.tagName='TD'});
  assert.throws(()=>read());
  selected.rows[0].cells.forEach(c=>{
    c.querySelector=s=>s.startsWith('strong,')?{}:null;
  });
  const output=JSON.parse(JSON.stringify(read(false)));
  assert.deepEqual(output.layout,['styled_header']);
  assert.deepEqual(output.table.headers,['Code','Count']);
});
test('recognize a label column and an isolated closing link without dropping numeric rows',()=>{
  const {selected,read}=fixture();
  selected.rows[0].cells[0].innerText='';
  assert.throws(()=>read());
  selected.rows[1].cells[0].tagName='TH';
  const link=element('Further information',{tagName:'A'});
  const footer=element('Further information',{children:[link],colSpan:2,
    querySelector:name=>name==='a[href]'?link:null});
  selected.rows.push({cells:[footer]});
  const result=JSON.parse(JSON.stringify(read(false)));
  assert.deepEqual(result.layout,['reference_footer','blank_corner']);
  assert.equal(result.table.headers[0],'[row]');
  assert.equal(result.table.rows.length,1);
  link.innerText=footer.innerText='Total 220';
  assert.throws(()=>read());
});
test('rejects mixed controls, hidden content, malformed headers, merged cells and unsuitable locations',()=>{
  for(const fields of [{isContentEditable:true},{rowSpan:2},{colSpan:3},{querySelector:()=>({})},
    {closest:()=>({})},{checkVisibility:()=>false},{getBoundingClientRect:()=>({top:980})}]){
    const {selected,read}=fixture();
    Object.assign(selected.rows[1].cells[0],fields);
    assert.throws(()=>read());
  }
  const f=fixture();
  f.selected.rows[0].cells[1].innerText='Code';
  assert.throws(()=>f.read());
  for(const href of ['file:///local','https://example.org/?private','http://example.org/','https://example.org/#token']){
    const {scope,read}=fixture();
    scope.location.href=href;
    assert.throws(()=>read());
  }
});
