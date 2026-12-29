import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const read = name=>readFileSync(new URL('../skills/jarvis-io/web/references/'+name+'.md',import.meta.url),'utf8')
  .split(/```js\r?\n/)[1].split(/\r?\n```/)[0];
const {reviewTab,wholeView}=runInNewContext(read('vision')+'\n;({reviewTab,wholeView})',{}, {timeout:500});
const bind=runInNewContext(read('guard')+'\n;bindWebIO',{}, {timeout:500});
const url='https://example.test/event';
function fixture() {
  const s={url,title:'Schedule',on:false,hidden:false,disabled:false,forms:false,n:1,
    content:'시각 08:00',shots:0,actions:0,shift:0,ready:true};
  function element(tag,label) {
    return {tagName:tag,innerText:label,isConnected:true,complete:s.ready,naturalWidth:440,
      getAttribute:name=>name==='aria-pressed'?String(s.on):name==='alt'?'그래프':null,
      hasAttribute:()=>false, matches:()=>s.disabled,closest:()=>s.forms,
      getBoundingClientRect:()=>({left:12+s.shift,top:50,width:440,height:130})};
  }
  const root={...element('MAIN',''),querySelectorAll:sel=>sel.startsWith('img')?[element('IMG','')]:
    sel.startsWith('h1')?[element('H1','안내')]:sel.startsWith('button')?[element('BUTTON','Mute')]:[element('P',s.content)]};
  const doc={get URL(){return s.url},get title(){return s.title},body:{innerText:'시각 08:00'},
    querySelectorAll:sel=>sel==='main'?Array(s.n).fill(root):Array(s.n).fill(element('BUTTON','Mute'))};
  const context={document:doc,window:{scrollX:1,scrollY:2},
    getComputedStyle:()=>({display:'block',visibility:s.hidden?'hidden':'visible',opacity:'1'})};
  const tab={url:async()=>s.url,title:async()=>s.title,
    getScreenshot:async opt=>{assert.equal(opt.emit,false);s.shots++;s.onCapture?.();return new Uint8Array([1])},
    playwright:{evaluate:async(fn,input)=>runInNewContext('('+fn.toString()+')(input)',{...context,input},{timeout:500}),
      getByRole:()=>({press:async()=>{s.actions++;s.on=!s.on}})}};
  return {s,tab};
}
test('inspect headings, visible text, buttons and document-relative image bounds without capturing',async()=>{
  const {s,tab}=fixture(),ctx=await reviewTab(tab,url);
  assert.equal(ctx.text,s.content);assert.equal(ctx.heading[0],'안내');
  assert.equal(ctx.buttons[0],'Mute');assert.equal(ctx.media[0].clip.x,13);
  assert.equal(ctx.media[0].clip.y,52);assert.equal(ctx.media[0].ready,true);
  assert.equal(s.shots,0);assert.equal(s.actions,0);
});
test('empty, hidden, ambiguous and changed regions fail closed',async()=>{
  for (const change of [{n:0},{n:2},{hidden:true},{forms:true},{url:url+'?changed'}]){
    const {s,tab}=fixture();Object.assign(s,change);
    await assert.rejects(wholeView(tab,url));assert.equal(s.shots,0);
  }
});
test('whole view withholds frames if text, location, media load or URL change',async()=>{
  for (const change of [{content:'changed'},{shift:17},{ready:false},{url:url+'?changed'}]){
    const {s,tab}=fixture();s.onCapture=()=>Object.assign(s,change);
    await assert.rejects(wholeView(tab,url));
    assert.equal(s.shots,1);
  }
});
test('truncated scope is marked, no broadening on invalid selector, one shot only',async()=>{
  const {s,tab}=fixture();const info=await reviewTab(tab,url,'main',3);
  assert.equal(info.truncated,true);assert.equal(info.text.length,3);
  await assert.rejects(reviewTab(tab,url,'*'));
  assert.equal((await wholeView(tab,url)).data.length,1);assert.equal(s.shots,1);
});
test('simple fast toggle rechecks displayed name, state, eligibility and page',async()=>{
  for(const change of [{n:2},{n:0},{on:true},{forms:true},{hidden:true},{disabled:true},{url:url+'/new'},{title:'another'}]){
    const {s,tab}=fixture();const io=await bind(tab,url);
    const press=await io.toggle('Mute',false,{simple:true});Object.assign(s,change);
    await assert.rejects(press('Enter'));assert.equal(s.actions,0);
  }
});
test('fast action can execute once, and only with an allowed key',async()=>{
  const {s,tab}=fixture();const io=await bind(tab,url);
  const first=await io.toggle('Mute',false,{simple:true});
  await assert.rejects(first('Delete'));assert.equal(s.actions,0);
  const press=await io.toggle('Mute',false,{simple:true});
  assert.equal((await press('Enter')).verified,true);
  await assert.rejects(press('Enter'));assert.equal(s.actions,1);
});
test('page title is checked inside the public DOM read',async()=>{
  const {s,tab}=fixture();const io=await bind(tab,url);
  assert.equal((await io.passages(['시각']))[0],'시각 08:00');
  s.title='changed';
  await assert.rejects(io.passages(['시각']),/Page changed/);
});
