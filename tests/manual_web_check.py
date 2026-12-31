"""Explicit Windows/Chrome smoke test for the shipped document functions.

This test opens its own single-use local page via the existing signed handoff.
It exercises DOM behavior in Chrome, not public site or isolated-world access.
It never inspects the user's tabs. It cannot grant extension permissions.
"""
from pathlib import Path
import sys,time,secrets
base=Path(__file__).resolve().parents[1]
kit=base/'skills'/'jarvis-io'
sys.path[:0]=[str(kit/'scripts'),str(kit/'windows/scripts')]
import chrome_link as link, chrome_update as ext, chrome_access, web_grid
from local_files import require


class Check:
 def __init__(self):
  self.stage='new'; self.results=None
 def page(self,exchange,nonce,handoff):
  assert self.stage=='new' and exchange.access
  self.stage='sent'
  assets=ext.release(True)
  raw=assets['auto-worker.mjs'].decode()
  form=raw.split('export async function formDocument',1)[1].split('export async function performSteps',1)
  view=raw.split('export async function webDocument',1)[1].split('function safeDestination',1)[0]
  self.code='async function webDocument'+view+'\nasync function formDocument'+form[0]+'\nasync function performSteps'+form[1].split('register(chrome,readTable);')[0]
  assert 'chrome.' not in self.code and '</script' not in self.code
  return ("""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>Jarvis IO / Public control checks</title></head><body data-extension="__ID__" data-status="true">
<h1>자비스 IO 브라우저 자체 시험</h1><p>일회용 양식과 그림의 입력 확인을 진행합니다. 실제 제출은 지원하지 않습니다.</p>
<main><h2>Alpha</h2><details id="a"><summary>Show details</summary>First</details>
<h2>Beta</h2><details id="b"><summary>Show details</summary>Second</details>
<button type="button" role="tab" aria-selected="false" id="case" aria-controls="panel">Panel two</button><div role="tabpanel" id="panel" hidden>Panel data</div><button id="power" aria-pressed="false">Preview</button>
<form id="draft" action="/never"><fieldset><legend>Samples</legend>
<label for="t">Item</label><input id="t" maxlength="40">
<label for="qty">Count</label><input id="qty" type="number" min="2" max="15">
<label for="date">Visit</label><input type="date" id="date">
<label for="a0">Economy</label><input id="a0" type="radio" name="tier">
<label for="a1">Standard</label><input id="a1" style="opacity:0" type="radio" name="tier">
<label><input type="checkbox" id="view" style="opacity:0"> Color legend</label>
<label for="unit">Units</label><select id="unit"><option>Choose</option><option>Percent</option></select>
<label for="extra">Notes</label><textarea id="extra"></textarea>
<label for="fixed">Existing</label><input id="fixed" value="preserved">
<button type="submit">Submit</button>
</fieldset></form>
<table><thead><tr><th rowspan="2">Group</th><th colspan="2">Results</th></tr>
<tr><th scope="col">A</th><th scope="col">B</th></tr></thead>
<tbody><tr><th rowspan="0" scope="rowgroup">Jan</th><td>1</td><td>2</td></tr>
<tr><td colspan="2">3</td></tr></tbody><tbody><tr><th>Feb</th><td>4</td><td>5</td></tr></tbody></table>
<canvas width="180" height="80"></canvas><canvas width="180" height="80"></canvas>
</main>
<script nonce="__NONCE__">__FUNCTIONS__
(async()=>{
 const address=location.href, at=location.pathname;
 const send=async(op,value)=>{
  const response=await fetch(at+'/'+op,{method:'POST',cache:'no-store',credentials:'omit',redirect:'error',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
  if(!response.ok)throw Error();
  return response.json();
 };
 try{
  const started=performance.now();
  const clock={now:()=>performance.now(),pause:ms=>new Promise(r=>setTimeout(r,ms))};
  let submitted=0;
  const el=id=>document.getElementById(id);
  el('draft').addEventListener('submit',e=>{submitted++;e.preventDefault()});
  el('case').onclick=function(){el('panel').hidden=false;this.setAttribute('aria-selected','true')};
  el('power').onclick=function(){this.setAttribute('aria-pressed',String(this.getAttribute('aria-pressed')!=='true'))};
  const ctx=document.querySelector('canvas').getContext('2d');
  ctx.fillStyle='teal';ctx.fillRect(10,15,40,65);ctx.fillRect(75,40,40,40);
  const controls=await formDocument(address,'catalog',[]);
  const step=(kind,label,extra={})=>({kind,label,...extra});
  const value=(label,value)=>step('fill',label,{value});
  const steps=[step('select','Panel two'),step('expand','Show details',{section:'Beta'}),step('toggle','Preview',{pressed:true}),
    value('Item','Sample A'),value('Count','7'),value('Visit','2027-01-15'),
    step('radio','Standard'),step('check','Color legend',{checked:true}),step('choose','Units',{option:'Percent'}),
    value('Notes','Working draft'),step('collapse','Show details',{section:'Beta'})];
  const call=(phase,list)=>formDocument(address,phase,list);
  const ambiguous=await call('apply',[step('expand','Show details')]);
  const preserved=await call('apply',[value('Existing','changed')]);
  const result=await performSteps(steps,call,clock,clock.now()+10000);
  const after=await call('check',steps.slice(3,-1));
  const proof=[!el('a').open,!el('b').open,el('power').getAttribute('aria-pressed')==='true',
    el('t').value==='Sample A',el('qty').value==='7',el('date').value==='2027-01-15',
    el('a1').checked&&!el('a0').checked,el('view').checked,el('unit').value==='Percent',
    el('extra').value==='Working draft',submitted===0,el('fixed').value==='preserved'];
  const inspect=await webDocument(address,'inspect',{tables:[1],images:[1,2]});
  const replay=await performSteps(steps.slice(3,-1),call,clock,clock.now()+10000);
  const received=await send('trial-login',{proof,after,result,replay,ambiguous,preserved,controls,
   grid:inspect.data,images:inspect.pixels.map(p=>p.problem||[p.width,p.height]),ms:performance.now()-started});
  await send('trial-return',{session:received.session});
  __READY__
 }catch(e){document.querySelector('p').textContent='시험 중단';await send('closed',{reason:'no_reply'});window.close()}
})();
</script></body></html>""").replace('__ID__',exchange.extension).replace('__NONCE__',nonce).replace('__FUNCTIONS__',self.code).replace('__READY__',handoff)
 def authenticate(self,data):
  assert self.stage=='sent' and type(data) is dict
  self.results=data
  self.stage='probed'
  self.once=secrets.token_hex(24)
  return {'session':self.once}
 def resume(self,data):
  assert self.stage=='probed' and data==dict(session=self.once)
  self.stage='returned'
  return {'ok':True}
