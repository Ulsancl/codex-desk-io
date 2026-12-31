"""Opt-in, one-shot Chrome handoff. Exact sites and disposable tab results only."""
from __future__ import annotations
import argparse
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from page_bridge import page_data,public_url,reject_post
import chrome_access as access

WEB=HERE.parent/'web'
PAIR='jarvis-pair.json'
ASSETS=('selection.mjs','popup.html','popup.mjs','popup.css')
AUTO='auto-worker.mjs'


def home():
    require(os.name=='nt' and 'LOCALAPPDATA' in os.environ,'WINDOWS_REQUIRED')
    return checked_path(Path(os.environ['LOCALAPPDATA'])/'JarvisIO'/'Chrome',directory=True)


def origin(site):
    require(type(site) is str and site.startswith('https://'),'EXACT_SITE_REQUIRED')
    url=public_url(site.rstrip('/')+'/')
    require(urlsplit(url).path=='/' and site in (url,url[:-1]),'EXACT_SITE_REQUIRED')
    return url[:-1]


def asset(path):
    return read_local(path,{'.json','.html','.js','.mjs','.css'},256*1024)


def publish(folder,name,payload):
    path=folder/name
    if os.path.lexists(path):checked_path(path)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    try:os.replace(f.name,path)
    finally:Path(f.name).unlink(missing_ok=True)
    require(asset(path)==payload,'COPY_FAILED')


def setup(folder,identifier,sites):
    require(type(identifier) is str and re.fullmatch('[a-p]{32}',identifier),'CHECK_EXTENSION_ID')
    require(1<=len(sites)<=8,'SELECT_SITES')
    allowed=sorted(set(map(origin,sites)))
    require(len(allowed)==len(sites),'SELECT_SITES')
    folder=checked_path(folder,directory=True)
    target=decode(asset(folder/'manifest.json'))
    template=decode(asset(WEB/'extension'/'manifest.json'))
    require(target.get('name')==template['name'] and target.get('manifest_version')==3
            and target.get('action')==template.get('action'),'WRONG_EXTENSION_FOLDER')
    require(not set(p.name for p in folder.iterdir())-{'manifest.json',PAIR,AUTO,*ASSETS,'_metadata'},
            'CHECK_EXTENSION_FILES')
    previous=decode(asset(folder/PAIR)) if (folder/PAIR).exists() else None
    if previous:require(previous.get('id')==identifier,'WRONG_EXTENSION_ID')
    for name in ASSETS:
        require(asset(folder/name)==asset(WEB/'extension'/name),'UPDATE_POPUP_FIRST')
    key=secrets.token_hex(32)
    config=dict(id=identifier,key=key,sites=allowed)
    template.update(background={'service_worker':AUTO,'type':'module'},
                    externally_connectable={'matches':['http://127.0.0.1/jarvis-io/*']},
                    host_permissions=[site+'/*' for site in allowed])
    publish(folder,AUTO,asset(WEB/'extension'/AUTO))
    publish(folder,PAIR,encode(config))
    publish(folder,'manifest.json',encode(template))
    return dict(configured=True,sites=allowed,requires_chrome_reload=True,connected=False)


def load_config(folder,*,raw=False):
    config=decode(asset(folder/PAIR))
    require(type(config) is dict and set(config)=={'id','key','sites'} and
            re.fullmatch('[a-p]{32}',config['id']) and re.fullmatch('[0-9a-f]{64}',config['key'])
            and type(config['sites']) is list and 1<=len(config['sites'])<=8 and
            list(map(origin,config['sites']))==config['sites'],'CHECK_PAIR')
    if not raw and decode(asset(folder/'manifest.json')).get('version') in access.OPTIONAL:
        from connection_check import local
        require(local(folder,config)['files_verified'],'EXTENSION_FILES_DIFFER')
        return config|dict(optional_https=True,interactive_web=decode(asset(folder/'manifest.json'))['version']==access.VERSION)
    return config


def validate_requests(requests,sites,*,optional=False):
    require(type(requests) is list and 1<=len(requests)<=3,'CHECK_COUNT')
    for entry in requests:
        require(type(entry) is dict and set(entry)=={'url','index'} and
                type(entry['index']) is int and 1<=entry['index']<=30,'TABLE_NUMBER')
        url=public_url(entry['url'])
        if optional:access.url(url)
        else:require('https://'+urlsplit(url).netloc in sites,'SITE_NOT_PAIRED')
    require(len({(e['url'],e['index']) for e in requests})==len(requests),'DUPLICATE_SELECTION')
    return requests


