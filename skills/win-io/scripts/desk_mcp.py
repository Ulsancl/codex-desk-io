"""Local stdio MCP. One foreground action per reviewed observation. No sockets or shell."""
import json
import os
from pathlib import Path
import re
import sys
import threading
import time

if __package__ in ('',None):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from window_frame import APPS, no_duplicates, require

VERSION='6.0.0'
PROTOCOLS=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
MAX_INPUT=32768
MAX_PNG=6*1024*1024


def obj(fields,required=()):
    return {'type':'object','properties':fields,'required':list(required),'additionalProperties':False}


def vec(n):
    return {'type':'array','items':{'type':'integer','minimum':0,'maximum':65536},'minItems':n,'maxItems':n}


def tool(name,description,schema,readonly):
    return {'name':name,'description':description,'inputSchema':schema,
            'annotations':{'readOnlyHint':readonly,'destructiveHint':not readonly,
                           'idempotentHint':name=='health','openWorldHint':False}}


STR={'type':'string'}
BOOL={'type':'boolean'}
REVIEW={'ocr':BOOL,'lang':STR,'crop':vec(4),'preview':BOOL,'scale':{'type':'integer','minimum':1,'maximum':3},
        'expect':STR,'expect_digit':{'type':'string','pattern':'^[0-9]$'}}
VIEW=obj({**REVIEW,'app':{'type':'string','enum':sorted(APPS)},'document':STR,'editor_only':BOOL,
          'title_sha256':STR,'hwnd':{'type':'integer','minimum':1},'prepare':BOOL,
          'wait_for_target_ms':{'type':'integer','minimum':1,'maximum':4000}},['app'])
ACTION=obj({'op':{'type':'string','enum':['type','digit','move','click','scroll','commit_cell','save']},
            'point':vec(2),'text':{'type':'string','maxLength':160},'digit':STR,'steps':{'type':'integer'},
            'document':STR},['op'])
ACT=obj({**REVIEW,'ticket':STR,'action':ACTION,'prepare_next':BOOL},['ticket','action'])
TOOLS=[
    tool('health','Local server and OCR availability only. Never reads a window or sends input.',obj({}),True),
    tool('observe','Read one authorized foreground window. For Word, Excel or Notepad use document (exact filename including extension), editor_only:true and preview:true. With a known hwnd and document, wait_for_target_ms can wait up to 4000 ms for foreground without activating anything. Add prepare:true only before a requested action. Never send credentials.',VIEW,True),
    tool('act','Use the last ticket once for one authorized action. On editor previews include preview:true without OCR or crop. type sends literal text. commit_cell (Excel Tab) and save (Ctrl+S) require the same document filename. Verify the file after saving. prepare_next:true optionally returns a new ticket. Inspect the result before any further input. Never retry uncertain delivery.',ACT,False)
]


