// This module is installed beside the existing table reader in the opt-in profile.
// Neither the caller nor the website supplies executable code or a tab id.
const broad='https://*/*';
const assert=(ok,reason)=>{if(!ok)throw Error(reason)};
const utf8=new TextEncoder();
const bytes=s=>Uint8Array.from(s.match(/../g),p=>parseInt(p,16));
const hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
const stamp=(kind,endpoint,challenge,body)=>utf8.encode([kind,endpoint,challenge,body].join('\n'));
const local=/^http:\/\/127\.0\.0\.1:[1-9][0-9]{3,4}\/jarvis-io\/[0-9a-f]{48}$/;

export function siteOf(text){
  assert(typeof text==='string'&&text.length<=512&&
    /^https:\/\/(?:(?!-)[a-z0-9-]{1,63}(?<!-)\.)+[a-z]{2,63}\/[!-~]*$/.test(text)&&
    !/[?#\\@"'<>]|%(00|0a|0d|2f|5c|3f|40)/i.test(text),'BAD_URL');
  const u=new URL(text);
  assert(u.href===text&&u.hostname.length<=253&&!u.username&&!u.password&&!u.port&&
    !/\.(localhost|local|internal|invalid|test|lan|home|corp|localdomain|arpa|onion)$/.test(u.hostname),'BAD_URL');
  return u.origin;
}

function exactSite(site){
  assert(typeof site==='string'&&siteOf(site+'/')===site,'BAD_ORIGIN');
  return site;
}

export async function grants(sites,paired,api){
  // A temporary click on the extension icon is never a grant for an unlisted
  // site. Require a persistent permission and the exact host check as well.
  assert(Array.isArray(sites)&&sites.length>0&&sites.length<=8&&
    new Set(sites.map(exactSite)).size===sites.length,'BAD_STATUS_REQUEST');
  const approved=sites.every(s=>paired.includes(s))||
    (await api.permissions.contains({origins:[broad]}))===true;
  return Promise.all(sites.map(async site=>{
    if(!approved&&!paired.includes(site))return false;
    return await api.permissions.contains({origins:[site+'/*']})===true;
  }));
}

async function permit(sites,paired,api){
  const allowed=await grants(sites,paired,api);
  assert(allowed.every(Boolean),sites.some((s,i)=>!paired.includes(s)&&!allowed[i])?
    'HTTPS_ACCESS_REQUIRED':'SITE_PERMISSION_REQUIRED');
}

// Chrome serializes this function into the isolated world. Never read inputs,
// attributes containing credentials, page HTML, hidden rows, cookies or frames.
export function readPage(address){
  if(location.href!==address||document.location.href!==address)return {problem:'address'};
  if(document.querySelector('input[type=password],form[autocomplete="on"] input[autocomplete="username"]'))
    return {problem:'private'};
  const root=document.querySelector('main,[role="main"],article')||document.body;
  if(!root)return {problem:'missing'};
  const visible=el=>{
    const rect=el.getBoundingClientRect();
    return rect.width>0&&rect.height>0&&
      !el.closest('form,nav,aside,footer,dialog,[hidden],[inert],[aria-hidden=true],[contenteditable]')&&
      el.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true});
  };
  const clean=(s,n)=>String(s||'').replace(/[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/g,' ')
    .replace(/\s+/g,' ').trim().slice(0,n).replace(/[\ud800-\udbff]$/,'').trim();
  const blocks=[],links=[],seen=new Set();
  let truncated=false,total=0,visited=0;
  for(const el of root.querySelectorAll('h1,h2,h3,h4,p,li,figcaption,a[href]')){
    if(++visited>2000){truncated=true;break}
    if(!visible(el)||el.querySelector('input,textarea,select,[contenteditable],[hidden],[inert],[aria-hidden=true]'))continue;
    if(el.childElementCount){
      const children=el.querySelectorAll('*');
      if(children.length>256){truncated=true;continue}
      let hidden=false;
      for(const child of children){
        if(!child.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true})){
          hidden=true;break;
        }
      }
      if(hidden)continue;
    }
    const tag=el.tagName.toLowerCase();
    if(tag==='a'){
      if(links.length>=24){truncated=true;continue}
      const text=clean(el.innerText,120);
      const href=el.href;
      if(text&&typeof href==='string'&&href.startsWith('https://')&&href.length<=512&&
         !/[?#\\@"'<>\s]/.test(href)&&!seen.has(href)){
        links.push({text,url:href});seen.add(href);
      }
      continue;
    }
    if(tag==='li'&&el.querySelector('p,li'))continue;
    const raw=el.innerText;
    const text=clean(raw,900);
    if(!text)continue;
    if(raw.length>900)truncated=true;
    if(blocks.length===64||total+text.length>12000){truncated=true;continue}
    total+=text.length;
    blocks.push({kind:tag,text});
  }
  if(location.href!==address)return {problem:'address'};
  if(!blocks.length&&!links.length)return {problem:'missing'};
  return {url:address,blocks,links,truncated};
}

