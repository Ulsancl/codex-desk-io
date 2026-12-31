// All work is scoped to one disposable top-level document. No external
// scripts, selectors, tab identifiers, field values or key sequences from callers.
export function taskSpec(item){
  const bad=()=>{throw Error('CHECK_WEB_TASK')};
  if(!item||Object.getPrototypeOf(item)!==Object.prototype||
      !Object.keys(item).every(k=>['url','action','images','tables'].includes(k)))bad();
  siteOf(item.url);
  for(const name of ['images','tables']){
    const list=item[name]??[];
    if((name in item&&!Array.isArray(item[name]))||list.length>3||
       !list.every(n=>Number.isInteger(n)&&n>=1&&n<=32)||new Set(list).size!==list.length)bad();
  }
  if('action' in item){
    const act=item.action;
    if(!act||typeof act!=='object'||!['expand','select','filter','search'].includes(act.kind)||
       Object.keys(act).length!==2)bad();
    const isText=['filter','search'].includes(act.kind);
    const value=act[isText?'query':'label'];
    if(typeof value!=='string'||!value||value.length>100||value!==value.trim()||
       /[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/.test(value))bad();
    if(isText&&!/^[\p{L}\p{M}\p{N}][\p{L}\p{M}\p{N} .,'()_-]{0,99}$/u.test(value))bad();
  }
}

// Serialized into the isolated world. Never use a field on an authentication page.
export async function webDocument(expected,phase,spec){
  const fail=problem=>({problem});
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  const clean=(s,n=130)=>String(s||'').replace(/[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/gu,' ')
    .replace(/\s+/gu,' ').trim().slice(0,n).replace(/[\ud800-\udbff]$/,'').trim();
  const visible=e=>{
    if(!e||e.closest('[hidden],[inert],[aria-hidden=true],[contenteditable],dialog,[aria-modal=true]'))return false;
    const b=e.getBoundingClientRect();
    return b.width>0&&b.height>0&&e.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true});
  };
  const list=(node,selector,cap=180)=>Array.from(node.querySelectorAll(selector)).slice(0,cap).filter(visible);
  const locked=()=>!!document.querySelector('input[type=password],input[autocomplete="one-time-code"],input[autocomplete="username"],input[autocomplete="current-password"]');
  const current=()=>location.href===expected&&window.top===window&&!locked();
  if(!current())return fail(locked()?'LOGIN_REQUIRED':'TARGET_CHANGED');
  if(phase==='pin')return {pinned:true};
  const action=spec.action;
  const root=document.querySelector('main,[role=main],article')||document.body;
  if(!root)return fail('DOCUMENT_NOT_READY');
  const label=e=>clean(e.getAttribute('aria-label')||e.innerText||e.getAttribute('title'),100);
  const excluded=e=>e.closest('a[href],[contenteditable],form,dialog,[aria-modal=true]')||e.disabled||
    e.getAttribute('aria-disabled')==='true'||e.hasAttribute('form')||e.form;
  const options=()=>{
    const controls=[];
    for(const e of list(document,'summary,button[aria-expanded],button[role=tab],[role=button][aria-expanded],[role=tab][aria-selected]')){
      const name=label(e);
      if(!name||excluded(e)||e.hasAttribute('formaction')||e.querySelector('input,select,textarea,a[href]'))continue;
      const details=e.tagName==='SUMMARY'&&e.parentElement?.tagName==='DETAILS';
      const tab=e.getAttribute('role')==='tab';
      const attr=tab?'aria-selected':'aria-expanded';
      if(!details&&!['true','false'].includes(e.getAttribute(attr)))continue;
      const state=()=>details?e.parentElement?.open===true:e.getAttribute(attr)==='true';
      controls.push({node:e,kind:tab?'select':'expand',label:name,state});
    }
    return controls;
  };
  const searches=()=>list(document,'input[type=search],input[type=text],input:not([type]),input[role=searchbox]').filter(e=>{
    if(e.disabled||e.readOnly||e.autocomplete==='one-time-code'||!['search','text'].includes(e.type))return false;
    const hint=[e.name,e.placeholder,e.getAttribute('aria-label')].join(' ');
    return e.type==='search'||e.getAttribute('role')==='searchbox'||
           /(?:^|\s)(q|query|keywords?|s|search|filter|검색)(?:\s|$|[.])/i.test(hint);
  });
  const safeForm=e=>{
    const f=e.form;
    if(!f||f.method.toLowerCase()!=='get'||!/^(_self)?$/i.test(f.target)||document.querySelector('base[target]')||
       !/^(q|s|search|query|keywords?|searchterm)$/i.test(e.name))return null;
    const dest=new URL(f.action);
    if(dest.origin!==location.origin||dest.search||dest.hash||dest.username||dest.password||
       !/(?:^|\/)(?:search|find|results?)(?:[./_-]|$)/i.test(dest.pathname))return null;
    if([...f.elements].some(el=>el!==e&&el.name&&!el.disabled))return null;
    const submitters=list(f,'button[type=submit],input[type=submit],button:not([type])')
      .filter(el=>el.form===f&&!el.disabled&&!el.name&&
        !['formaction','formmethod','formtarget'].some(a=>el.hasAttribute(a)));
    if(submitters.length!==1)return null;
    const url=new URL(dest);
    url.searchParams.set(e.name,action?.query||'');
    return {url:url.href,submit:submitters[0]};
  };
  const tableRows=()=>list(root,'table tr',350).filter(r=>r.querySelector('td')).length;
  const focusable=e=>{
    e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
    const r=e.getBoundingClientRect();
    const a=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
    return a&&(e===a||e.contains(a))&&visible(e);
  };
  if(phase==='act'&&action){
    if(['expand','select'].includes(action.kind)){
      const matches=options().filter(e=>e.kind===action.kind&&e.label===action.label);
      if(matches.length!==1)return fail('AMBIGUOUS_CONTROL');
      const item=matches[0],node=item.node;
      if(item.state())return {effect:'already_met',sent:false};
      if(!focusable(node)||!current()||label(node)!==action.label||excluded(node))return fail('CONTROL_OBSCURED');
      if(item.state())return fail('CONTROL_CHANGED');
      node.click();
      for(let i=0;i<18;i++){
        await wait(80);
        if(!current())return fail('REVIEW_AFTER_CLICK');
        if(item.state()&&visible(node)){
          await wait(55);
          if(current()&&item.state()&&visible(node))return {effect:'state_changed',sent:true};
        }
      }
      return fail('EFFECT_UNCONFIRMED');
    }
    const inputs=searches().filter(e=>action.kind==='search'?safeForm(e):!e.form);
    if(inputs.length!==1)return fail('AMBIGUOUS_SEARCH');
    const e=inputs[0];
    if(e.value!==''||!focusable(e)||!current())return fail('EMPTY_SEARCH_REQUIRED');
    const oldCount=tableRows();
    const planned=action.kind==='search'?safeForm(e):null;
    if(planned?.url&&planned.url.length>680)return fail('CHECK_SEARCH');
    e.focus({preventScroll:true});
    if(!current()||e!==document.activeElement||e.value!==''||!visible(e)||!searches().includes(e))return fail('SEARCH_CHANGED');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,action.query);
    e.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:action.query}));
    e.dispatchEvent(new KeyboardEvent('keyup',{bubbles:true,key:action.query.at(-1)}));
    await wait(140);
    if(!current()||e.value!==action.query||!visible(e)||!e.isConnected)return fail('REVIEW_AFTER_INPUT');
    if(planned){
      const live=safeForm(e);
      if(live?.submit!==planned.submit||live.url!==planned.url||!focusable(live.submit)||!current())return fail('REVIEW_AFTER_INPUT');
      // The worker pins the exact destination in a separate preflight.
      if(planned.url!==spec.destination)return fail('REVIEW_AFTER_INPUT');
      live.submit.click();
      return {sent:true,effect:'search_submitted'};
    }
    if(e.form)return fail('REVIEW_AFTER_INPUT');
    return {sent:true,effect:'input_matched',beforeRows:oldCount,afterRows:tableRows()};
  }
  if(phase==='search'){
    const inputs=searches().filter(e=>safeForm(e));
    if(inputs.length!==1||inputs[0].value!=='')return fail('AMBIGUOUS_SEARCH');
    const v=safeForm(inputs[0]);
    return {destination:v.url};
  }
  const textBlocks=[];
  for(const e of list(root,'h1,h2,h3,p,figcaption',480)){
    if(e.closest('nav,footer,aside,form')||e.querySelector('input,textarea,select,[contenteditable],[hidden],[aria-hidden=true]'))continue;
    const text=clean(e.innerText,500);
    if(text)textBlocks.push({kind:e.localName,text});
    if(textBlocks.length>=26)break;
  }
  const images=list(root,'img,canvas',140).filter(e=>!e.closest('form,nav,aside,footer')&&
    e.getBoundingClientRect().width>=60&&e.getBoundingClientRect().height>=36).slice(0,32);
  const pictures=images.map((e,i)=>({index:i+1,kind:e.localName,
    label:clean(e.alt||e.getAttribute('aria-label')),width:e.naturalWidth||e.width,height:e.naturalHeight||e.height}));
  const pixels=[];
  for(const index of spec.images||[]){
    const e=images[index-1];
    if(!e){pixels.push({index,problem:'IMAGE_NOT_FOUND'});continue}
    try{
      e.scrollIntoView({block:'center',behavior:'instant'});
      if(e.localName==='img')await Promise.race([e.decode(),wait(1700)]);
      if(!current()||!visible(e)||!e.isConnected)throw Error();
      const w=e.naturalWidth||e.width,h=e.naturalHeight||e.height;
      if(!w||!h||w*h>32000000)throw Error();
      const ratio=Math.min(1,880/w,700/h);
      const copy=document.createElement('canvas');
      copy.width=Math.max(1,Math.round(w*ratio));copy.height=Math.max(1,Math.round(h*ratio));
      copy.getContext('2d').drawImage(e,0,0,copy.width,copy.height);
      const png=copy.toDataURL('image/png').split(',')[1];
      if(!png||png.length>950000){pixels.push({index,problem:'IMAGE_LIMIT'});continue}
      pixels.push({index,width:copy.width,height:copy.height,png});
    }catch(error){pixels.push({index,problem:error.name==='SecurityError'?'CROSS_ORIGIN_IMAGE':'IMAGE_UNAVAILABLE'})}
  }
  const tables=list(root,'table',120).filter(e=>!e.closest('nav,aside,form,footer')&&!e.querySelector('table')).slice(0,32);
  const grids=tables.map((e,i)=>({index:i+1,caption:clean(e.caption?.innerText),rows:[...e.rows].filter(visible).length}));
  const data=[];
  for(const index of spec.tables||[]){
    const table=tables[index-1];
    if(!table){data.push({index,problem:'TABLE_NOT_FOUND'});continue}
    const records=[...table.rows].filter(visible);
    const rows=[];
    let problem;
    for(const r of records.slice(0,80)){
      const cells=[...r.cells].filter(visible);
      if(!cells.length)continue;
      if(cells.length>16||cells.some(c=>c.querySelector('input,select,textarea,button,[contenteditable],[hidden],[aria-hidden=true]'))){problem='UNSAFE_TABLE';break}
      const strings=cells.map(c=>clean(c.innerText,180));
      if(cells.some(c=>c.rowSpan!==1||c.colSpan!==1))problem='MERGED_CELLS';
      if(problem)break;
      rows.push(strings);
    }
    data.push(problem?{index,problem}:{index,rows,truncated:records.length>80});
  }
  if(!current())return fail('TARGET_CHANGED');
  return {title:clean(document.title,200),heading:clean(list(document,'h1')[0]?.innerText,200),
    controls:options().slice(0,30).map(e=>({label:e.label,kind:e.kind,active:e.state()})),
    searches:searches().slice(0,8).map(e=>({kind:safeForm(e)?'search':e.form?'unavailable':'filter',
      label:clean(e.getAttribute('aria-label')||e.placeholder||e.name)})),
    blocks:textBlocks,images:pictures,pixels,tables:grids,data};
}

