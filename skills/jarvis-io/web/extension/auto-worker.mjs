// Optional MV3 worker. No timer or external connection survives a request.
import {readTable} from './selection.mjs';
const encoder=new TextEncoder();
const bytes=s=>Uint8Array.from(s.match(/../g),p=>parseInt(p,16));
const hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
const require=(ok,code)=>{if(!ok)throw Error(code)};
const stamp=(kind,endpoint,challenge,body)=>encoder.encode([kind,endpoint,challenge,body].join('\n'));
const local=/^http:\/\/127\.0\.0\.1:[1-9][0-9]{3,4}\/jarvis-io\/[0-9a-f]{48}$/;
export function checkRequest(item,allowed){
  require(item&&typeof item.url==='string'&&item.url.length<=512&&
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

async function collect({url,items},isCurrent){
  require(await chrome.permissions.contains({origins:[new URL(url).origin+'/*']}),'SITE_PERMISSION_REQUIRED');
  require(isCurrent(),'DISCONNECTED');
  const tab=await chrome.tabs.create({active:false,url});
  const until=Date.now()+22500;
  let missingSince;
  let changed=false;
  try{
    while(Date.now()<until&&isCurrent()){
      const current=await chrome.tabs.get(tab.id);
      if(current.active||current.incognito||current.pendingUrl&&current.pendingUrl!==url||
         current.url&&current.url!=='about:blank'&&current.url!==url){
        changed=true;
        throw Error('TAB_CHANGED');
      }
      if(current.status==='complete'&&current.url===url){
        const snapshots=await Promise.all(items.map(async({index,position})=>{
          const [frame]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:readTable,
            args:[index,false,true,true]});
          require(isCurrent()&&frame?.frameId===0&&frame.result,'READ_UNAVAILABLE');
          return {position,page:frame.result,documentId:frame.documentId};
        }));
        require(snapshots.every(s=>s.documentId===snapshots[0].documentId),'DOCUMENT_CHANGED');
        const issue=snapshots.find(x=>x.page.problem)?.page.problem;
        if(issue){
          missingSince??=Date.now();
          if(['position','missing'].includes(issue)&&Date.now()-missingSince<3500){
            await new Promise(ok=>setTimeout(ok,180));
            continue;
          }
          throw Error('TABLE_'+issue.toUpperCase());
        }
        for(const {page} of snapshots){
          require(page.url===url&&encoder.encode(JSON.stringify(page)).length<=1048576,'CHECK_PAGE');
        }
        const end=await chrome.tabs.get(tab.id);
        require(!end.active&&!end.pendingUrl&&end.url===url,'TAB_CHANGED');
        return snapshots;
      }
      await new Promise(ok=>setTimeout(ok,100));
    }
    throw Error('PAGE_TIMEOUT');
  }finally{
    // Never enumerate tabs or close a page the user selected or navigated.
    if(!changed){
      const current=await chrome.tabs.get(tab.id).catch(()=>null);
      if(current&&!current.active&&!current.pendingUrl&&current.url===url)await chrome.tabs.remove(tab.id).catch(()=>{});
    }
  }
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
        const outcomes=await Promise.allSettled(groupTables(request).map(group=>collect(group,current)));
        const failed=outcomes.find(o=>o.status==='rejected');
        const code=String(failed?.reason?.message||'');
        result=JSON.stringify(failed?{error:/^[A-Z_]{2,50}$/.test(code)?code:'CHROME_UNAVAILABLE'}:
          {pages:outcomes.flatMap(o=>o.value).sort((a,b)=>a.position-b.position).map(x=>x.page)});
      }
      const tag=hex(await crypto.subtle.sign('HMAC',key,stamp('response',endpoint,challenge,result)));
      if(current())port.postMessage({body:result,mac:tag});
    }catch{if(live)port.disconnect()}
  });
  port.postMessage({challenge});
}
if(typeof chrome!=='undefined'&&chrome.runtime?.onConnectExternal)
  chrome.runtime.onConnectExternal.addListener(accept);