function plan(request){
  const page=request?.op==='pages';
  if(page)assert(Object.keys(request).length===2&&Array.isArray(request.urls),'CHECK_PAGES');
  const entries=page?request.urls.map(url=>({url})):request;
  assert(Array.isArray(entries)&&entries.length>=1&&entries.length<=3,'CHECK_COUNT');
  const groups=new Map();
  entries.forEach((item,position)=>{
    assert(item&&typeof item==='object'&&Object.keys(item).length===(page?1:2),'BAD_REQUEST');
    const site=siteOf(item.url);
    if(!page)assert(Number.isInteger(item.index)&&item.index>0&&item.index<=30,'TABLE_NUMBER');
    const group=groups.get(item.url)||{url:item.url,site,items:[],page};
    assert(!group.items.some(it=>it.index===item.index),'DUPLICATE_SELECTION');
    group.items.push({position,index:item.index});
    groups.set(item.url,group);
  });
  return [...groups.values()];
}

function watchTabs(api){
  const owned=new Map(),listeners=[];
  const clear=()=>{for(const [ev,fn] of listeners)ev.removeListener(fn);owned.clear()};
  const flag=id=>{const state=owned.get(id);if(state)state.changed=true};
  const tabs=api.tabs;
  try{
    for(const [ev,fn] of [
      [tabs.onActivated,info=>flag(info.tabId)],[tabs.onDetached,flag],
      [tabs.onUpdated,(id,info)=>{
        const state=owned.get(id);
        if(state&&((info.url&&info.url!==state.url&&(state.reading||info.url!=='about:blank'))||
                    (state.reading&&info.status==='loading')))flag(id);
      }]
    ]){ev.addListener(fn);listeners.push([ev,fn])}
  }catch{clear();throw Error('TAB_GUARD_UNAVAILABLE')}
  return {clear,track(tab,url){
    assert(Number.isInteger(tab?.id)&&tab.id>=0&&Number.isInteger(tab.windowId),'CHECK_TAB');
    if(owned.has(tab.id)){flag(tab.id);throw Error('TAB_CHANGED')}
    const state={url,changed:false,reading:false};
    owned.set(tab.id,state);
    state.valid=t=>{
      if(!t||t.id!==tab.id||t.windowId!==tab.windowId||t.active!==false||t.incognito!==false||
         (t.pendingUrl&&t.pendingUrl!==url)||
         (t.url&&t.url!==url&&(state.reading||t.url!=='about:blank'))||
         (state.reading&&(t.pendingUrl||t.status!=='complete'||t.url!==url)))state.changed=true;
      return !state.changed;
    };
    return state;
  }};
}

const timer={now:()=>Date.now(),pause:ms=>new Promise(resolve=>setTimeout(resolve,ms))};

