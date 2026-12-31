// Served only on the one-shot control page, with no external scripts or resources.
(()=>{
  const message=document.querySelector('p');
  const endpoint=location.pathname;
  const send=async (part,packet)=>{
    const response=await fetch(endpoint+'/'+part,{method:'POST',body:JSON.stringify(packet),
      credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',
      headers:{'Content-Type':'application/json'}});
    if(!response.ok)throw Error();
    return response.json();
  };
  let completed=false;
  const fail=async()=>{
    if(completed)return;
    completed=true;
    message.textContent='연결을 확인하지 못했습니다. 이 프로필에서 확장 버전과 사이트 권한을 확인하세요.';
    try{
      await send('closed',{reason:'no_reply'});
      if(history.length===1&&location.pathname===endpoint)window.close();
    }catch{}
  };
  try{
    const port=chrome.runtime.connect(document.body.dataset.extension,{name:'jarvis-local-v1'});
    port.onDisconnect.addListener(()=>{void chrome.runtime.lastError;fail()});
    port.onMessage.addListener(async packet=>{
      try{
        if(packet.waiting===true){
          message.textContent='로그인은 열린 인증 탭에서 직접 진행해 주세요. 자비스 IO는 지정했던 완료 표시만 확인합니다.';
        }else if(packet.challenge){
          port.postMessage(await send('start',packet));
          message.textContent=document.body.dataset.status==='true'?'확장 프로그램의 접근 권한을 확인하고 있습니다.':'허용된 공개 자료를 별도 탭에서 확인하고 있습니다.';
        }else{
          const result=await send('finish',packet);
          completed=true;
          message.textContent=result.ok?'자료를 확인했습니다.':'자료를 읽지 못했습니다. 실행 결과를 확인하세요.';
          port.disconnect();
          if(history.length===1&&location.pathname===endpoint)window.close();
        }
      }catch{fail();port.disconnect()}
    });
  }catch{fail()}
})();