function safeDestination(source,query,destination){
  const a=new URL(source),b=new URL(destination);
  const entries=[...b.searchParams];
  assert(a.origin===b.origin&&b.href===destination&&!b.username&&!b.password&&!b.hash&&
    /(?:^|\/)(?:search|find|results?)(?:[./_-]|$)/i.test(b.pathname)&&
    entries.length===1&&/^(q|s|search|query|keywords?|searchterm)$/i.test(entries[0][0])&&
    entries[0][1]===query&&destination.length<=680,'UNSAFE_SEARCH');
  siteOf(b.origin+b.pathname);
  return destination;
}

async function browseOne(task,api,paired,live,windowId,clock){
  const {url,action}=task;
  const origin=siteOf(url);
  const check=()=>assert(live(),'DISCONNECTED');
  let expected=url,accepted=new Set([url]),changed=false,sent=false,completed=false,docId;
  const deadline=clock.now()+23500;
  const tab=await api.tabs.create({url,active:false,windowId});
  assert(Number.isInteger(tab?.id)&&tab.id>=0&&tab.windowId===windowId,'CHECK_TAB');
  const flag=id=>{if(id===tab.id)changed=true};
  const onActivate=e=>flag(e.tabId);
  const onUpdate=(id,info)=>{
    if(id===tab.id&&info.url&&!accepted.has(info.url)&&(docId||info.url!=='about:blank'))changed=true;
  };
  const listeners=[[api.tabs.onActivated,onActivate],[api.tabs.onDetached,flag],[api.tabs.onUpdated,onUpdate]];
  const valid=t=>!changed&&t?.id===tab.id&&t.windowId===windowId&&t.active===false&&t.incognito===false&&
    (!t.pendingUrl||accepted.has(t.pendingUrl))&&(!t.url||accepted.has(t.url)||(!docId&&t.url==='about:blank'));
  const guard=async()=>{
    check();
    await permit([origin],paired,api);
    check();
    const t=await api.tabs.get(tab.id);
    assert(valid(t),'TAB_CHANGED');
    return t;
  };
  const ready=async()=>{
    while(clock.now()<deadline){
      const t=await guard();
      if(t.url===expected&&!t.pendingUrl&&t.status==='complete')return;
      await clock.pause(100);
    }
    throw Error('PAGE_TIMEOUT');
  };
  const inject=async(phase,extra={})=>{
    const t=await guard();
    assert(!t.pendingUrl&&t.status==='complete'&&t.url===expected,'TAB_CHANGED');
    const target=docId?{tabId:tab.id,documentIds:[docId]}:{tabId:tab.id};
    check();
    if(phase==='act')sent=true;
    const frames=await api.scripting.executeScript({target,func:webDocument,args:[expected,phase,{...task,...extra}]});
    const f=frames?.[0];
    assert(!changed&&frames?.length===1&&f.frameId===0&&typeof f.documentId==='string'&&f.documentId.length&&
      (!docId||docId===f.documentId)&&f.result,'DOCUMENT_CHANGED');
    docId=f.documentId;
    if(f.result.problem){
      const reason=f.result.problem;
      const blocked=['AMBIGUOUS_SEARCH','AMBIGUOUS_CONTROL','LOGIN_REQUIRED','CONTROL_OBSCURED','EMPTY_SEARCH_REQUIRED','SEARCH_CHANGED','CONTROL_CHANGED','TARGET_CHANGED'];
      if(blocked.includes(reason))sent=false;
      throw Error(/^[A-Z_]{2,50}$/.test(reason)?reason:'WEB_UNAVAILABLE');
    }
    return f.result;
  };
  try{
    for(const [event,fn] of listeners)event.addListener(fn);
    assert(valid(tab),'TAB_CHANGED');
    await ready();
    let effect={effect:'observed',sent:false};
    if(action){
      const search=action.kind==='search';
      let destination;
      if(search){
        const review=await inject('search');
        destination=safeDestination(url,action.query,review.destination);
        accepted.add(destination);
      }else await inject('pin');
      const original=docId;
      try{effect=await inject('act',search?{destination}:{})}
      catch(e){
        // A browser navigation can end the old isolated world during a GET
        // submit. Only accept the independently verified, exact destination.
        if(!search||!sent||changed||e?.message!=='DOCUMENT_CHANGED')throw e;
        effect={effect:'search_submitted',sent:true};
      }
      if(search){
        expected=destination;
        await ready();
        accepted=new Set([expected]);
        docId=undefined;
        await inject('pin');
        assert(docId!==original,'SEARCH_UNCONFIRMED');
        effect.effect='search_result';
      }
    }
    const report=await inject('inspect');
    const end=await guard();
    assert(!end.pendingUrl&&end.status==='complete'&&end.url===expected,'TAB_CHANGED');
    assert(clock.now()<deadline,'PAGE_TIMEOUT');
    const result={url,...effect,...report};
    assert(utf8.encode(JSON.stringify(result)).length<3700000,'RESPONSE_TOO_LARGE');
    completed=true;
    return result;
  }catch(error){
    if(sent)throw Error('WEB_ACTION_REVIEW_REQUIRED');
    throw error;
  }finally{
    try{
      const t=changed?null:await api.tabs.get(tab.id).catch(()=>null);
      if(t&&valid(t)&&!t.pendingUrl&&t.url===expected){
        try{await api.tabs.remove(tab.id)}catch{if(completed)throw Error('TAB_CLEANUP_UNCONFIRMED')}
      }else if(completed)throw Error('TAB_CLEANUP_UNCONFIRMED');
    }finally{for(const [event,fn] of listeners)event.removeListener(fn)}
  }
}