class Exchange:
    def __init__(self,config,requests):
        self.optional=config.get('optional_https') is True
        self.probe=type(requests) is dict and requests.get('op')=='status'
        self.access=type(requests) is dict and requests.get('op')=='access'
        self.pages=type(requests) is dict and requests.get('op')=='pages'
        self.web=type(requests) is dict and requests.get('op') in ('explore','login')
        if self.web:
            import web_session
            require(self.optional and config.get('interactive_web'),'WEB_EXTENSION_23_REQUIRED')
            web_session.validate(requests)
            self.requests=requests
        elif self.access or self.pages:
            require(self.optional,'OPTIONAL_EXTENSION_REQUIRED')
            if self.pages:
                urls=requests.get('urls')
                require(set(requests)=={'op','urls'} and type(urls) is list and 1<=len(urls)<=3 and
                        all(access.url(u)==u for u in urls) and len(set(urls))==len(urls),'CHECK_PAGES')
            else:require(set(requests)=={'op'},'BAD_STATUS_REQUEST')
            self.requests=requests
        elif self.probe:
            require(set(requests)=={'op','sites'} and type(requests['sites']) is list
                    and 1<=len(requests['sites'])<=8 and all(
                        (access.url(site+'/')==site+'/' and origin(site)==site) if self.optional
                        else site in config['sites'] for site in requests['sites'])
                    and len(set(requests['sites']))==len(requests['sites']),'SITE_NOT_PAIRED')
            self.requests=requests
        else:self.requests=validate_requests(requests,config['sites'],optional=self.optional)
        self.secret=bytes.fromhex(config['key'])
        self.extension=config['id']
        self.origins=tuple(config['sites'])
        self.path='/jarvis-io/'+secrets.token_hex(24)
        self.challenge=None
        self.result=None
        self.error=None
        self.authenticated=False
        self.finished=False

    def mac(self,kind,body):
        stamp='\n'.join([kind,self.endpoint,self.challenge,body]).encode()
        return hmac.digest(self.secret,stamp,'sha256').hex()

    def start(self,packet):
        require(not self.challenge and type(packet) is dict and set(packet)=={'challenge'} and
                re.fullmatch('[0-9a-f]{48}',packet['challenge']),'CHECK_CHALLENGE')
        self.challenge=packet['challenge']
        body=encode(self.requests).decode()
        return dict(body=body,mac=self.mac('request',body))

    def finish(self,packet):
        require(self.challenge and not self.finished and type(packet) is dict and set(packet)=={'body','mac'}
                and type(packet['body']) is str and len(packet['body'])<=4*MIB
                and type(packet['mac']) is str and hmac.compare_digest(
                    self.mac('response',packet['body']),packet['mac']),'UNVERIFIED_RESPONSE')
        response=decode(packet['body'].encode())
        require(type(response) is dict,'CHECK_RESPONSE')
        if set(response)=={'error'}:
            error=response['error']
            require(type(error) is str and re.fullmatch('[A-Z_]{2,50}',error),'CHECK_RESPONSE')
            self.error=error
        elif self.web:
            import web_session
            self.result=web_session.check(response,self.requests)
        elif self.access:
            require(set(response)=={'version','https'} and response['version'] in access.OPTIONAL and
                    type(response['https']) is bool,'CHECK_RESPONSE')
            self.result=response
        elif self.pages:
            urls=self.requests['urls']
            require(set(response)=={'pages'} and type(response['pages']) is list and
                    len(response['pages'])==len(urls),'CHECK_RESPONSE')
            self.result=[access.check_page(page,url) for page,url in zip(response['pages'],urls)]
        elif self.probe:
            require(type(response) is dict and set(response)=={'version','granted'} and
                    type(response['version']) is str and re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){0,3}',response['version'])
                    and type(response['granted']) is list and len(response['granted'])==len(self.requests['sites'])
                    and all(type(g) is bool for g in response['granted']),'CHECK_RESPONSE')
            self.result=response
        else:
            require(set(response)=={'pages'} and type(response['pages']) is list and
                    len(response['pages'])==len(self.requests),'CHECK_RESPONSE')
            self.result=[page_data(p,q['url']) for p,q in zip(response['pages'],self.requests)]
        self.authenticated=True
        self.finished=True
        return {'ok':self.result is not None}


