// Standalone read-only operations. Define these functions in a supported browser
// runtime, outside the page. No imports, network requests or injected scripts.
const collectJarvisGrid=({address,title,root,headers,caption,limit})=>{
  if(document.URL!==address||document.title!==title)return {error:'PAGE_CHANGED'};
  const roots=document.querySelectorAll(root);
  if(roots.length!==1)return {error:'ROOT'};
  const excluded='[hidden],[aria-hidden=true],form,input,select,button,textarea,[contenteditable],iframe,video,canvas,svg,img';
  const visible=e=>{
    const s=getComputedStyle(e),r=e.getBoundingClientRect();
    if(!(r.width>0&&r.height>0&&s.display!=='none'&&s.visibility==='visible'&&
         s.opacity!=='0'&&!e.closest(excluded)))return false;
    for(let p=e.parentElement;p;p=p.parentElement){
      const parent=getComputedStyle(p);
      if(parent.opacity==='0'||parent.display==='none'||parent.visibility!=='visible')return false;
    }
    return true;
  };
  const text=e=>e.innerText.replace(/\s+/g,' ').trim();
  const tables=Array.from(roots[0].querySelectorAll('table'));
  if(tables.length>80)return {error:'SCOPE_TOO_LARGE'};
  const found=[];
  for(const t of tables){
    if(!visible(t)||t.querySelector('table'))continue;
    const cap=t.querySelector('caption');
    if((cap&&!visible(cap))||(cap?text(cap):'')!==caption)continue;
    const rows=Array.from(t.querySelectorAll('tr'));
    if(rows.length<headers.length)continue;
    const ok=headers.every((wanted,i)=>{
      const cells=Array.from(rows[i].querySelectorAll('th,td'));
      return cells.length===wanted.length&&cells.every((c,j)=>visible(c)&&text(c)===wanted[j]);
    });
    if(ok)found.push(t);
  }
  if(found.length!==1)return {error:found.length?'AMBIGUOUS_TABLE':'TABLE_NOT_FOUND'};
  const table=found[0];
  if(table.querySelector(excluded))return {error:'NON_TEXT_TABLE'};
  const groups=Array.from(table.querySelectorAll('thead,tbody,tfoot'));
  const output=[];
  let chars=0,qty=0;
  for(let g=0;g<groups.length;g++){
    const group=groups[g];
    for(const row of group.querySelectorAll('tr')){
      if(!visible(row)||output.length>=headers.length+limit)return {error:'CHECK_ROWS'};
      const cells=[];
      for(const cell of row.querySelectorAll('th,td')){
        if(!visible(cell)||cell.getAttribute('headers')!==null||
           Array.from(cell.querySelectorAll('*')).some(x=>!visible(x)))return {error:'COMPLEX_CELL'};
        const v=text(cell);
        if(v.length>512||(chars+=v.length)>64000||++qty>4096)return {error:'TABLE_TOO_LARGE'};
        cells.push({text:v,kind:cell.tagName,scope:cell.getAttribute('scope'),
                    rs:cell.getAttribute('rowspan'),cs:cell.getAttribute('colspan')});
      }
      output.push({group:g,section:group.tagName,cells});
    }
  }
  if(output.length!==table.querySelectorAll('tr').length)return {error:'ROW_GROUP'};
  const r=table.getBoundingClientRect();
  return {rows:output,clip:{
    x:Math.floor(r.left+window.scrollX),y:Math.floor(r.top+window.scrollY),
    width:Math.ceil(r.right+window.scrollX)-Math.floor(r.left+window.scrollX),
    height:Math.ceil(r.bottom+window.scrollY)-Math.floor(r.top+window.scrollY)
  },viewport:[window.scrollX,window.scrollY,window.innerWidth,window.innerHeight]};
};

