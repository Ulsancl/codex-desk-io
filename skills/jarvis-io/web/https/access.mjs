// Optional access is requested only from the popup's own button click.
export function accessPanel(doc,api){
  const grant={origins:['https://*/*']};
  const panel=doc.createElement('section');
  const add=(tag,text)=>{
    const node=doc.createElement(tag);
    node.textContent=text;
    panel.appendChild(node);
    return node;
  };
  add('strong','공개 웹 조사 · 선택 권한');
  add('p','한 번 허용하면 새 사이트마다 등록할 필요가 없습니다. Chrome 권한은 로그인한 사이트를 포함한 모든 HTTPS 사이트의 데이터를 읽고 변경할 수 있는 범위입니다. 공개 자료에만 사용하세요.');
  const state=add('p','권한을 확인하고 있습니다.');
  state.setAttribute('role','status');
  const enable=add('button','모든 HTTPS 사이트 허용');
  const disable=add('button','추가 권한 해제');
  disable.style.backgroundColor='#455361';
  panel.appendChild(doc.createElement('hr'));
  doc.querySelector('header').after(panel);
  const lock=()=>{enable.disabled=disable.disabled=true};
  const refresh=async message=>{
    lock();
    try{
      const on=await api.permissions.contains(grant);
      state.textContent=(message||'')+(on?'전체 HTTPS 권한이 켜져 있습니다.':'기존 등록 사이트만 자동으로 확인합니다.');
      enable.hidden=on;disable.hidden=!on;
      enable.disabled=on;disable.disabled=!on;
    }catch{state.textContent='권한 상태를 확인하지 못했습니다. Chrome 확장 관리에서 확인하세요.'}
  };
  const choose=async on=>{
    lock();
    let ok=false;
    try{ok=on?await api.permissions.request(grant):await api.permissions.remove(grant)}
    catch{ok=false}
    await refresh(ok?'':'변경되지 않았습니다. ');
  };
  enable.onclick=()=>choose(true);
  disable.onclick=()=>choose(false);
  return refresh();
}