def capabilities():
    result={'server':'desk_native','version':VERSION,'transport':'stdio','window_access':False,
            'built_in_computer_use':False,'windows':sys.platform=='win32','pillow':False,'ocr':[]}
    try:
        from PIL import Image
        result['pillow']=bool(Image)
        from winrt.windows.media.ocr import OcrEngine
        result['ocr']=[lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except (ImportError,RuntimeError,OSError):
        pass
    return result


class Session:
    def __init__(self,desktop=None):
        self.win=desktop
        self.pending=None
        self.state='new'

    def call(self,name,args):
        require(isinstance(args,dict) and 'op' not in args,'INVALID_REQUEST')
        if name=='health':
            require(not args,'UNEXPECTED_FIELDS')
            return capabilities()
        require(name in ('observe','act'),'UNKNOWN_TOOL')
        # Keep the foreground adapter out of discovery and health checks.
        import native
        import secrets
        execute=name=='act'
        pending=self.pending
        self.pending=None
        plan={'op':'act' if execute else 'view',**args}
        prepare_next=plan.pop('prepare_next',False) if execute else False
        require(isinstance(prepare_next,bool) and (not prepare_next or (
            plan.get('preview') is True and not plan.get('crop'))),'FULL_TARGET_REVIEW_REQUIRED')
        native.parse(plan,execute)
        require(not prepare_next or plan['action']['op']!='save','CHECK_SAVED_FILE_FIRST')
        start=time.perf_counter()
        fresh=[]
        if execute:
            token=plan.get('ticket')
            require(pending and type(token) is str and token.isascii() and
                    secrets.compare_digest(token,pending[0]),'EXPIRED_OR_USED')
        if plan.get('ocr'):
            from local_ocr import engine
            engine(plan.get('lang'))
        if self.win is None:
            self.win=native.Desktop()
        win=self.win
        if execute:
            result=native.act_plan(win,pending[1],plan,fresh.append if prepare_next else None)
        else:
            proof,result=native.view_plan(win,plan)
        require(len(result.get('png',''))<=MAX_PNG,'IMAGE_TOO_LARGE')
        if fresh:
            proof=fresh[0]
        if fresh or (not execute and plan.get('prepare')):
            left=native.TTL_MS-(win.tick64()-proof['tick'])
            require(0<left<=native.TTL_MS,'EXPIRED')
            token=secrets.token_hex(16)
            self.pending=(token,proof)
            result.update(ticket=token,ttl_ms=left)
        result['ms']=round((time.perf_counter()-start)*1000,3)
        return result

    def request(self,message):
        if not isinstance(message,dict) or message.get('jsonrpc')!='2.0':
            return error(None,-32600,'Invalid Request')
        method=message.get('method')
        params=message.get('params',{})
        if 'id' not in message:
            if method=='notifications/initialized' and self.state=='starting':
                self.state='ready'
            elif method=='notifications/cancelled':
                self.pending=None
            return None
        mid=message['id']
        if type(mid) not in (str,int) or not isinstance(method,str):
            return error(None,-32600,'Invalid Request')
        if not isinstance(params,dict):
            return error(mid,-32602,'Invalid params')
        out={'jsonrpc':'2.0','id':mid}
        if method=='initialize' and self.state=='new':
            proto=params.get('protocolVersion')
            self.state='starting'
            out['result']={'protocolVersion':proto if proto in PROTOCOLS else PROTOCOLS[0],
                'capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'desk_native','version':VERSION}}
        elif method=='ping':
            out['result']={}
        elif self.state!='ready':
            return error(mid,-32002,'Server not initialized')
        elif method=='tools/list':
            out['result']={'tools':TOOLS}
        elif method=='tools/call':
            try:
                result=self.call(params.get('name'),params.get('arguments',{}))
                image=result.pop('png',None)
                content=[{'type':'text','text':json.dumps(result,ensure_ascii=False,separators=(',',':'))}]
                if image:
                    content.append({'type':'image','mimeType':'image/png','data':image})
                out['result']={'content':content,'isError':False}
            except Exception as exc:
                self.pending=None
                reason=str(exc)
                if type(exc) not in (ValueError,RuntimeError) or not re.fullmatch(r'[A-Za-z0-9 _/.;:-]{1,110}',reason):
                    reason=type(exc).__name__
                message={'error':reason,'retry':False,'instruction':'Inspect state before any further action.'}
                out['result']={'isError':True,'content':[{'type':'text','text':json.dumps(message)}]}
        else:
            return error(mid,-32601,'Method not found')
        return out


def error(mid,code,message):
    return {'jsonrpc':'2.0','id':mid,'error':{'code':code,'message':message}}


def serve(reader,writer):
    session=Session()
    while True:
        line=reader.readline(MAX_INPUT+1)
        if not line:return
        if len(line)>MAX_INPUT:
            return
        timer=threading.Timer(12,os._exit,args=(124,))
        timer.daemon=True
        timer.start()
        try:
            try:
                req=json.loads(line.decode('utf-8'),object_pairs_hook=no_duplicates)
            except (ValueError,RecursionError):
                session.pending=None
                res=error(None,-32700,'Parse error')
            else:
                res=session.request(req)
            if res is not None:
                writer.write(json.dumps(res,ensure_ascii=False,separators=(',',':')).encode('utf-8')+b'\n')
                writer.flush()
        finally:
            timer.cancel()


if __name__=='__main__':
    if sys.argv[1:]!=['--stdio']:
        sys.exit('Use desk_mcp.py --stdio')
    serve(sys.stdin.buffer,sys.stdout.buffer)