if __name__=='__main__':
 if sys.argv[1:]!=['--run'] or not __debug__ or sys.platform!='win32':
  raise SystemExit('On Windows use --run to explicitly run the local Chrome test.')
 require(link.home().exists(),'PAIR_REQUIRED')
 start=time.perf_counter()
 cfg=link.load_config(link.home())
 ex=link.Exchange(cfg,dict(op='access'))
 ex.trial=Check()
 state=link._exchange(ex,25,None)
 assert ex.authenticated and ex.finished and state['version']==chrome_access.VERSION and ex.trial.stage=='returned'
 r=ex.trial.results
 print('signed',state['version'],'elapsed_ms',round(1000*(time.perf_counter()-start),2),'fixture',round(r['ms'],2))
 assert r['result']['receipts'][0]['panel']=='visible'
 assert r['proof']==[True]*12 and r['result']['complete'] and r['result']['form_confirmed']==7
 assert all(c['verified'] for c in r['result']['receipts']) and len(r['result']['receipts'])==11
 assert all(c['delivery']=='not_sent' for c in r['replay']['receipts']) and r['replay']['complete']
 assert r['preserved']['problem']=='NONEMPTY_FIELD' and r['ambiguous']['problem']=='AMBIGUOUS_CONTROL'
 assert r['images']==[[180,80],'IMAGE_NOT_RENDERED']
 assert web_grid.decode(r['grid'][0])['rows']==[['Group','Results',None],[None,'A','B'],['Jan','1','2'],[None,'3',None],['Feb','4','5']]
 print('11 verified actions, 7 final controls, zero submit and zero duplicate writes')