export async function explore(tasks,api,paired,live,windowId,clock=timer){
  assert(Array.isArray(tasks)&&tasks.length>=1&&tasks.length<=3&&Number.isInteger(windowId)&&windowId>=0,
    'CHECK_WEB_TASK');
  tasks.forEach(taskSpec);
  const sites=[...new Set(tasks.map(t=>siteOf(t.url)))];
  assert(new Set(tasks.map(t=>t.url)).size===tasks.length&&
    tasks.filter(t=>t.action).length<=1&&tasks.reduce((n,t)=>n+(t.images?.length||0),0)<=3,
    'CHECK_WEB_TASK');
  await permit(sites,paired,api);
  assert(live(),'DISCONNECTED');
  const results=await Promise.allSettled(tasks.map(t=>browseOne(t,api,paired,live,windowId,clock)));
  assert(live(),'DISCONNECTED');
  await permit(sites,paired,api);
  const scenes=results.map((r,i)=>{
    if(r.status==='fulfilled')return r.value;
    const problem=r.reason?.message;
    return {url:tasks[i].url,problem:/^[A-Z_]{2,50}$/.test(problem)?problem:'WEB_UNAVAILABLE'};
  });
  const response={scenes};
  assert(utf8.encode(JSON.stringify(response)).length<=3950000,'RESPONSE_TOO_LARGE');
  return response;
}

