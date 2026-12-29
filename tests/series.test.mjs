import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {checkJarvisSeries,parseJarvisSeries,readJarvisSeries,readSeriesBatch} from '../skills/jarvis-io/web/scripts/series.mjs';

const select={headers:['year','value','err'],columns:[0,1,2],unitMarker:'unit ppm',from:2020,through:2022};
const content='# unit ppm\r\n# year    value err\n  2021  -1.070    0.01\n2020  0.0  0\n2022  8.962  0';
function mock(id='A'){
  const address='https://example.org/annual.txt';
  const title=address.slice(8);
  const state={url:address,title,reads:0,doc:{contentType:'text/plain',title:'',URL:address,body:{innerText:content}}};
  const tab={id,title:async()=>state.title,url:async()=>state.url,playwright:{
    evaluate:async(fn,x)=>{
      state.reads++;
      const out=runInNewContext('('+fn.toString()+')(x)',{document:state.doc,x},{timeout:300});
      if(state.changed)state.title='new';
      return out;
    }}};
  return {state,tab,options:{address,title,select,public:true}};
}
test('exact header and unit, physical line, chronological ordering, precision and zero',async()=>{
  const {tab,options}=mock();
  const result=await readJarvisSeries(tab,options);
  assert.equal(result.coverage,'complete');
  assert.equal(result.headerLine,2);
  assert.deepEqual(result.lines,[4,3,5]);
  assert.deepEqual(result.table.rows,[['2020','0.0','0'],['2021','-1.070','0.01'],['2022','8.962','0']]);
  assert.ok(!JSON.stringify(result).includes('example.org'));
});

test('missing months are listed and month number spelling does not hide duplicates',()=>{
  const plan={...select,headers:['y','m','value'],monthColumn:1,through:2020};
  const text='# unit ppm\n# y m value\n2020 12 0\n2020 01 -10.60';
  const result=parseJarvisSeries(text,plan);
  assert.equal(result.coverage,'partial');
  assert.equal(result.missing.length,10);
  assert.equal(result.missing[0],'2020-02');
  assert.deepEqual(result.table.rows,[['2020','01','-10.60'],['2020','12','0']]);
  assert.throws(()=>parseJarvisSeries(text+'\n2020 1 0',plan),/DUPLICATE/);
  assert.throws(()=>parseJarvisSeries(text+'\n2020 13 0',plan),/MONTH/);
});

test('missing units, wrong lengths and ambiguous public sources block the full selection',()=>{
  for(const bad of [
    content.replace('ppm','ppmv'),content.replace('unit','preunit'),content.replace('ppm','ppb'),
    content.replace('value','new'),content.replace('8.962','8.962 #'),content+'\n2021 12 0',
    content.replace('8.962','NA'),content+'\n# year value err',content+'\n2022 2.0 0.02 unexpected'])
    assert.throws(()=>parseJarvisSeries(bad,select));
  assert.throws(()=>parseJarvisSeries('x'.repeat(8193),select),/LINE_TOO_LONG/);
  for(const patch of [
    {columns:[1,2]},{through:2015},{columns:[0,1,1]},{headers:[]},{from:1000,through:2200},
    {from:false},{unitMarker:''},{monthColumn:0},{extra:true}])
    assert.throws(()=>checkJarvisSeries({...select,...patch}));
});

test('target validated before and after, no fallback on error or cancellation',async()=>{
  const {tab,options,state}=mock();
  for(const wrong of [{public:false},{address:options.address+'?auth=evenDummy'},
                      {address:'https://hidden@host.com/test.txt'},{title:''}])
    await assert.rejects(readJarvisSeries(tab,{...options,...wrong}));
  const stop=new AbortController();stop.abort();
  await assert.rejects(readJarvisSeries(tab,options,stop.signal),/abort/i);
  assert.equal(state.reads,0);
  state.doc.contentType='text/html';
  await assert.rejects(readJarvisSeries(tab,options),/CHECK_PUBLIC/);
  state.doc.contentType='text/plain';state.changed=true;
  await assert.rejects(readJarvisSeries(tab,options),/PAGE_CHANGED/);
  assert.equal(state.reads,2);
});

test('same-tab reads coalesce only within the current bounded batch',async()=>{
  const first=mock('left'),second=mock('right');
  const a={...first.options,tab:first.tab},b={...second.options,tab:second.tab};
  const rows=await readSeriesBatch([a,b,{...a,select:{...select,through:2020}}]);
  assert.equal(first.state.reads,1);assert.equal(second.state.reads,1);
  assert.equal(rows[2].table.rows.length,1);
  assert.equal(rows[0].table.rows.length,3);
  await readSeriesBatch([a]);
  assert.equal(first.state.reads,2);
  await assert.rejects(readSeriesBatch([a,{...a,tab:{...a.tab}}]),/CONFLICTING_TAB/);
  await assert.rejects(readSeriesBatch([a,{...b,select:{}}]),/CHECK_SERIES_PLAN/);
  assert.equal(first.state.reads,2);
  second.state.changed=true;
  await assert.rejects(readSeriesBatch([a,b]),/PAGE_CHANGED/);
});
