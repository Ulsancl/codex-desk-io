// Synthetic only. Same guard, same three concurrent tabs, same twelve requests.
// Compare separate lookups on reused handles with automatic per-tab grouping.
import { readFileSync } from 'node:fs';
import { runInNewContext,createContext,Script } from 'node:vm';
import { setTimeout as delay } from 'node:timers/promises';
import assert from 'node:assert/strict';

const snippet=name=>readFileSync(new URL('../skills/jarvis-io/web/references/'+name+'.md',import.meta.url),'utf8')
  .split(/```js\r?\n/)[1].split(/\r?\n```/)[0];
const {readSources,bindWebIO}=runInNewContext(
  snippet('guard')+'\n'+snippet('research')+'\n;({readSources,bindWebIO})',{}, {timeout:500});
const phrases=['접수일','마감일','요금','대상'];
const tabCount=3, delayMs=2, pairs=7;
const sample=i=>phrases.map((p,n)=>p+' '+i+'-'+n);
const expected=Array.from({length:tabCount},(_,i)=>sample(i)).flat();
let callback;

async function replay(grouped) {
  let calls=0,domReads=0;
  const roundtrip=async()=>{calls++;await delay(delayMs)};
  const sources=Array.from({length:tabCount},(_,i)=>{
    const address='https://example.test/doc/'+i,title='공개 자료 '+i;
    const context=createContext({document:{URL:address,title,body:{innerText:sample(i).join('\n')}}});
    const tab={id:i,url:async()=>{await roundtrip();return address},
      title:async()=>{await roundtrip();return title},
      playwright:{evaluate:async(fn,input)=>{
        domReads++;
        await roundtrip();
        callback??=new Script('('+fn.toString()+')(input)');
        context.input=input;
        return callback.runInContext(context);
      }}};
    return phrases.map(phrase=>({public:true,tab,address,title,phrases:[phrase]}));
  });
  const start=performance.now();
  const values=grouped
    ? Array.from(await readSources(sources.flat(),{parallel:tabCount}),r=>r.parts[0].text)
    : (await Promise.all(sources.map(async list=>{
        const {tab,address,title}=list[0];
        const io=await bindWebIO(tab,address,{expectedTitle:title});
        try {
          const out=[];
          for(const row of list) out.push(...await io.passages(row.phrases,101));
          return out;
        } finally {io.dispose()}
      }))).flat();
  const ms=performance.now()-start;
  assert.deepEqual(values,expected);
  assert.equal(domReads,grouped?tabCount:expected.length);
  return {ms,calls,domReads};
}

await replay(true);
await replay(false);
const runs={separate:[],grouped:[]};
for(let i=0;i<pairs;i++) {
  const order=i%2?['grouped','separate']:['separate','grouped'];
  for(const mode of order) runs[mode].push(await replay(mode==='grouped'));
}
function summarize(rows) {
  const times=rows.map(r=>Number(r.ms.toFixed(2)));
  const {calls,domReads}=rows[0];
  assert.ok(rows.every(r=>r.calls===calls&&r.domReads===domReads));
  return {calls,domReads,medianMs:[...times].sort((a,b)=>a-b)[Math.floor(times.length/2)],times};
}
const separate=summarize(runs.separate),grouped=summarize(runs.grouped);
assert.ok(grouped.calls<separate.calls);
console.log(JSON.stringify({synthetic:true,tabCount,delayMs,pairs,valuesPerRun:expected.length,
  separate,grouped},null,2));
