// For an already authorized public article. No tab discovery, networking or writes.
function collectJarvisSection({address,title,root,heading,terms,part='all'}){
  if(document.URL!==address||document.title!==title)return null;
  const rs=document.querySelectorAll(root);
  if(rs.length!==1)return null;
  const clean=s=>String(s||'').normalize('NFC').replace(/\s+/g,' ').trim();
  const skip='[hidden],[aria-hidden="true"],form,input,textarea,select,[contenteditable]:not([contenteditable="false"]),[inert],dialog';
  const show=e=>{
    if(!e||e.closest(skip))return false;
    const r=e.getBoundingClientRect();
    if(r.width<=0||r.height<=0)return false;
    for(let n=e;n;n=n.parentElement){
      const s=getComputedStyle(n);
      if(s.display==='none'||s.visibility!=='visible'||s.opacity==='0'||s.contentVisibility==='hidden')return false;
    }
    return true;
  };
  const text=e=>show(e)&&!e.querySelector(skip)?clean(e.innerText):'';
  const more={all:'figure,table,p',paragraphs:'p',figures:'figure',tables:'table'}[part];
  if(!more||!show(rs[0]))return null;
  const items=Array.from(rs[0].querySelectorAll('h1,h2,h3,h4,h5,h6,'+more));
  if(items.length>3000)return null;
  const depth=e=>/^H[1-6]$/.test(e.tagName)?Number(e.tagName[1]):0;
  const ids=items.map((e,i)=>depth(e)&&text(e)===heading?i:-1).filter(i=>i>=0);
  if(ids.length!==1)return null;
  const start=ids[0],level=depth(items[start]);
  const screen=[window.scrollX,window.scrollY,window.innerWidth,window.innerHeight];
  if(!screen.every(Number.isFinite)||screen[2]<=0||screen[3]<=0)return null;
  const bounds=e=>{
    const r=e.getBoundingClientRect(),right=r.left+r.width,bottom=r.top+r.height;
    return {
      box:[r.left+screen[0],r.top+screen[1],r.width,r.height],
      view:right<=0||bottom<=0||r.left>=screen[2]||r.top>=screen[3]?'outside':
           r.left>=0&&r.top>=0&&right<=screen[2]&&bottom<=screen[3]?'inside':'partial'
    };
  };
  let current=heading,paragraphs=0,total=0;
  const figures=[],tables=[],matches=terms.map(()=>[]);
  for(let i=start+1;i<items.length;i++){
    const e=items[i],d=depth(e);
    // A hidden sibling heading must not accidentally enlarge a section.
    if(d&&d<=level)break;
    if(!show(e)||e.parentElement?.closest('figure,table'))continue;
    if(d){current=text(e).slice(0,120);continue}
    if(e.tagName==='P'){
      const line=text(e);
      if(!line)continue;
      paragraphs++;
      total+=line.length;
      if(total>500000)return null;
      for(let n=0;n<terms.length;n++){
        const at=line.indexOf(terms[n]);
        if(at<0||matches[n].length>1)continue;
        matches[n].push({paragraph:paragraphs,section:current,repeated:line.indexOf(terms[n],at+1)>=0,
                         excerpt:line.slice(Math.max(0,at-30),at+terms[n].length+40)});
      }
      continue;
    }
    if(e.querySelector(skip))continue;
    if(e.tagName==='FIGURE'){
      const pictures=Array.from(e.querySelectorAll('img,svg,video,canvas')).filter(show);
      const labels=Array.from(e.children).filter(v=>text(v)&&(v.tagName==='FIGCAPTION'||
        (['DIV','P'].includes(v.tagName)&&/^(?:Figure|Fig\.?|그림|도표)\s*\d+/i.test(text(v)))));
      if(pictures.length===1){
        const pic=pictures[0];
        figures.push({section:current,caption:labels.length===1?text(labels[0]).slice(0,140):'',
          association:labels.length!==1?'unknown':labels[0].tagName==='FIGCAPTION'?'caption':'figure-text',
          tag:pic.tagName.toLowerCase(),ready:pic.tagName.toLowerCase()!=='img'||Boolean(pic.complete&&pic.naturalWidth),
          ...bounds(pic)});
      }else figures.push({section:current,ambiguous:true});
    }else if(e.tagName==='TABLE'){
      const nested=Boolean(e.querySelector('table'));
      const rows=nested?[]:Array.from(e.querySelectorAll('tr'));
      tables.push({section:current,caption:nested?'':text(e.querySelector('caption')).slice(0,140),
        nested,rows:!rows.length||rows.length>4096||!rows.every(show)?null:rows.length,...bounds(e)});
    }
    if(figures.length+tables.length>36)return null;
  }
  return {heading,screen,paragraphs,figures,tables,matches:matches.map(m=>
    m.length===1&&!m[0].repeated?{status:'unique',...m[0]}:{status:m.length?'multiple':'missing'})};
}

async function readJarvisSection(tab,request,signal){
  const fields=['public','address','title','root','heading','terms','wholeViewport','figure'];
  if(!request||request.public!==true||Object.keys(request).some(key=>!fields.includes(key)))
    throw Error('PUBLIC_SECTION_REQUIRED');
  const {address,title,root,heading,terms=[],wholeViewport=false,figure}=request;
  const plain=(v,n)=>typeof v==='string'&&v.trim()&&v.length<=n&&!/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/.test(v);
  if(!plain(address,1024)||!/^https:\/\/[A-Za-z0-9.-]+\.[a-zA-Z]{2,63}(?:\/[^\s?#@\\]*)?$/.test(address)
     ||!['main','article','section','body'].includes(root)||!plain(title,400)||!plain(heading,180)
     ||!Array.isArray(terms)||terms.length>12||!terms.every(t=>plain(t,90)))
    throw Error('CHECK_ARTICLE_SCOPE');
  if(typeof wholeViewport!=='boolean'||(wholeViewport?(!Number.isInteger(figure)||figure<1||figure>36):
    figure!==undefined))throw Error('CHECK_VIEWPORT_PERMISSION');
  const normalize=t=>t.normalize('NFC').replace(/\s+/g,' ').trim();
  const plan={address,title,root,heading:normalize(heading),terms:terms.map(normalize)};
  if(new Set(plan.terms).size!==plan.terms.length)throw Error('DUPLICATE_TERM');
  const id=tab.id;
  const check=async()=>{
    signal?.throwIfAborted();
    const [page,name]=await Promise.all([tab.url(),tab.title()]);
    signal?.throwIfAborted();
    if(page!==address||name!==title||tab.id!==id)throw Error('PAGE_CHANGED');
  };
  await check();
  const read=async()=>{
    signal?.throwIfAborted();
    const result=await tab.playwright.evaluate(collectJarvisSection,plan);
    signal?.throwIfAborted();
    if(!result||result.heading!==plan.heading||result.matches.length!==plan.terms.length)
      throw Error('CHECK_SECTION');
    return result;
  };
  const before=await read();
  let image;
  if(wholeViewport){
    const item=before.figures[figure-1];
    if(!item||item.ambiguous||item.view!=='inside'||!item.ready||!item.box.every(Number.isFinite))
      throw Error('FIGURE_NOT_READY_IN_VIEW');
    if(typeof tab.getScreenshot!=='function')throw Error('VIEWPORT_UNAVAILABLE');
    await check();
    image=await tab.getScreenshot({emit:false});
    signal?.throwIfAborted();
    if(!image?.byteLength||JSON.stringify(await read())!==JSON.stringify(before))throw Error('VIEW_CHANGED');
  }
  await check();
  return image?{...before,image}:before;
}

export {collectJarvisSection,readJarvisSection};
