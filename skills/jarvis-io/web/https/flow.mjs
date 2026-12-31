// All UI trials use a newly created, inactive, permission-checked document.
// No selectors, raw IDs or tab handles cross the extension boundary.
export function validateSteps(task){
  const ok=(b)=>{if(!b)throw Error('CHECK_WEB_STEPS')};
  if('catalog' in task)ok(typeof task.catalog==='boolean');
  if(!('steps' in task))return;
  ok(!('action' in task)&&Array.isArray(task.steps)&&task.steps.length>0&&task.steps.length<=12);
  const text=(v,n=100)=>typeof v==='string'&&v.length>0&&v.length<=n&&v===v.trim()&&
    !/[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/u.test(v);
  for(const s of task.steps){
    ok(s&&Object.getPrototypeOf(s)===Object.prototype&&text(s.label));
    const extra={expand:'',collapse:'',select:'',radio:'',check:'checked',toggle:'pressed',choose:'option',fill:'value'};
    ok(Object.hasOwn(extra,s.kind));
    const field=extra[s.kind];
    ok(Object.keys(s).every(k=>['kind','label','section','ref'].includes(k)||(field&&k===field)));
    if('section' in s)ok(text(s.section));
    if('ref' in s)ok(typeof s.ref==='string'&&/^[a-f0-9]{20}$/.test(s.ref));
    if(field==='value')ok(text(s.value,160)&&!/[<>@\\]|(?:https?:|www\.)|(?:\d[ .-]?){8,}/i.test(s.value));
    if(field==='option')ok(text(s.option));
    if(field==='checked'||field==='pressed')ok(typeof s[field]==='boolean');
  }
}

// This function is serialized by Chrome. It is self-contained, has no page
// script dependency and never returns text-field values or previously typed data.
export async function formDocument(expected,phase,steps){
  const error=code=>({problem:code});
  const blocked=()=>document.querySelector('input[type="password"],input[autocomplete="username"],input[autocomplete*="password"],input[autocomplete="one-time-code"],input[autocomplete^="cc-"]');
  const live=()=>window.top===window&&location.href===expected&&!blocked();
  if(!live())return error(blocked()?'LOGIN_REQUIRED':'TARGET_CHANGED');
  const risky=/(?:password|passcode|pin\b|one.time|authenticat|credential|token|api.key|captcha|verification|security.code|secret|credit.card|debit.card|card.number|cvv|bank.account|sign[ -]?(up|in)|log[ -]?(in|out)|buy(\s|$)|pay(?:ment|\b)|delete|subscribe|privacy|agree|consent|accept|checkout|purchase|terms\b|order now|submit|upload|send\b|publish|save changes|register\b|비밀번호|인증|계정|결제|동의|약관|입금|구매|주문|전송|가입|구독|저장|제출|삭제|로그인|로그아웃|등록)/i;
  const normalize=s=>String(s||'').normalize('NFC').replace(/\s+/gu,' ').trim();
  const safe=v=>v&&v.length<=100&&!risky.test(v)&&!/[<>\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069@]|(?:\d[ -.]){6,}|[0-9]{7}/u.test(v);
  const visible=e=>{
    if(!e||!e.isConnected||e.closest('dialog,[aria-modal=true],[hidden],[inert],[aria-hidden=true],[contenteditable]'))return false;
    const r=e.getBoundingClientRect();
    return r.width>0&&r.height>0&&e.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true});
  };
  const labelText=e=>{
    if(!e||!visible(e))return '';
    if(e.matches('input,select,textarea'))return '';
    // Read label text only. Do not include the associated input or option list.
    if(!e.querySelector('select,textarea,input'))return normalize(e.innerText);
    return normalize([...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join(' '));
  };
  function associated(e){
    if(e.localName!=='input'||!['checkbox','radio'].includes(e.type)||
       !e.isConnected||e.closest('[hidden],[aria-hidden=true],[inert],[contenteditable],dialog,[aria-modal=true]'))return;
    // Some accessible controls draw the mark on an associated label and
    // give the actual input zero opacity. Only operate on a visible label
    // whose native control association and click target both match.
    const rect=e.getBoundingClientRect();
    if(!rect.width||!rect.height||!e.checkVisibility({visibilityProperty:true,contentVisibilityAuto:true}))return;
    const labels=[...e.labels||[]].filter(v=>v.control===e&&visible(v)&&
        !v.querySelector('a[href],button,select,textarea')&&!v.closest('a[href],[aria-disabled=true]'));
    return labels.length===1?labels[0]:undefined;
  }
  const nameOf=e=>{
    const ids=e.getAttribute('aria-labelledby');
    if(ids){
      const names=ids.trim().split(/\s+/).map(k=>labelText(document.getElementById(k))).filter(Boolean);
      if(names.length)return normalize(names.join(' '));
    }
    const aria=normalize(e.getAttribute('aria-label'));
    const generic=/^(radio(?: button)?|check ?box|option|choice|toggle|입력|선택|체크박스|라디오 버튼)$/i;
    if(aria&&!generic.test(aria))return aria;
    const labels=[...e.labels||[]].map(labelText).filter(Boolean);
    if(labels.length&&!generic.test(normalize(labels.join(' '))))return normalize(labels.join(' '));
    if(e.matches('input,select,textarea')){
      if(e.type==='checkbox'||e.type==='radio'){
        const neighbor=e.nextSibling;
        if(neighbor?.nodeType===3&&normalize(neighbor.textContent))return normalize(neighbor.textContent);
        if(e.nextElementSibling?.matches('span,label')&&labelText(e.nextElementSibling))return labelText(e.nextElementSibling);
      }
      const prev=e.previousElementSibling;
      if(prev?.localName==='label'&&(!prev.htmlFor||prev.htmlFor===e.id))return labelText(prev);
      return normalize(e.placeholder||e.title||aria||labels.join(' '));
    }
    return labelText(e)||normalize(e.title);
  };
  const headings=[...document.querySelectorAll('main h1,main h2,main h3,main h4,article h2,article h3,h1,h2,h3,h4')].slice(0,360)
    .filter(e=>visible(e)&&!e.querySelector('button,select,input,textarea,[role=tab]')&&!e.matches('[role=tab],[role=button]'));
  function section(e){
    const box=e.closest('fieldset,[role=group],[role=radiogroup],[role=tablist],form');
    const legend=box?.querySelector(':scope > legend');
    const local=labelText(legend)||normalize(box?.getAttribute('aria-label'));
    if(local&&safe(local))return local;
    for(let i=headings.length-1;i>=0;i--){
      if(headings[i].compareDocumentPosition(e)&4){
        const heading=labelText(headings[i]).replace(/\s*#$/u,'').trim();
        return safe(heading)?heading:'';
      }
    }
    return '';
  }
  function model(e){
    const direct=visible(e);
    const handle=direct?e:associated(e);
    if(!handle||e.matches(':disabled,[readonly]')||e.closest('[aria-disabled=true],a[href]')||
       e.hasAttribute('formaction')||e.hasAttribute('formtarget')||e.hasAttribute('download'))return;
    const label=nameOf(e);
    if(!safe(label)||risky.test([e.name,e.id,e.getAttribute('aria-label'),e.getAttribute('autocomplete')].join(' ')))return;
    if([...e.labels||[]].some(v=>risky.test(labelText(v))))return;
    const form=e.form||e.closest('form');
    if(form){
      const target=new URL(form.action||expected,expected);
      if(target.origin!==location.origin||risky.test(target.pathname)||form.matches('[aria-disabled=true]')||
         form.querySelector('input[type=file],input[type=password],input[autocomplete^="cc-"]'))return;
    }
    const tag=e.localName,role=e.getAttribute('role');
    const caption=section(e);
    let kind,state,choices;
    if(tag==='summary'&&e.parentElement?.localName==='details'){
      if(e.querySelector('a,button,input,select,textarea'))return;
      kind='disclosure';state=()=>e.parentElement?.open===true;
    }else if(tag==='input'||tag==='textarea'||tag==='select'){
      if(tag==='select'){
        if(e.multiple||e.size>1)return;
        kind='list';
        choices=()=>[...e.options].filter(v=>!v.disabled&&!v.hidden&&!v.closest('optgroup[disabled]'));
      }else if(e.type==='radio'||e.type==='checkbox'){
        kind=e.type;state=()=>e.checked;
      }else if(['textarea','text','number','date','time','search','month','week'].includes(e.type)){
        if(e.autocomplete&&/^(cc-|tel|address-|email|current-|new-|one-time|username|transaction-)/i.test(e.autocomplete))return;
        kind=e.type;
      }else return;
    }else{
      if(e.form&&e.type!=='button'||e.querySelector('input,textarea,select,a[href]'))return;
      if(['checkbox','radio','switch'].includes(role)){
        if(!['true','false'].includes(e.getAttribute('aria-checked')))return;
        kind=role==='switch'?'toggle':role;
        state=()=>e.getAttribute('aria-checked')==='true';
        return {node:e,handle,kind,label,section:caption,state};
      }
      const attr=role==='tab'?'aria-selected':e.hasAttribute('aria-expanded')?'aria-expanded':'aria-pressed';
      if(!['false','true'].includes(e.getAttribute(attr)))return;
      kind=role==='tab'?'tab':attr==='aria-expanded'?'disclosure':'toggle';
      state=()=>e.getAttribute(attr)==='true';
    }
    return {node:e,handle,kind,label,section:caption,state,choices};
  }
  const selector='summary,button[aria-expanded],button[aria-pressed],[role=tab][aria-selected],[role=button][aria-expanded],[role=button][aria-pressed],[role=checkbox][aria-checked],[role=radio][aria-checked],[role=switch][aria-checked],input:not([type=hidden]),textarea,select';
  const nodes=[...document.querySelectorAll(selector)];
  if(nodes.length>600)return error('CONTROL_LIMIT');
  const records=nodes.map(model).filter(Boolean);
  const hash=async item=>{
    // Bind duplicate resolution to a semantic group and DOM identity, never a
    // page-provided selector or an index that can move to another control.
    const e=item.node;
    const key=e.id||e.getAttribute('aria-controls')||(e.localName==='summary'?e.parentElement?.id:'');
    if(!key)return;
    const signature=[expected,item.kind,item.section,item.label,e.localName,e.type||'',key];
    const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(signature)));
    return [...new Uint8Array(bytes).slice(0,10)].map(n=>n.toString(16).padStart(2,'0')).join('');
  };
  const kinds={expand:['disclosure'],collapse:['disclosure'],select:['tab'],toggle:['toggle'],radio:['radio'],check:['checkbox'],
    choose:['list'],fill:['textarea','text','number','date','time','month','week','search']};
  const matches=(item,s)=>kinds[s.kind]?.includes(item.kind)&&item.label===s.label&&(!s.section||s.section===item.section);
  const identical=(a,b)=>a&&b&&a.node===b.node&&a.handle===b.handle&&a.kind===b.kind&&a.label===b.label&&a.section===b.section;
  if(phase==='catalog'){
    const controls=await Promise.all(records.slice(0,80).map(async r=>{
      const ref=await hash(r);
      const meta={kind:r.kind,label:r.label,section:r.section};
      if(r.handle!==r.node)meta.via_label=true;
      if(ref)meta.ref=ref;
      if(r.state)meta.active=r.state();
      else if(r.choices){
        const options=r.choices();
        meta.options=options.slice(0,30).map(o=>normalize(o.label)).filter(safe);
        meta.limited=meta.options.length<options.length;
      }else meta.empty=r.node.value==='';
      return meta;
    }));
    if(!live())return error('TARGET_CHANGED');
    return {items:controls,truncated:records.length>controls.length};
  }
  const cases=[];
  for(const s of steps){
    const candidates=records.filter(v=>matches(v,s));
    const chosen=s.ref?(await Promise.all(candidates.map(async v=>await hash(v)===s.ref?v:undefined))).filter(Boolean):candidates;
    if(chosen.length!==1)return error(chosen.length?'AMBIGUOUS_CONTROL':'CONTROL_NOT_AVAILABLE');
    const item=chosen[0],e=item.node;
    if(!live()||!identical(item,model(e)))return error('CONTROL_CHANGED');
    let option;
    if(s.kind==='choose'){
      const possible=item.choices().filter(o=>normalize(o.label)===s.option);
      if(!safe(s.option)||possible.length!==1)return error('AMBIGUOUS_OPTION');
      option=possible[0];
    }
    const wanted=s.kind==='collapse'?false:s.kind==='toggle'?s.pressed:s.kind==='check'?s.checked:true;
    const panelState=()=>{
      const id=e.getAttribute('aria-controls');
      if(!id||/\s/.test(id)||!['disclosure','tab'].includes(item.kind))return 'unlinked';
      const panel=document.getElementById(id);
      if(!panel)return 'missing';
      if(panel.closest('[aria-hidden=true],[hidden],[inert]')||
          !panel.checkVisibility({visibilityProperty:true,contentVisibilityAuto:true})||
          !panel.getBoundingClientRect().height||!panel.getBoundingClientRect().width)return 'hidden';
      if(!visible(panel))return document.hidden?'background':'obscured';
      return 'visible';
    };
    const met=()=>{
      if(s.kind==='fill')return e.value===s.value&&e.validity.valid;
      if(s.kind==='choose')return e.selectedOptions.length===1&&e.selectedOptions[0]===option;
      if(s.kind==='check'&&e.indeterminate)return false;
      if(item.state()!==wanted)return false;
      const panel=panelState();
      if(panel==='unlinked')return true;
      // State selection is distinct from visibly painted panel content.
      // A hidden/disconnected panel is never a verified selection. On a
      // background tab the document can postpone painting a mounted panel.
      return wanted?panel==='visible'||(item.kind==='tab'&&panel==='background'):panel==='hidden';
    };
    if(s.kind==='fill'){
      if(e.type==='number'&&!/^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/.test(s.value))return error('INVALID_FIELD_VALUE');
      if(e.type==='date'&&!/^\d{4}-\d{2}-\d{2}$/.test(s.value))return error('INVALID_FIELD_VALUE');
      if(e.type==='time'&&!/^\d{2}:\d{2}(?::\d{2})?$/.test(s.value))return error('INVALID_FIELD_VALUE');
      if(e.value!==''&&e.value!==s.value)return error('NONEMPTY_FIELD');
      if(e.maxLength>=0&&s.value.length>e.maxLength)return error('FIELD_TOO_LONG');
    }
    cases.push({s,item,e,met,option,panelState});
  }
  if(!live()||cases.some(({item,e})=>!identical(item,model(e))))return error('CONTROL_CHANGED');
  if(phase==='check')return {matched:cases.map(record=>record.met()),panels:cases.map(record=>record.panelState())};
  if(phase!=='apply'||cases.length!==1)return error('CHECK_WEB_STEP');
  const {s,e,item,met,option}=cases[0];
  if(met())return {sent:false};
  if(item.state&&item.state()===(s.kind==='collapse'?false:s.kind==='toggle'?s.pressed:s.kind==='check'?s.checked:true))return error('STATE_INCONSISTENT');
  if(s.kind==='fill'&&e.value!=='')return error('NONEMPTY_FIELD');
  if(s.kind==='check'&&e.indeterminate)return error('INDETERMINATE');
  const handle=item.handle;
  handle.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
  const hit=()=>{
    const rect=handle.getBoundingClientRect(),x=rect.left+rect.width/2,y=rect.top+rect.height/2;
    const user=document.elementFromPoint(x,y);
    return !!user&&(user===handle||handle.contains(user))&&(handle===e||handle.control===e);
  };
  if(!hit()||!live()||!identical(item,model(e)))return error('CONTROL_OBSCURED');
  if(met())return {sent:false};
  if(s.kind==='fill'||s.kind==='choose'){
    if(s.kind==='fill'&&e.value!=='')return error('NONEMPTY_FIELD');
    if(option&&(!item.choices().includes(option)||normalize(option.label)!==s.option))return error('CONTROL_CHANGED');
    if(option){
      const set=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'selectedIndex').set;
      set.call(e,option.index);
    }else{
      const prototype=e.localName==='textarea'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype,'value').set.call(e,s.value);
    }
    e.dispatchEvent(new Event('input',{bubbles:true,composed:true}));
    if(live()&&e.isConnected)e.dispatchEvent(new Event('change',{bubbles:true}));
  }else {
    if(e.form&&e.type==='submit'||e.closest('a[href]'))return error('UNSAFE_CONTROL');
    handle.click();
  }
  return {sent:true};
}