def receiver(exchange,timeout,cancelled=None):
    from http.server import BaseHTTPRequestHandler,HTTPServer
    js=asset(WEB/'auto'/'handoff.js').decode()
    trial=getattr(exchange,'trial',None)
    deadline=time.monotonic()+timeout

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def setup(self):
            self.request.settimeout(max(.01,min(1.5,deadline-time.monotonic())))
            super().setup()
        def respond(self,data,mime,nonce=None):
            self.send_response(200)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            if nonce:self.send_header('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'; "
                                    "connect-src 'self'; base-uri 'none'; script-src 'nonce-"+nonce+"'")
            self.end_headers()
            self.wfile.write(data)
        def valid(self):
            return self.headers.get_all('Host')==[exchange.host] and time.monotonic()<deadline
        def do_GET(self):
            if not self.valid() or self.path!=exchange.path or exchange.challenge:
                self.send_error(404);return
            nonce=secrets.token_hex(20)
            if trial is not None:
                self.respond(trial.page(exchange,nonce,js).encode(),'text/html',nonce)
                return
            page=('<!doctype html><html lang="ko"><meta charset="utf-8"><title>Jarvis IO</title>'
                  '<body data-extension="'+exchange.extension+'" data-status="'+str(exchange.probe or exchange.access).lower()+'"><h1>Jarvis IO</h1>'
                  '<p>이 컴퓨터의 Chrome 확장과 연결하고 있습니다.</p><script nonce="'+nonce+'">'+js+'</script></body></html>')
            self.respond(page.encode(),'text/html',nonce)
        def do_POST(self):
            unread=True
            try:
                require(self.valid() and self.headers.get_all('Origin')==['http://'+exchange.host]
                        and not self.headers.get_all('Transfer-Encoding')
                        and self.headers.get_content_type()=='application/json'
                        and len(self.headers.get_all('Content-Length',[]))==1,'LOCAL_PAGE_REQUIRED')
                length=int(self.headers['Content-Length'])
                require(0<length<=8*MIB,'CHECK_LENGTH')
                raw=self.rfile.read(length)
                unread=False
                require(len(raw)==length and self.valid(),'EXPIRED')
                if trial is not None and self.path==exchange.path+'/trial-login':
                    response=trial.authenticate(decode(raw))
                elif trial is not None and self.path==exchange.path+'/trial-return':
                    response=trial.resume(decode(raw))
                elif self.path==exchange.path+'/start':
                    require(trial is None or trial.stage=='returned','TRIAL_SESSION_REQUIRED')
                    response=exchange.start(decode(raw))
                elif self.path==exchange.path+'/finish':response=exchange.finish(decode(raw))
                elif self.path==exchange.path+'/closed' and decode(raw)=={'reason':'no_reply'}:
                    # An unsigned local message can only fail this exchange.
                    require(not exchange.finished,'EXPIRED')
                    exchange.error='CHROME_WORKER_DISCONNECTED' if exchange.challenge else 'CHROME_NOT_CONNECTED'
                    exchange.finished=True
                    response={'ok':False}
                else:raise ValueError('UNKNOWN_ENDPOINT')
            except Exception:
                reject_post(self,unread=unread);return
            self.respond(encode(response),'application/json')

    class Local(HTTPServer):
        allow_reuse_address=False
        def handle_error(self,*_):pass
        def receive(self):
            while not exchange.finished and time.monotonic()<deadline:
                self.timeout=min(.05,max(.01,deadline-time.monotonic()))
                require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
                if os.name=='nt':
                    import ctypes
                    require(not ctypes.windll.user32.GetAsyncKeyState(0x1b)&0x8000,'CANCELLED')
                self.handle_request()
            require(exchange.finished,'CHROME_NO_RESPONSE' if not exchange.challenge else 'CHROME_WORKER_DISCONNECTED')
            if exchange.error:raise ValueError(exchange.error)
            return exchange.result
    server=Local(('127.0.0.1',0),Handler)
    exchange.host='127.0.0.1:'+str(server.server_port)
    exchange.endpoint='http://'+exchange.host+exchange.path
    return server


def chrome():
    import ctypes as c
    for n in (0x26,0x2a,0x1c):
        folder=c.create_unicode_buffer(260)
        if c.windll.shell32.SHGetFolderPathW(None,n,None,0,folder)!=0:continue
        path=Path(folder.value)/'Google/Chrome/Application/chrome.exe'
        if path.is_file() and path.is_absolute() and not path.drive.startswith('\\'):
            for p in (*path.parents,path):require(not p.lstat().st_file_attributes&0x400,'CHECK_CHROME_PATH')
            return path
    raise ValueError('CHROME_NOT_INSTALLED')


def installation(exchange):
    """Do not launch a new handoff against mixed or unrecognized extension files."""
    from connection_check import local
    root=home()
    config=load_config(root)
    require(config['id']==exchange.extension and tuple(config['sites'])==exchange.origins and
            (config.get('optional_https') is True)==exchange.optional and
            hmac.compare_digest(bytes.fromhex(config['key']),exchange.secret),'CHROME_CONFIGURATION_CHANGED')
    result=local(root,config)
    require(result['files_verified'],'EXTENSION_FILES_DIFFER')
    if exchange.web:require(result['disk_version']==access.VERSION,'WEB_EXTENSION_23_REQUIRED')
    return result['disk_version']


