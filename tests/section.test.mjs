import test from 'node:test';
import assert from 'node:assert/strict';
import { runInNewContext } from 'node:vm';
import { collectJarvisSection, readJarvisSection } from '../skills/jarvis-io/web/scripts/section.mjs';

const request={address:'https://example.org/article',title:'Public',root:'main',heading:'자료',public:true,
               terms:['10 kg','동일','없음','문서','숨김']};
const shot={...request,wholeViewport:true,figure:1};
function example(){
  const s={shots:0,calls:0,title:request.title,url:request.address,roots:1};
  const node=(tag,innerText='',attrs={})=>{
    const item={tagName:tag.toUpperCase(),innerText,children:[],height:35,width:140,left:12,top:10,...attrs};
    item.add=(...children)=>{for(const child of children){child.parentElement=item;item.children.push(child)}return item};
    item.getBoundingClientRect=()=>({width:item.width,height:item.height,left:item.left,top:item.top});
    item.matches=sel=>sel.startsWith('[hidden]')?(item.block===true||['FORM','SELECT','TEXTAREA'].includes(item.tagName)):
                     sel.split(',').includes(item.tagName.toLowerCase());
    item.querySelectorAll=sel=>item.children.flatMap(n=>[...(n.matches(sel)?[n]:[]),...n.querySelectorAll(sel)]);
    item.closest=sel=>item.matches(sel)?item:item.parentElement?.closest(sel);
    item.querySelector=sel=>item.querySelectorAll(sel)[0]??null;
    return item;
  };
  const main=node('main'),heading=node('h1','자료'),sub=node('h2','관찰');
  const body=node('p','  문서     10 kg  동일  동일 ');
  const figure=node('figure'),picture=node('img','',{complete:true,naturalWidth:940});
  const figText=node('div','그림 1. 현황');
  figure.add(node('a').add(picture),figText);
  const chart=node('table'),rows=[node('tr','기준'),node('tr','10 kg')];
  chart.add(node('caption','측정표'),...rows);
  const nested=node('table').add(node('tr').add(node('table').add(node('tr','내부'))));
  const other=node('figure').add(node('svg','',{top:620}),node('figcaption','기호'));
  main.add(node('h1','이전'),node('p','10 kg'),heading,sub,body,figure,chart,
           node('form').add(node('p','숨김')),node('div','',{transparent:true}).add(node('p','숨김')),
           node('p','숨김').add(node('textarea')),node('h2','결과'),node('p','문서'),nested,other,
           node('h1','다음'),node('p','10 kg'));
  const context={
    document:{get URL(){return s.url},get title(){return s.title},
              querySelectorAll:sel=>sel==='main'?Array(s.roots).fill(main):[]},
    window:{scrollX:7,scrollY:3,innerWidth:650,innerHeight:560},
    getComputedStyle:e=>({display:'block',visibility:e.invisible?'hidden':'visible',opacity:e.transparent?'0':'1'})
  };
  const tab={id:'own',url:async()=>s.url,title:async()=>s.title,
    getScreenshot:async opts=>{assert.deepEqual(opts,{emit:false});s.shots++;s.change?.();return Uint8Array.of(1,2)},
    playwright:{evaluate:async(fn,plan)=>{
      s.calls++;
      return JSON.parse(JSON.stringify(runInNewContext('('+fn.toString()+')(p)',{...context,p:plan},{timeout:500})));
    }}};
  return {tab,s,node,context,main,heading,sub,body,figure,figText,picture,chart,rows};
}

test('one bounded public section, captions, page coordinates and repeated terms',async()=>{
  const {tab,s}=example();
  const data=await readJarvisSection(tab,request);
  assert.equal(s.calls,1);assert.equal(s.shots,0);
  assert.deepEqual(data.matches.map(v=>v.status),['unique','multiple','missing','multiple','missing']);
  assert.equal(data.matches[0].section,'관찰');
  assert.equal(data.matches[0].paragraph,1);
  assert.equal(data.paragraphs,2);
  assert.equal(data.figures[0].association,'figure-text');
  assert.equal(data.figures[1].association,'caption');
  assert.deepEqual(data.figures.map(v=>v.view),['inside','outside']);
  assert.deepEqual(data.figures[0].box,[19,13,140,35]);
  assert.deepEqual(data.tables.map(v=>v.rows),[2,null]);
  assert.equal(data.tables[1].nested,true);
  assert.equal(JSON.stringify(data).includes('숨김'),false);
});

test('comparison across three independent read payloads',async()=>{
  const {tab}=example();
  const get=part=>tab.playwright.evaluate(collectJarvisSection,{...request,part});
  const [all,p,f,t]=await Promise.all(['all','paragraphs','figures','tables'].map(get));
  assert.deepEqual(all,{...p,figures:f.figures,tables:t.tables});
  assert.equal((await readJarvisSection(tab,{...request,heading:'관찰'})).figures.length,1);
});

test('outer heading boundary and protected or ambiguous content',async()=>{
  const {tab,main,node,figure,rows,figText}=example();
  rows[0].invisible=true;
  figText.innerText='just nearby';
  const text=await readJarvisSection(tab,request);
  assert.equal(text.tables[0].rows,null);
  assert.equal(text.figures[0].caption,'');
  figure.add(node('img'));
  assert.equal((await readJarvisSection(tab,request)).figures[0].ambiguous,true);
  main.add(node('h1','자료'));
  await assert.rejects(readJarvisSection(tab,request),/CHECK_SECTION/);
});

test('no read on unapproved, malformed, cancelled or unbound requests',async()=>{
  const {tab,s}=example();
  for(const invalid of [{public:false},{public:'true'},{root:'*'},{heading:''},{heading:'자료\n'},
     {terms:['a','a ']},{terms:['x'.repeat(91)]},{title:'changed'},{address:'https://example.org/a?token=1'},
     {address:'https://name:p@example.org/'},{address:'file:///image.png'},{image:true},
     {wholeViewport:true},{wholeViewport:'yes',figure:1},{figure:2},{figure:true,wholeViewport:true}]){
    await assert.rejects(readJarvisSection(tab,{...request,...invalid}));
  }
  await assert.rejects(readJarvisSection(tab,request,AbortSignal.abort()));
  assert.equal(s.calls+s.shots,0);
});

test('single authorized viewport only if the requested figure is geometrically in view',async()=>{
  const {tab,s}=example();
  assert.equal((await readJarvisSection(tab,shot)).image.byteLength,2);
  assert.equal(s.calls,2);assert.equal(s.shots,1);
  for(const fields of [{complete:false},{naturalWidth:0},{left:-1},{top:559},{width:700}]){
    const f=example();
    Object.assign(f.picture,fields);
    await assert.rejects(readJarvisSection(f.tab,shot),/FIGURE_NOT_READY_IN_VIEW/);
    assert.equal(f.s.shots,0);
  }
});

test('suppress pixels on changed URL, tab, viewport, figure, evidence or cancellation',async()=>{
  for(const update of [f=>f.s.url+='?changed',f=>f.s.title='new',f=>f.picture.left++,
      f=>f.context.window.scrollY++,f=>f.tab.id='new',f=>f.figText.innerText='Figure 5. changed',
      f=>f.picture.complete=false,f=>f.body.innerText='누락',f=>f.controller.abort()]){
    const f=example();
    f.controller=new AbortController();
    f.s.change=()=>update(f);
    await assert.rejects(readJarvisSection(f.tab,shot,f.controller.signal));
    assert.equal(f.s.shots,1);
  }
});