// Sequence management stays in the extension. Each injection is pinned to the
// first document and preceded by a fresh tab/activity/host-permission check.
export async function performSteps(steps,call,clock,deadline){
  const receipts=[],written=[];
  const bounded=()=>{if(clock.now()>=deadline)throw Error('PAGE_TIMEOUT')};
  const pause=async ms=>{bounded();await clock.pause(ms);bounded()};
  let risk=false;
  async function verify(group){
    const until=Math.min(deadline,clock.now()+2100);
    let good=0,last;
    do{
      bounded();
      const state=await call('check',group);
      if(state.problem&&state.problem!=='CONTROL_NOT_AVAILABLE')throw Error(state.problem);
      const ok=state.matched?.length===group.length&&state.matched.every(v=>v===true);
      const panel=state.panels?.[0]||'unlinked';
      good=ok?(last===panel?good+1:1):0;
      last=panel;
      if(good>=2)return panel;
      await pause(ok?42:75);
    }while(clock.now()<until);
    throw Error('EFFECT_UNCONFIRMED');
  }
  for(const [n,s] of steps.entries()){
    const started=clock.now();
    const one={number:n+1,kind:s.kind,delivery:'not_sent',verified:false};
    receipts.push(one);
    try{
      bounded();
      // Resolve after preceding steps, including one that revealed this field.
      const end=Math.min(deadline,clock.now()+950);
      let before;
      do{
        before=await call('check',[s]);
        if(before.problem!=='CONTROL_NOT_AVAILABLE')break;
        await pause(85);
      }while(clock.now()<end);
      if(before.problem)throw Error(before.problem);
      if(before.matched?.length!==1)throw Error('CONTROL_CHANGED');
      if(!before.matched[0]){
        bounded();
        one.delivery='unknown';
        const sent=await call('apply',[s]);
        if(sent.problem){
          // The document function returns explicit failures only before dispatch.
          one.delivery='not_sent';
          throw Error(sent.problem);
        }
        if(typeof sent.sent!=='boolean')throw Error('UNKNOWN_DELIVERY');
        one.delivery=sent.sent?'sent':'not_sent';
        if(sent.sent){risk=true;await pause(45)}
      }
      const panel=await verify([s]);
      if(panel!=='unlinked')one.panel=panel;
      one.verified=true;
      if(['radio','choose','fill','check'].includes(s.kind))written.push(s);
    }catch(e){
      const reason=/^[A-Z_]{2,50}$/.test(e?.message)?e.message:'WEB_UNAVAILABLE';
      return {receipts,complete:false,form_confirmed:0,problem:reason,review:risk||one.delivery==='unknown'};
    }finally{one.ms=Math.max(0,Math.round(clock.now()-started))}
  }
  if(written.length){
    try{await verify(written)}
    catch{return {receipts,complete:false,form_confirmed:0,problem:'FORM_CHANGED',review:risk}}
  }
  return {receipts,complete:true,form_confirmed:written.length,review:false};
}
