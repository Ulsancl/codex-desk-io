import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const raw=JSON.parse(readFileSync(new URL('./v4-ms.json',import.meta.url),'utf8'));
const median=a=>{
  assert(a.length>0 && a.every(v=>Number.isFinite(v)&&v>=0));
  const t=a.slice().sort((x,y)=>x-y);
  return (t[t.length>>1]+t[(t.length-1)>>1])/2;
};
const stats={};
for(const name of ['lookup','passages','toggle','reject']){
  const {direct,v3,v4}=raw[name];
  assert(direct.length===v3.length&&v3.length===v4.length);
  stats[name]={n:v4.length,direct:median(direct),v3:median(v3),v4:median(v4),
    'time saved vs v3 (%)':+(100*(1-median(v4)/median(v3))).toFixed(2)};
}
console.table(stats);
console.table(Object.fromEntries(Object.entries(raw.capture).map(([key,a])=>[key,{n:a.length,ms:median(a)}])));
console.table(raw.approvalBatches);
