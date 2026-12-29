import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const read=name=>JSON.parse(readFileSync(new URL(name,import.meta.url),'utf8'));
const median=xs=>{
  assert(xs.length && xs.every(x=>Number.isFinite(x)&&x>=0));
  const t=[...xs].sort((a,b)=>a-b);
  return (t[(t.length-1)>>1]+t[t.length>>1])/2;
};
const results=read('ui-ms.json');
const table=[];
for (const [task,groups] of Object.entries(results)) {
  const r={task, n:groups.v3.length};
  for (const [name,samples] of Object.entries(groups)) {
    assert.equal(samples.length,r.n);
    r[name]=+median(samples).toFixed(3);
  }
  if (r.v2) {
    r['v2/v3']=+(r.v2/r.v3).toFixed(3);
    r['% less time']=+(100*(1-r.v3/r.v2)).toFixed(2);
  }
  table.push(r);
}
console.table(table);
const files=read('file-ms.json');
for (const [task,x] of Object.entries(files.results)) {
  assert.equal(x.length,files.iterations);
  assert.equal(median(x),files.medianMs[task]);
}
console.table(files.medianMs);
console.table(read('scan-results.json').rows.map(({bytesPerLine,medianMs})=>({bytesPerLine,...medianMs})));
