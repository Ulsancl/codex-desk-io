// Recalculate the paired measurements. No UI or data files are accessed.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const data=JSON.parse(readFileSync(new URL('v6-ms.json',import.meta.url),'utf8'));
const extra=JSON.parse(readFileSync(new URL('v6-additional.json',import.meta.url),'utf8'));
const checks=JSON.parse(readFileSync(new URL('v6-followup.json',import.meta.url),'utf8'));
const med=xs=>{
  const values=xs.slice().sort((a,b)=>a-b),n=values.length;
  return (values[n>>1]+values[(n-1)>>1])/2;
};
const summary={};
assert.deepEqual(Object.keys(data.appRuns),['excel','word','notepad']);
for(const [app,rows] of Object.entries(data.appRuns)){
  assert.equal(rows.length,8);
  for(const mode of ['standalone','mcp']){
    const trials=rows.filter(r=>r.mode===mode);
    assert.equal(trials.length,4);
    assert.deepEqual(trials.map(r=>r.pair).sort(),[1,2,3,4]);
    assert.equal(trials.filter(r=>r.position===1).length,2);
    for(const row of trials){
      assert.equal(row.dispatched,app==='excel'?3:2);
      assert([1,2].includes(row.position));
      assert(row.elapsed>=row.host && row.host>=row.process);
      assert(row.elapsed>=row.manualWait && row.manualWait>=0);
      assert.deepEqual(Object.keys(row.grade),['source','typed','stored','reopened','closed']);
      assert(Object.values(row.grade).every(v=>typeof v==='boolean'));
    }
    const paired=trials.map(r=>rows.find(t=>t.mode!==mode&&t.pair===r.pair));
    assert(paired.every((r,i)=>r.position!==trials[i].position));
    const all=trials.map(r=>r.elapsed);
    summary[app+' '+mode]={
      'wall ms':med(all),min:Math.min(...all),max:Math.max(...all),
      'work ms':+med(trials.map(r=>r.steps.readAndType+(r.steps.commit??0)+r.steps.readAndSave)).toFixed(2),
      'approval ms':trials.reduce((a,b)=>a+b.manualWait,0),
      exact:trials.filter(r=>Object.values(r.grade).every(Boolean)).length,
      wins:trials.filter((r,i)=>r.elapsed<paired[i].elapsed).length,
      vetoes:trials.reduce((a,b)=>a+b.preInputVetoes,0),
      'saved time %':mode==='mcp'?+(100*(1-med(all)/med(paired.map(r=>r.elapsed)))).toFixed(1):null
    };
  }
}
console.table(summary);

function compare(label,before,after){
  assert.equal(before.length,after.length);
  assert(before.length>0&&[...before,...after].every(t=>Number.isFinite(t)&&t>0));
  const a=med(before),b=med(after);
  return {label,n:before.length,beforeMs:+a.toFixed(3),afterMs:+b.toFixed(3),
          savedPct:+(100*(1-b/a)).toFixed(1),ratio:+(a/b).toFixed(2)};
}
const web=extra.web.cases;
assert.equal(web.length,8);
assert.equal(new Set(web.map(r=>r.run)).size,8);
assert.deepEqual([...extra.web.order].sort(),web.map(r=>r.run).sort());
assert(web.every(r=>r.web>0&&r.domains===2&&r.nonweb===0&&r.exact===45));
assert.equal(extra.documents.length,8);
assert(extra.documents.every(r=>r.verified));
const metrics=[
  compare('CLI live web, default vs profile',
    ...['default','profile'].map(k=>web.filter(r=>r.run.startsWith('web-'+k)).map(r=>r.ms))),
  compare('Excel + Word + text, v5 vs v6',
    ...['v5','v6'].map(k=>extra.documents.filter(r=>r.revision===k).map(r=>r.outerMs))),
  compare('MCP initialize + list',extra.discovery.before,extra.discovery.after),
  ...extra.frames.map(s=>{
    assert(s.samePixels);
    return compare('DIB decode + contrast '+s.size.join('x'),s.beforeMs,s.afterMs);
  })
];
console.table(metrics);

const followup=[];
for(const [app,rows] of Object.entries(checks.saveRuns)){
  assert.equal(rows.length,4);
  for(const mode of ['standalone','mcp']){
    const own=rows.filter(r=>r.mode===mode);
    assert.deepEqual(own.map(r=>r.pair),[1,2]);
    assert.deepEqual(own.map(r=>r.position).sort(),[1,2]);
    for(const r of own){
      if(r.completed)assert(r.stored&&r.typed&&r.requested&&!r.stopped);
      else assert(r.commands===0&&r.stopped&&!r.stored&&!r.typed);
    }
    followup.push({app,mode,attempts:own.length,completed:own.filter(r=>r.completed).length,
      'success ms':own.filter(r=>r.completed).map(r=>r.elapsed).join(', '),
      'stopped ms':own.filter(r=>!r.completed).map(r=>r.elapsed).join(', ')});
  }
}
console.table(followup);
console.table(checks.cli.interactive.map(c=>{
  assert(c.elapsed>=c.endTool&&c.endTool-c.startTool>=c.mcpMs&&c.approvalWaitMs===null);
  return {status:c.status,cliMs:c.elapsed,toolWithApprovalMs:c.endTool-c.startTool,
          mcpMs:c.mcpMs,waitTargetMs:c.waitTargetMs??null,processingMs:c.serverMs?+(c.serverMs-c.waitTargetMs).toFixed(3):null};
}));
