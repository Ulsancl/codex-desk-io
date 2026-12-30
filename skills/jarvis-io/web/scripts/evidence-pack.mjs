// Copy these functions into the authorized Chrome JS session without the export line.
// One fresh, visible DOM read per source. Does not navigate, upload or activate a tab.
function collectEvidence(plan){
  const norm=s=>String(s??'').normalize('NFC').replace(/\s+/gu,' ').trim();
  const guard=document.title.trim();
  if(location.href!==plan.url||!guard||(plan.title&&!guard.includes(plan.title)))throw Error('SOURCE_CHANGED');
  const visible=el=>{
    if(!el||el.closest('[hidden],[aria-hidden="true"],template,dialog,[inert]'))return false;
    for(let node=el;node;node=node.parentElement){
      const css=getComputedStyle(node);
      if(css.display==='none'||css.visibility!=='visible'||css.opacity==='0'||css.contentVisibility==='hidden')return false;
    }
    const box=el.getBoundingClientRect();
    return box.width>0&&box.height>0;
  };
  const rows=plan.rows??[],phrases=plan.phrases??[];
  const pool=rows.length?[...document.querySelectorAll('table tr')]:[];
  if(pool.length>5000)throw Error('LIMIT_ROWS');
  const wanted=new Set(rows.map(norm)),found=new Map();
  for(const row of pool){
    const line=norm(row.innerText);
    if(!line||![...wanted].some(k=>line.includes(k))||!visible(row))continue;
    const cells=[...row.children].filter(c=>['TD','TH'].includes(c.tagName));
    if(cells.some(c=>c.querySelector('table')))continue;
    const key=norm(cells[0]?.innerText);
    if(!wanted.has(key))continue;
    if(found.has(key))throw Error('AMBIGUOUS_ROW');
    if(!cells.length||cells.length>40||cells.some(c=>!visible(c)||c.colSpan!==1||c.rowSpan!==1))
      throw Error('CHECK_MERGED_OR_HIDDEN');
    const fields=cells.map(c=>norm(c.innerText));
    if(fields.some(x=>x.length>320))throw Error('NARROW_CELLS');
    found.set(key,fields);
  }
  const parts=phrases.length?[...document.querySelectorAll('p,figcaption,pre,article li')]:[];
  if(parts.length>5000)throw Error('LIMIT_PASSAGES');
  const boundaries=[];
  const excerpts=phrases.map(s=>{
    const q=norm(s);
    const lines=parts.filter(n=>visible(n)&&norm(n.innerText).includes(q));
    if(lines.length!==1)throw Error('CHECK_PASSAGE');
    const t=norm(lines[0].innerText),i=t.indexOf(q);
    if(t.indexOf(q,i+1)>=0)throw Error('AMBIGUOUS_PASSAGE');
    let a=Math.max(0,i-50),b=Math.min(t.length,i+q.length+160);
    if(a&&/[\udc00-\udfff]/.test(t[a]))a--;
    if(b<t.length&&/[\udc00-\udfff]/.test(t[b]))b++;
    boundaries.push({leadingCut:a>0,trailingCut:b<t.length});
    return t.slice(a,b);
  });
  const figures=plan.images?[...document.querySelectorAll('img,canvas')].filter(el=>visible(el)&&el.getBoundingClientRect().width>=300)
    .slice(0,12).map(el=>{
      const r=el.getBoundingClientRect();
      return {kind:el.tagName,label:norm(el.alt).slice(0,160),clip:{x:Math.round(r.x+scrollX),y:Math.round(r.y+scrollY),
        width:Math.floor(r.width),height:Math.floor(r.height)}};
    }):[];
  if(location.href!==plan.url||document.title.trim()!==guard)throw Error('SOURCE_CHANGED');
  return {title:guard.slice(0,180),rows:rows.map(k=>{if(!found.has(norm(k)))throw Error('MISSING_ROW');
    return found.get(norm(k))}),excerpts,boundaries,figures};
}

async function readPublicEvidence(jobs){
  if(!Array.isArray(jobs)||!jobs.length||jobs.length>8)throw Error('LIMIT_SOURCES');
  const seen=new Set();
  const plans=jobs.map(({tab,url,title,rows=[],phrases=[],images=false,public:allowed}={})=>{
    if(allowed!==true||!tab?.playwright?.evaluate||typeof tab.url!=='function'||!tab.id||seen.has(tab.id)||
       typeof url!=='string'||!/^https:\/\/[a-z0-9.-]+(?:\/[^?#\s\\]*)?$/i.test(url)||
       typeof title!=='string'||!title.trim()||title.length>160||typeof images!=='boolean'||
       !Array.isArray(rows)||!Array.isArray(phrases)||rows.length>32||phrases.length>8||
       (!rows.length&&!phrases.length&&!images))throw Error('CHECK_SOURCE_PLAN');
    seen.add(tab.id);
    for(const list of [rows,phrases]){
      const keys=list.map(t=>{
        if(typeof t!=='string'||!t.trim()||t.length>128)throw Error('BAD_EVIDENCE_KEY');
        return t.normalize('NFC').replace(/\s+/gu,' ').trim();
      });
      if(new Set(keys).size!==keys.length)throw Error('DUPLICATE_KEY');
    }
    return {tab,input:{url,title,rows:[...rows],phrases:[...phrases],images}};
  });
  let cursor=0,stopped=false;
  const results=[];
  async function worker(){
    while(!stopped&&cursor<plans.length){
      const i=cursor++,{tab,input}=plans[i];
      try{
        if(await tab.url()!==input.url)throw Error('SOURCE_CHANGED');
        if(stopped)return;
        const batch=await tab.playwright.evaluate(collectEvidence,input);
        if(await tab.url()!==input.url||!batch?.title?.includes(input.title)||
           batch.rows.length!==input.rows.length||batch.excerpts.length!==input.phrases.length)
          throw Error('CHECK_RESPONSE');
        results[i]={url:input.url,...batch};
      }catch(e){stopped=true;throw e}
    }
  }
  const workers=await Promise.allSettled(Array.from({length:Math.min(3,plans.length)},worker));
  const error=workers.find(w=>w.status==='rejected');
  if(error)throw error.reason;
  if(JSON.stringify(results).length>160000)throw Error('REDUCE_EVIDENCE');
  return results;
}

export {collectEvidence,readPublicEvidence};
