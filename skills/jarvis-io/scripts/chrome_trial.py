"""Optional local login self-test on the standard temporary Chrome handoff.
One in-memory test account. No outside site, real credential or persistent cookie.
"""
import hmac
import secrets
import time
from hashlib import sha256

from local_files import require,encode
from chrome_access import FILES,VERSION


def same(a,b):
    return type(a) is str and a.isascii() and hmac.compare_digest(a,b)


class Trial:
    def __init__(self):
        self.stage='new'
        self.name='trial-'+secrets.token_hex(6)
        self.secret=secrets.token_hex(24)
        self.session=None

    def authenticate(self,data):
        require(self.stage=='login' and type(data) is dict and set(data)=={'account','key'}
                and same(data['account'],self.name) and same(data['key'],self.secret),'TRIAL_DENIED')
        self.secret=None
        self.session=secrets.token_hex(24)
        self.stage='authenticated'
        return {'session':self.session}

    def resume(self,data):
        require(self.stage=='authenticated' and type(data) is dict and set(data)=={'session'}
                and same(data['session'],self.session),'TRIAL_SESSION_REQUIRED')
        self.session=None
        self.stage='returned'
        return {'marker':'Trial complete'}

    def page(self,exchange,nonce,handoff):
        import chrome_link as link
        require(self.stage=='new' and exchange.access,'TRIAL_UNAVAILABLE')
        raw=link.asset(link.WEB/'https'/'interaction.mjs')
        require(sha256(raw).hexdigest()==FILES['interaction.mjs'],'UNRECOGNIZED_EXTENSION_PACKAGE')
        # Use the same credential-free marker observer as the public handoff.
        observer='function authMarker'+raw.decode().split('export function authMarker',1)[1].split('export async function signIn',1)[0]
        cfg=encode({'name':self.name,'key':self.secret}).decode()
        self.stage='login'
        return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<title>Jarvis IO 로그인 자체 시험</title><body data-extension="{exchange.extension}" data-status="true">
<h1>자비스 IO 일회용 시험 계정</h1>
<p>이 PC의 전용 시험 계정만 사용합니다. 개인 정보를 입력하지 마세요.</p>
<form><label>시험 사용자 <input autocomplete="username" readonly value="{self.name}"></label>
<button type="submit">시험 시작</button></form><script nonce="{nonce}">
{observer}
(()=>{{
  const fixture={cfg}, initial=location.href, local=location.pathname;
  const send=async(op,body)=>{{
    const res=await fetch(local+'/'+op,{{method:'POST',cache:'no-store',credentials:'omit',redirect:'error',
      headers:{{'Content-Type':'application/json'}},body:JSON.stringify(body)}});
    if(!res.ok)throw Error();
    return res.json();
  }};
  const form=document.querySelector('form');
  form.onsubmit=async event=>{{
    event.preventDefault();
    if(!authMarker(initial,'start',''))return;
    form.hidden=true;
    const token=await send('trial-login',{{account:fixture.name,key:fixture.key}});
    history.replaceState(null,'',local+'/return');
    const result=await send('trial-return',token);
    document.querySelector('h1').textContent=result.marker;
    const address=initial+'/return';
    if(!authMarker(address,'end','Trial complete'))return;
    await new Promise(resolve=>setTimeout(resolve,100));
    if(!authMarker(address,'end','Trial complete'))return;
    history.replaceState(null,'',local);
    {handoff}
  }};
  // This is a test-only button on our own account page, not a web login action.
  requestAnimationFrame(()=>form.requestSubmit());
}})();
</script></body></html>"""


def run():
    import chrome_link as link
    start=time.perf_counter()
    cfg=link.load_config(link.home())
    require(cfg.get('interactive_web'),'WEB_EXTENSION_22_REQUIRED')
    exchange=link.Exchange(cfg,dict(op='access'))
    exchange.trial=Trial()
    response=link._exchange(exchange,28,None)
    require(exchange.authenticated and exchange.finished and response.get('version')==VERSION and
            exchange.trial.stage=='returned','TRIAL_UNCONFIRMED')
    return dict(status='verified',scope='local_test_account',authenticated=True,
                return_marker=True,signed_handoff=True,external_login=False,
                account_retained=False,ms=round(1000*(time.perf_counter()-start),2))