async function readGroup(group,paired,api,active,monitor,tableReader,clock,windowId){
  const {url,site,items,page}=group;
  assert(active(),'DISCONNECTED');
  const tab=await api.tabs.create({active:false,url,...(windowId===undefined?{}:{windowId})});
  const watch=monitor.track(tab,url);
  const until=clock.now()+22500;
  let missingSince,documentId,complete=false;
  try{
    if(windowId!==undefined&&tab.windowId!==windowId)watch.changed=true;
    assert(watch.valid(tab),'TAB_CHANGED');
    while(clock.now()<until){
      assert(active(),'DISCONNECTED');
      const t=await api.tabs.get(tab.id);
      assert(watch.valid(t),'TAB_CHANGED');
      if(t.status!=='complete'||t.pendingUrl||t.url!==url){await clock.pause(110);continue}
      watch.reading=true;
      await permit([site],paired,api);
      assert(active()&&!watch.changed,'TAB_CHANGED');
      const frames=await api.scripting.executeScript({target:{tabId:tab.id},
        func:page?readPage:tableReader,args:page?[url]:[items.map(i=>i.index),false,true,true,url]});
      const frame=frames?.[0];
      assert(active()&&!watch.changed,'TAB_CHANGED');
      assert(frames?.length===1&&frame.frameId===0&&frame.result&&typeof frame.documentId==='string'&&
        frame.documentId.length>0&&frame.documentId.length<=128,'READ_UNAVAILABLE');
      documentId??=frame.documentId;
      if(documentId!==frame.documentId){watch.changed=true;throw Error('DOCUMENT_CHANGED')}
      const problem=frame.result.problem;
      if(problem){
        if(problem==='address'){watch.changed=true;throw Error('TAB_CHANGED')}
        missingSince??=clock.now();
        if(['missing','position','overview'].includes(problem)&&clock.now()-missingSince<3500){
          await clock.pause(180);continue;
        }
        const code=['missing','position','overview','size','private','controls','clipped','shape'].includes(problem)?
          problem.toUpperCase():'UNAVAILABLE';
        throw Error((page?'PAGE_':'TABLE_')+code);
      }
      const pages=page?[frame.result]:frame.result.pages;
      assert(Array.isArray(pages)&&pages.length===items.length,'CHECK_COUNT');
      for(const result of pages){
        if(result?.url!==url){watch.changed=true;throw Error('TAB_CHANGED')}
        assert(utf8.encode(JSON.stringify(result)).length<=1048576,'CHECK_PAGE');
        if(page)result.links=result.links.filter(link=>{
          try{siteOf(link.url);return true}catch{return false}
        });
      }
      await permit([site],paired,api);
      assert(watch.valid(await api.tabs.get(tab.id)),'TAB_CHANGED');
      assert(active()&&clock.now()<until,'PAGE_TIMEOUT');
      complete=true;
      return items.map((item,i)=>({position:item.position,page:pages[i]}));
    }
    throw Error('PAGE_TIMEOUT');
  }finally{
    const end=watch.changed?null:await api.tabs.get(tab.id).catch(()=>null);
    if(end&&watch.valid(end)&&end.url===url&&!end.pendingUrl){
      try{await api.tabs.remove(tab.id)}catch{if(complete)throw Error('TAB_CLEANUP_UNCONFIRMED')}
    }else if(complete)throw Error('TAB_CLEANUP_UNCONFIRMED');
  }
}

