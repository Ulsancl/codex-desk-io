import {readTable,endpoint} from './selection.mjs';
const ui=id=>document.getElementById(id);
const say=message=>{ui('status').textContent=message};
let payload;
function clear(){
  ui('review').hidden=true;
  ui('preview').textContent='';
  ui('code').value='';
  payload=null;
}
ui('read').onclick=async()=>{
  clear();
  say('표를 확인하고 있습니다.');
  ui('read').disabled=true;
  try{
    const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
    const [frame]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:readTable,
      args:[ui('index').valueAsNumber,ui('figures').checked]});
    const page=frame?.result;
    if(frame.frameId!==0||!page||page.url!==tab.url)throw Error();
    const raw=JSON.stringify(page);
    if(new Blob([raw]).size>1048576)throw Error();
    ui('preview').textContent=JSON.stringify(page,null,2);
    payload=raw;
    ui('review').hidden=false;
    say('전송 전입니다. 표의 모든 행을 확인하세요.');
  }catch{say('주소와 표 번호를 확인하세요. 병합 셀과 입력란이 없는 작은 공개 표만 지원합니다.')}
  finally{ui('read').disabled=false}
};
ui('save').onclick=()=>{
  if(!payload)return;
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([payload],{type:'application/json'}));
  link.download='jarvis-table.json';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),10000);
};
ui('send').onclick=async()=>{
  const raw=payload;
  if(!raw)return;
  ui('send').disabled=ui('read').disabled=true;
  try{
    const {url,key}=endpoint(ui('code').value);
    const allowed=await chrome.permissions.request({origins:['http://127.0.0.1/*']});
    if(!allowed)throw Error();
    const response=await fetch(url,{method:'POST',body:JSON.stringify({key,page:JSON.parse(raw)}),
      credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(3000)});
    if(response.status!==204)throw Error();
    clear();
    say('수신기가 자료를 확인했습니다. 저장 결과는 실행 창에서 확인하세요.');
  }catch{say('수신 확인이 없습니다. 재전송 전에 실행 창에서 결과를 확인하세요.')}
  finally{ui('code').value='';ui('send').disabled=ui('read').disabled=false}
};
