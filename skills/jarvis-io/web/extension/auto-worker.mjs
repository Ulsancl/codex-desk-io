// Optional MV3 worker. No timer or external connection survives a request.
import {readTable} from './selection.mjs';
const encoder=new TextEncoder();
const bytes=s=>Uint8Array.from(s.match(/../g),p=>parseInt(p,16));
const hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
const require=(ok,code)=>{if(!ok)throw Error(code)};
const stamp=(kind,endpoint,challenge,body)=>encoder.encode([kind,endpoint,challenge,body].join('\n'));
const local=/^http:\/\/127\.0\.0\.1:[1-9][0-9]{3,4}\/jarvis-io\/[0-9a-f]{48}$/;
export function checkRequest(item,allowed){
  require(item&&Object.keys(item).length===2&&typeof item.url==='string'&&item.url.length<=512&&
    /^https:\/\/(?:[a-z0-9-]+\.)+[a-z]{2,63}\/[^?#\\@\s]*$/.test(item.url),'BAD_URL');
  const url=new URL(item.url);
  require(url.href===item.url&&allowed.includes(url.origin)&&!url.username&&!url.password,'SITE_NOT_PAIRED');
  require(Number.isInteger(item.index)&&item.index>=1&&item.index<=30,'TABLE_NUMBER');
}
async function config(){
  const data=await (await fetch(chrome.runtime.getURL('jarvis-pair.json'),{cache:'no-store'})).json();
  require(data.id===chrome.runtime.id&&/^[0-9a-f]{64}$/.test(data.key),'NOT_PAIRED');
  const key=await crypto.subtle.importKey('raw',bytes(data.key),{name:'HMAC',hash:'SHA-256'},false,['sign','verify']);
  return {key,sites:data.sites};
}

// A status check only asks about the caller's preconfigured origins. It never
// opens a target page, requests new grants or lists other permissions.
export async function probe(request,sites,api){
  require(Object.keys(request).length===2&&request.op==='status'&&Array.isArray(request.sites)&&
    request.sites.length>=1&&request.sites.length<=8&&new Set(request.sites).size===request.sites.length&&
    request.sites.every(s=>typeof s==='string'&&sites.includes(s)&&new URL(s).origin===s&&s.startsWith('https://')),
    'BAD_STATUS_REQUEST');
  const granted=await Promise.all(request.sites.map(s=>api.permissions.contains({origins:[s+'/*']})));
  return {version:api.runtime.getManifest().version,granted};
}

export function groupTables(request){
  const groups=new Map();
  request.forEach(({url,index},position)=>{
    if(!groups.has(url))groups.set(url,[]);
    groups.get(url).push({index,position});
  });
  return [...groups].map(([url,items])=>({url,items}));
}

const poll={now:()=>Date.now(),pause:ms=>new Promise(done=>setTimeout(done,ms))};

// Observe only our temporary tab while the request is alive. Do not inspect
// other tabs or close a target the user touched, even if it is now inactive.
function monitor(api){
  const tabs=new Map();
  const activated=info=>tabs.get(info.tabId)?.changed();
  const updated=(id,info)=>tabs.get(id)?.updated(info);
  const detached=id=>tabs.get(id)?.changed();
  const listeners=[[api.tabs.onActivated,activated],[api.tabs.onUpdated,updated],[api.tabs.onDetached,detached]];
  const registered=[];
  const release=()=>{
    tabs.clear();
    for(const [event,fn] of registered)event.removeListener(fn);
  };
  try{
    for(const [event,fn] of listeners){
      event.addListener(fn);
      registered.push([event,fn]);
    }
  }catch{release();throw Error('TAB_GUARD_UNAVAILABLE')}
  const track=(tab,url)=>{
    let changed=false,reading=false;
    const mark=()=>{changed=true};
    const updated=info=>{
      if((info.url&&info.url!==url&&(reading||info.url!=='about:blank'))||
         (reading&&info.status==='loading'))mark();
    };
    if(tabs.has(tab.id)){
      tabs.get(tab.id).changed();
      throw Error('TAB_CHANGED');
    }
    tabs.set(tab.id,{changed:mark,updated});
    const protect=state=>{
      if(!state||state.id!==tab.id||state.windowId!==tab.windowId||state.active!==false||state.incognito!==false||
         (state.pendingUrl&&state.pendingUrl!==url)||
         (state.url&&state.url!==url&&(reading||state.url!=='about:blank'))||
         (reading&&(state.pendingUrl||state.status!=='complete'||state.url!==url)))mark();
      return !changed;
    };
    return {protect,begin:()=>{reading=true},untouched:()=>!changed,changed:mark};
  };
  return {release,track};
}

async function collect({url,items},isCurrent,api,clock,monitor){
  require(isCurrent(),'DISCONNECTED');
  const tab=await api.tabs.create({active:false,url});
  require(Number.isInteger(tab.id)&&tab.id>=0&&Number.isInteger(tab.windowId),'CHECK_TAB');
  const watch=monitor.track(tab,url);
  const until=clock.now()+22500;
  const numbers=items.map(x=>x.index);
  let missingSince,documentId,complete=false;
  try{
    require(watch.protect(tab),'TAB_CHANGED');
    while(clock.now()<until){
      require(isCurrent(),'DISCONNECTED');
      const current=await api.tabs.get(tab.id);
      require(watch.protect(current),'TAB_CHANGED');
      if(current.status==='complete'&&!current.pendingUrl&&current.url===url){
        require(isCurrent(),'DISCONNECTED');
        watch.begin();
        const frames=await api.scripting.executeScript({
          target:{tabId:tab.id},func:readTable,args:[numbers,false,true,true,url]
        });
        require(isCurrent(),'DISCONNECTED');
        require(watch.untouched(),'TAB_CHANGED');
        const frame=frames?.[0];
        require(frames?.length===1&&frame?.frameId===0&&frame.result,'READ_UNAVAILABLE');
        require(typeof frame.documentId==='string'&&frame.documentId.length>0&&frame.documentId.length<=128,
                'DOCUMENT_UNAVAILABLE');
        documentId??=frame.documentId;
        if(frame.documentId!==documentId){
          watch.changed();
          throw Error('DOCUMENT_CHANGED');
        }
        require(clock.now()<until,'PAGE_TIMEOUT');
        const issue=frame.result.problem;
        if(issue){
          if(issue==='address'){watch.changed();throw Error('TAB_CHANGED')}
          missingSince??=clock.now();
          // Observe natural rendering only. No click, scrolling or hidden cell access.
          if(['position','missing','overview'].includes(issue)&&clock.now()-missingSince<3500){
            await clock.pause(180);
            continue;
          }
          throw Error('TABLE_'+String(issue).toUpperCase());
        }
        const pages=frame.result.pages;
        require(Array.isArray(pages)&&pages.length===items.length,'CHECK_COUNT');
        for(const page of pages){
          if(page?.url!==url){watch.changed();throw Error('TAB_CHANGED')}
          require(encoder.encode(JSON.stringify(page)).length<=1048576,'CHECK_PAGE');
        }
        const end=await api.tabs.get(tab.id);
        require(watch.protect(end),'TAB_CHANGED');
        require(isCurrent(),'DISCONNECTED');
        require(clock.now()<until,'PAGE_TIMEOUT');
        complete=true;
        return items.map(({position},i)=>({position,page:pages[i]}));
      }
      await clock.pause(100);
    }
    throw Error('PAGE_TIMEOUT');
  }finally{
    const last=watch.untouched()?await api.tabs.get(tab.id).catch(()=>null):null;
    if(last&&watch.protect(last)&&!last.pendingUrl&&last.url===url){
      try{await api.tabs.remove(tab.id)}
      catch{if(complete)throw Error('TAB_CLEANUP_UNCONFIRMED')}
    }else if(complete)throw Error(watch.untouched()?'TAB_CLEANUP_UNCONFIRMED':'TAB_CHANGED');
  }
}

export async function readApproved(request,sites,isCurrent,api,clock=poll){
  require(Array.isArray(request)&&request.length>0&&request.length<=3,'CHECK_COUNT');
  for(const item of request)checkRequest(item,sites);
  const selections=new Set(request.map(({url,index})=>JSON.stringify([url,index])));
  require(selections.size===request.length,'DUPLICATE_SELECTION');
  const origins=[...new Set(request.map(o=>new URL(o.url).origin))];
  require(isCurrent(),'DISCONNECTED');
  // All grants must arrive before creating even the first tab.
  const grants=await Promise.all(origins.map(s=>api.permissions.contains({origins:[s+'/*']})));
  require(grants.every(yes=>yes===true),'SITE_PERMISSION_REQUIRED');
  require(isCurrent(),'DISCONNECTED');
  const watch=monitor(api);
  try{
    let failure;
    const active=()=>!failure&&isCurrent();
    const jobs=groupTables(request).map(async group=>{
      try{return await collect(group,active,api,clock,watch)}
      catch(error){
        failure??=error instanceof Error?error:Error('CHROME_UNAVAILABLE');
        throw failure;
      }
    });
    const outcomes=await Promise.allSettled(jobs);
    if(failure)throw failure;
    require(isCurrent(),'DISCONNECTED');
    const pages=outcomes.flatMap(o=>o.value).sort((a,b)=>a.position-b.position).map(x=>x.page);
    require(pages.length===request.length,'CHECK_COUNT');
    return {pages};
  }finally{watch.release()}
}

export function accept(port){
  const sender=port.sender,endpoint=sender?.url;
  if(port.name!=='jarvis-local-v1'||!local.test(endpoint)||sender?.frameId!==0||
     sender?.origin!==new URL(endpoint).origin||sender?.tab?.incognito||!Number.isInteger(sender?.tab?.id)){
    port.disconnect();return;
  }
  const challenge=hex(crypto.getRandomValues(new Uint8Array(24)));
  let live=true,used=false;
  const expires=Date.now()+35000;
  const current=()=>live&&Date.now()<expires;
  const timer=setTimeout(()=>{if(live)port.disconnect()},35000);
  port.onDisconnect.addListener(()=>{live=false;clearTimeout(timer)});
  port.onMessage.addListener(async message=>{
    if(used||!current()){port.disconnect();return}
    used=true;
    try{
      const {key,sites}=await config();
      const {body,mac}=message;
      require(typeof body==='string'&&body.length<3200&&/^[0-9a-f]{64}$/.test(mac),'INVALID_ENVELOPE');
      require(await crypto.subtle.verify('HMAC',key,bytes(mac),stamp('request',endpoint,challenge,body)),'PAIR_REQUIRED');
      const request=JSON.parse(body);
      let result;
      if(request?.op==='status'){
        result=JSON.stringify(await probe(request,sites,chrome));
      }else{
        require(Array.isArray(request)&&request.length>0&&request.length<=3,'CHECK_COUNT');
        for(const item of request)checkRequest(item,sites);
        try{result=JSON.stringify(await readApproved(request,sites,current,chrome))}
        catch(error){
          const code=String(error?.message||'');
          result=JSON.stringify({error:/^[A-Z_]{2,50}$/.test(code)?code:'CHROME_UNAVAILABLE'});
        }
      }
      const tag=hex(await crypto.subtle.sign('HMAC',key,stamp('response',endpoint,challenge,result)));
      if(current())port.postMessage({body:result,mac:tag});
    }catch{if(live)port.disconnect()}
  });
  port.postMessage({challenge});
}
if(typeof chrome!=='undefined'&&chrome.runtime?.onConnectExternal)
  chrome.runtime.onConnectExternal.addListener(accept);