export async function perform(request,paired,api,live,tableReader,clock=timer,windowId=undefined){
  assert(live(),'DISCONNECTED');
  const version=api.runtime.getManifest().version;
  if(request?.op==='explore'){
    assert(Object.keys(request).length===2,'CHECK_WEB_TASK');
    return explore(request.tasks,api,paired,live,windowId,clock);
  }
  if(request?.op==='login')return signIn(request,api,paired,live,windowId,clock);
  if(request?.op==='status'){
    assert(Object.keys(request).length===2,'BAD_STATUS_REQUEST');
    return {version,granted:await grants(request.sites,paired,api)};
  }
  if(request?.op==='access'){
    assert(Object.keys(request).length===1,'BAD_STATUS_REQUEST');
    return {version,https:await api.permissions.contains({origins:[broad]})===true};
  }
  const groups=plan(request);
  const sites=[...new Set(groups.map(g=>g.site))];
  await permit(sites,paired,api);
  assert(live(),'DISCONNECTED');
  const watch=watchTabs(api);
  try{
    let failure;
    const tasks=groups.map(async g=>{
      try{return await readGroup(g,paired,api,()=>!failure&&live(),watch,tableReader,clock,windowId)}
      catch(e){failure??=e;throw e}
    });
    const outcomes=await Promise.allSettled(tasks);
    if(failure)throw failure;
    assert(live(),'DISCONNECTED');
    await permit(sites,paired,api);
    return {pages:outcomes.flatMap(r=>r.value).sort((a,b)=>a.position-b.position).map(v=>v.page)};
  }finally{watch.clear()}
}

export function register(api,tableReader){
  api.runtime.onConnectExternal.addListener(port=>{
    const sender=port.sender,endpoint=sender?.url;
    if(port.name!=='jarvis-local-v1'||!local.test(endpoint)||sender?.frameId!==0||
       sender.origin!==new URL(endpoint).origin||sender.tab?.incognito!==false||!Number.isInteger(sender.tab.id)||
       !Number.isInteger(sender.tab.windowId)||sender.tab.windowId<0){
      port.disconnect();return;
    }
    const challenge=hex(crypto.getRandomValues(new Uint8Array(24)));
    let attached=true,used=false;
    let expires=Date.now()+35000;
    const live=()=>attached&&Date.now()<expires;
    let timeout=setTimeout(()=>{if(attached)port.disconnect()},35000),heartbeat;
    port.onDisconnect.addListener(()=>{attached=false;clearTimeout(timeout);clearInterval(heartbeat)});
    port.onMessage.addListener(async msg=>{
      if(used||!live()){port.disconnect();return}
      used=true;
      try{
        const cfg=await (await fetch(api.runtime.getURL('jarvis-pair.json'),{cache:'no-store'})).json();
        assert(cfg.id===api.runtime.id&&/^[a-f0-9]{64}$/.test(cfg.key)&&Array.isArray(cfg.sites),'NOT_PAIRED');
        const key=await crypto.subtle.importKey('raw',bytes(cfg.key),{name:'HMAC',hash:'SHA-256'},false,['sign','verify']);
        const {body,mac}=msg;
        assert(typeof body==='string'&&body.length<8000&&/^[a-f0-9]{64}$/.test(mac),'INVALID_ENVELOPE');
        assert(await crypto.subtle.verify('HMAC',key,bytes(mac),stamp('request',endpoint,challenge,body)),'PAIR_REQUIRED');
        const request=JSON.parse(body);
        if(request?.op==='login'&&live()){
          clearTimeout(timeout);
          expires=Date.now()+141000;
          timeout=setTimeout(()=>{if(attached)port.disconnect()},141000);
          heartbeat=setInterval(()=>{if(live())port.postMessage({waiting:true})},15000);
        }
        let result;
        try{result=JSON.stringify(await perform(request,cfg.sites,api,live,tableReader,timer,sender.tab.windowId))}
        catch(e){result=JSON.stringify({error:/^[A-Z_]{2,50}$/.test(e?.message)?e.message:'CHROME_UNAVAILABLE'})}
        const tag=hex(await crypto.subtle.sign('HMAC',key,stamp('response',endpoint,challenge,result)));
        if(live())port.postMessage({body:result,mac:tag});
      }catch{if(attached)port.disconnect()}
    });
    port.postMessage({challenge});
  });
}
