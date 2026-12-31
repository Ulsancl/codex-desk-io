import {readTable,endpoint} from './selection.mjs';
const ui=id=>document.getElementById(id);
const say=message=>{ui('status').textContent=message};
let payload;
const errors={
  address:'공개 HTTPS 주소와 표 번호를 확인하세요. 검색 조건과 #이 있는 주소는 제외합니다.',
  clipped:'일부 행이 화면 밖이거나 숨겨져 있습니다. 화면 밖 행 포함을 선택하거나 표 전체가 보이게 조정하세요.',
  position:'표 번호가 맞는지 확인하고 화면 밖 행 포함을 선택하세요.',
  overview:'USGS 본문이 접혀 있을 수 있습니다. 페이지에서 Overview + 를 펼친 뒤 화면 밖 행 포함을 선택하세요.',
  missing:'열려 있는 표를 찾지 못했습니다. 본문을 펼치고 실제 표가 있는 탭에서 다시 시도하세요.',
  controls:'입력란이나 숨김 요소가 포함된 표는 읽을 수 없습니다.',
  size:'최대 본문 250행, 32열, 셀당 240자 범위의 표만 읽을 수 있습니다.',
  shape:'병합 셀이 없고 첫 행이 고유한 열 이름인 표를 선택하세요.',
  unsupported:'이 화면에서 표의 표시 상태를 확인하지 못했습니다.'
};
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
    if(!Number.isInteger(tab?.id)||!tab.active||tab.incognito||tab.pendingUrl||
       typeof tab.url!=='string'||!tab.url.startsWith('https://'))return say(errors.address);
    const [frame]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:readTable,
      args:[ui('index').valueAsNumber,ui('figures').checked,ui('whole').checked,true,tab.url]});
    const page=frame?.result;
    if(frame?.frameId!==0||!page)return say(errors.unsupported);
    if(page.problem)return say(errors[page.problem]||errors.unsupported);
    const current=await chrome.tabs.get(tab.id);
    if(page.url!==tab.url||current.url!==tab.url||current.pendingUrl||!current.active||
       current.incognito||current.windowId!==tab.windowId)
      return say('대상 탭이 바뀌었습니다. 원하는 탭에서 다시 열어 주세요.');
    const raw=JSON.stringify(page);
    if(new Blob([raw]).size>1048576)throw Error();
    ui('preview').textContent=JSON.stringify(page,null,2);
    payload=raw;
    ui('review').hidden=false;
    say('본문 '+page.table.rows.length+'행, '+page.table.headers.length+'열입니다. 전송 전 내용을 확인하세요.');
  }catch{say('Chrome에서 이 탭을 읽지 못했습니다. 공개 웹사이트에서 확장을 다시 열어 주세요.')}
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