// The user handles every credential, consent and verification challenge. The
// observer only checks for absence/presence. Never inspect form values or cookies.
export function authMarker(url,stage,marker){
  if(location.href!==url||window.top!==window)return false;
  const visible=e=>e.getBoundingClientRect().width>0&&e.getBoundingClientRect().height>0&&
    e.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true});
  const inputs=[...document.querySelectorAll('input[type=password],input[autocomplete=username],input[autocomplete="one-time-code"]')];
  if(stage==='start')return inputs.some(visible);
  if(inputs.some(visible))return false;
  const matches=[...document.querySelectorAll('a,button,h1,h2,[role=button]')].filter(e=>visible(e)&&
    !e.closest('form,[hidden],[contenteditable],[aria-hidden=true]')&&e.innerText.trim().replace(/\s+/g,' ')===marker);
  return matches.length===1;
}

export async function signIn(spec,api,paired,live,windowId,clock=timer){
  const {url,return_url,marker}=spec;
  const origin=siteOf(url);
  assert(Object.keys(spec).length===4&&origin===siteOf(return_url)&&url!==return_url&&
    typeof marker==='string'&&/^[\p{L}\p{M}\p{N} _!.-]{2,72}$/u.test(marker)&&
    Number.isInteger(windowId)&&windowId>=0,'CHECK_AUTH_SCOPE');
  await permit([origin],paired,api);
  assert(live(),'DISCONNECTED');
  const tab=await api.tabs.create({url,windowId,active:true});
  assert(Number.isInteger(tab?.id)&&tab.id>=0&&tab.windowId===windowId,'CHECK_TAB');
  const until=clock.now()+135000;
  let began=false,previous=null,firstDoc;
  while(clock.now()<until){
    assert(live(),'DISCONNECTED');
    const t=await api.tabs.get(tab.id);
    assert(t.id===tab.id&&t.incognito===false&&t.windowId===windowId,'TAB_CHANGED');
    if(t.url&&t.url!=='about:blank')assert(new URL(t.url).origin===origin,'AUTH_ORIGIN_CHANGED');
    const requested=began?return_url:url;
    if(!t.pendingUrl&&t.status==='complete'&&t.url===requested){
      await permit([origin],paired,api);
      assert(live(),'DISCONNECTED');
      const hits=await api.scripting.executeScript({target:{tabId:tab.id},func:authMarker,
          args:[requested,began?'end':'start',marker]});
      const frame=hits?.[0];
      assert(hits?.length===1&&frame.frameId===0&&typeof frame.documentId==='string'&&
             frame.documentId.length>0,'DOCUMENT_CHANGED');
      if(frame.result===true){
        if(!began){began=true;firstDoc=frame.documentId}
        else if(previous===frame.documentId&&previous!==firstDoc){
          await permit([origin],paired,api);
          const verified=await api.tabs.get(tab.id);
          assert(live()&&verified.url===return_url&&!verified.pendingUrl&&verified.status==='complete'&&
                 verified.windowId===windowId&&verified.incognito===false,'TAB_CHANGED');
          return {login_seen:true,return_confirmed:true,credential_input:false,user_tab_open:true};
        }else previous=frame.documentId;
      }else previous=null;
    }else previous=null;
    await clock.pause(450);
  }
  throw Error('AUTH_HANDOFF_TIMEOUT');
}
