// Compare independent imports with one multi-sheet read on a local workbook.
// Usage: node bench/read-book.mjs INPUT.xlsx SHEET RANGE SHEET RANGE ...
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {deepStrictEqual,ok} from 'node:assert/strict';
const cli=fileURLToPath(new URL('../skills/jarvis-io/scripts/sheet.mjs',import.meta.url));
const [input,...plan]=process.argv.slice(2);
ok(plan.length>=4 && plan.length%2===0 && plan.length<=32,'Provide 2 to 16 sheet-range pairs');
function run(...args){
  const out=execFileSync(process.execPath,[cli,...args],
    {windowsHide:true,timeout:30000,maxBuffer:2*1024*1024,stdio:['ignore','pipe','pipe'],encoding:'utf8'});
  return JSON.parse(out);
}
function single(){
  const areas=[];
  for(let i=0;i<plan.length;i+=2){
    const {sheet,range,values}=run('read',input,plan[i],plan[i+1]);
    areas.push({sheet,range,values});
  }
  return areas;
}
const once=()=>run('read-book',input,...plan).areas;
const samples={separate:[],batch:[]};
let reference;
for(let i=0;i<4;i++){
  for(const method of i%2?[once,single]:[single,once]){
    const begin=performance.now();
    const values=method();
    samples[method===once?'batch':'separate'].push(+(performance.now()-begin).toFixed(2));
    if(!reference)reference=values;
    deepStrictEqual(values,reference);
  }
}
function median(items){
  const sorted=items.slice().sort((a,b)=>a-b);
  return (sorted[1]+sorted[2])/2;
}
const baseline=median(samples.separate),after=median(samples.batch);
console.log(JSON.stringify({pairs:4,areas:reference.length,cells:reference.reduce((n,r)=>n+r.values.flat().length,0),
  exact:true,ms:samples,baseline,after,savedPercent:+((1-after/baseline)*100).toFixed(1)}));