const makeJarvisGrid=(rows,depth)=>{
  const fail=code=>{throw Error(code)};
  const size=(raw,max)=>raw===null?1:
    typeof raw==='string'&&/^[1-9][0-9]{0,2}$/.test(raw)&&Number(raw)<=max?Number(raw):fail('BAD_SPAN');
  if(!Array.isArray(rows)||rows.length>408||!Number.isInteger(depth)||depth<1||depth>8||
      rows.length<=depth)fail('BAD_GRID');
  const plane=rows.map(()=>[]),spans=[];
  let width=0,total=0,chars=0,physical=0;
  for(const [r,row] of rows.entries()){
    if(!row||!Array.isArray(row.cells)||!Number.isInteger(row.group)||row.group<0||
       !['THEAD','TBODY','TFOOT'].includes(row.section)||
       (r&&rows[r-1].group>row.group)||
       (r&&rows[r-1].group===row.group&&row.section!==rows[r-1].section)||
       (r>=depth&&row.section==='THEAD')||(r<depth&&row.section==='TFOOT'))fail('BAD_GROUP');
    let c=0;
    for(const cell of row.cells){
      if(!cell||typeof cell.text!=='string'||cell.text.length>512||(chars+=cell.text.length)>64000||
         ++physical>4096||!['TD','TH'].includes(cell.kind)||
         ![null,'col','row','colgroup','rowgroup'].includes(cell.scope)||
         /[\x00-\x1f\u007f-\u009f\ud800-\udfff]/u.test(cell.text))fail('BAD_CELL');
      while(plane[r][c])c++;
      const h=size(cell.rs,400),w=size(cell.cs,64);
      if(c+w>64||r+h>rows.length||(r<depth&&r+h>depth)||(total+=h*w)>8192)fail('SPAN_LIMIT');
      const ref={r,c,cell};
      for(let y=r;y<r+h;y++){
        if(rows[y]?.group!==row.group)fail('GROUP_BOUNDARY');
        for(let x=c;x<c+w;x++){
          if(plane[y][x])fail('OVERLAP');
          plane[y][x]=ref;
        }
      }
      if(h>1||w>1)spans.push([r,c,h,w]);
      c+=w;
    }
    width=Math.max(width,plane[r].length);
  }
  if(!width||plane.some(z=>z.length!==width||Array.from(z).some(x=>!x)))fail('RAGGED_TABLE');
  // The same reference can span two header rows. Equal labels on distinct
  // physical cells are deliberately not collapsed.
  const columns=plane[0].map((_,c)=>Array.from(new Set(plane.slice(0,depth).map(line=>line[c])))
    .map(q=>q.cell.text));
  const data=plane.slice(depth).map((line,i)=>({
    index:i+depth,section:rows[i+depth].section,
    values:line.map(({r,c,cell},j)=>r===i+depth&&c===j?cell.text:null),
    rowHeaders:Array.from(new Set(line)).filter(q=>q.cell.kind==='TH'&&
      ['row','rowgroup'].includes(q.cell.scope)).map(q=>q.cell.text)
  }));
  return {columns,data,spans};
};

const readJarvisTable=async(tab,options,signal)=>{
  const {address,title,root='main',headers,caption='',limit=200,viewport=false}=options??{};
  const label=x=>typeof x==='string'&&x.length<=512&&!/[\x00-\x1f]/.test(x);
  if(options?.public!==true||!label(address)||!/^https:\/\/(?:[a-z0-9-]+\.)+[a-z]{2,63}\/[^\s?\\]*$/i.test(address)||
     /^https:\/\/[^/]*\.(?:internal|local|localhost)\//i.test(address)||
     !label(title)||!title.trim()||!label(caption)||!['main','article','section','body'].includes(root)||
     !Number.isInteger(limit)||limit<1||limit>400||typeof viewport!=='boolean'||
     !Array.isArray(headers)||headers.length<1||headers.length>8||
     !headers.every(r=>Array.isArray(r)&&r.length>0&&r.length<=64&&r.every(label))||
     !headers.flat().some(x=>x.trim())||typeof tab?.playwright?.evaluate!=='function'||
     Object.keys(options).some(k=>!['public','address','title','root','headers','caption','limit','viewport'].includes(k)))
    throw Error('CHECK_SCOPE');
  const key=tab.id,plan={address,title,root,headers:headers.map(r=>[...r]),caption,limit};
  const check=async()=>{
    signal?.throwIfAborted();
    const [url,heading]=await Promise.all([tab.url(),tab.title()]);
    if(key!==tab.id||url!==address||heading!==title)throw Error('PAGE_CHANGED');
    signal?.throwIfAborted();
  };
  await check();
  const raw=await tab.playwright.evaluate(collectJarvisGrid,plan);
  signal?.throwIfAborted();
  if(!raw?.rows)throw Error(raw?.error||'BAD_TABLE_RESPONSE');
  if(raw.rows.length>plan.headers.length+limit||!plan.headers.every((r,i)=>
     r.length===raw.rows[i]?.cells?.length&&r.every((v,j)=>v===raw.rows[i].cells[j]?.text)))
    throw Error('HEADER_CHANGED');
  const grid=makeJarvisGrid(raw.rows,plan.headers.length);
  let image;
  if(viewport){
    const [x,y,w,h]=raw.viewport,r=raw.clip;
    if(![x,y,w,h,r.x,r.y,r.width,r.height].every(Number.isFinite)||r.width<=0||r.height<=0||
       r.x<x||r.y<y||r.x+r.width>x+w||r.y+r.height>y+h)throw Error('TABLE_NOT_IN_VIEW');
    if(typeof tab.getScreenshot!=='function')throw Error('VIEWPORT_UNAVAILABLE');
    await check();
    image=await tab.getScreenshot({emit:false});
    signal?.throwIfAborted();
    const after=await tab.playwright.evaluate(collectJarvisGrid,plan);
    if(!image?.byteLength||JSON.stringify(raw)!==JSON.stringify(after))throw Error('TABLE_CHANGED');
  }
  await check();
  return {caption,...grid,...(viewport?{image}:{})};
};

export {collectJarvisGrid,makeJarvisGrid,readJarvisTable};