def _exchange(exchange,timeout,cancelled):
    require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    original=installation(exchange)
    with receiver(exchange,timeout,cancelled) as server:
        program=chrome()
        require(installation(exchange)==original,'CHROME_CONFIGURATION_CHANGED')
        require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
        # No debugging flags, profile switching, browser restart or resident process.
        subprocess.Popen([str(program),exchange.endpoint],cwd=program.parent,close_fds=True,shell=False,
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        pages=server.receive()
    require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    require(installation(exchange)==original,'CHROME_CONFIGURATION_CHANGED')
    return pages


def status(config,sites=None,*,live=False,cancelled=None):
    subset=[origin(s) for s in sites] if sites else list(config['sites'])
    e=Exchange(config,dict(op='status',sites=subset))
    report=dict(configured=len(subset),connected=None,granted=None,pages_opened=0)
    if not live:return report
    result=_exchange(e,12,cancelled)
    return dict(report,connected=True,granted=result['granted'],version=result['version'],
                ready=all(result['granted']))


def collect(config,requests,folder,*,timeout=40,cancelled=None):
    start=time.perf_counter()
    exchange=Exchange(config,requests)
    output=checked_path(folder,directory=True,destination=True)
    pages=_exchange(exchange,timeout,cancelled)
    checked_path(output,directory=True,destination=True).mkdir(mode=0o700)
    rows=[]
    for i,page in enumerate(pages,1):
        data=encode(page)
        filename=f'page-{i}.json'
        path=checked_path(output/filename,destination=True)
        with path.open('xb') as stream:stream.write(data)
        require(read_local(path,{'.json'},MIB)==data,'SAVE_FAILED')
        item=dict(file=filename,sha256=sha256(data).hexdigest(),rows=len(page['table']['rows']),
                  columns=len(page['table']['headers']))
        if 'layout' in page:item['layout']=page['layout']
        rows.append(item)
    return dict(connected=True,verified=True,pages=rows,tabs=len({q['url'] for q in requests}),
                ms=round(1000*(time.perf_counter()-start),3))


def main():
    cli=argparse.ArgumentParser(allow_abbrev=False)
    sub=cli.add_subparsers(dest='op',required=True)
    init=sub.add_parser('pair',allow_abbrev=False)
    init.add_argument('--extension',required=True)
    init.add_argument('--site',action='append',required=True)
    update=sub.add_parser('update',allow_abbrev=False)
    update.add_argument('--optional-https',action='store_true')
    access_status=sub.add_parser('access',allow_abbrev=False)
    access_status.add_argument('--live',action='store_true',required=True)
    pages=sub.add_parser('pages',allow_abbrev=False)
    pages.add_argument('--url',action='append',required=True)
    sub.add_parser('login-test',allow_abbrev=False)
    action=update.add_mutually_exclusive_group()
    action.add_argument('--backups',action='store_true')
    action.add_argument('--restore')
    action.add_argument('--resume')
    update.add_argument('--apply',action='store_true')
    update.add_argument('--reviewed')
    probe=sub.add_parser('status',allow_abbrev=False)
    probe.add_argument('--live',action='store_true')
    probe.add_argument('--diagnose',action='store_true')
    probe.add_argument('--site',action='append')
    read=sub.add_parser('read',allow_abbrev=False)
    read.add_argument('--table',nargs=2,action='append',required=True)
    read.add_argument('--out',required=True)
    args=cli.parse_args()
    try:
        if args.op=='pair':answer=setup(home(),args.extension,args.site)
        elif args.op=='update':
            from chrome_update import run
            answer=run(home(),args)
        elif args.op=='login-test':
            import chrome_trial
            answer=chrome_trial.run()
        elif args.op in ('access','pages'):
            answer=access.request(load_config(home()),None if args.op=='access' else args.url)
        elif args.op=='status':
            if args.diagnose:
                from connection_check import diagnostic
                answer=diagnostic(home(),args.site,live=args.live)
            else:answer=status(load_config(home()),args.site,live=args.live)
        else:
            require(all(re.fullmatch('[1-9][0-9]?',n) for _,n in args.table),'TABLE_NUMBER')
            answer=collect(load_config(home()),[dict(url=u,index=int(n)) for u,n in args.table],args.out)
        print(encode(answer).decode())
        return 1 if 'error' in answer else 0
    except Exception as e:
        print(encode(dict(verified=False,error=safe_error(e))).decode())
        return 1


if __name__=='__main__':sys.exit(main())
