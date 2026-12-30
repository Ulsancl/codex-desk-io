"""One foreground choice in the optional extension, one locally verified table, then close."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler,HTTPServer
import re
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from evidence import link,label


def public_url(url):
    require(type(url) is str and '#' not in url and link(url)==url,'CHECK_PAGE_ADDRESS')
    return url


def page_data(page,url):
    require(type(page) is dict and set(page)-{'layout'}=={'schema','url','heading','table','figures'}
            and type(page['schema']) is int and page['schema']==1
            and page['url']==public_url(url),'WRONG_PAGE')
    label(page['heading'],180,True)
    figures=page['figures']
    require(type(figures) is list and len(figures)<=8,'CHECK_FIGURES')
    for item in figures:label(item,180)
    table=page['table']
    require(type(table) is dict and set(table)=={'headers','rows'},'CHECK_TABLE')
    heads,rows=table['headers'],table['rows']
    require(type(heads) is list and 1<=len(heads)<=32 and type(rows) is list and 1<=len(rows)<=250,
            'CHECK_TABLE_LIMIT')
    for h in heads:label(h,120)
    if 'layout' in page:
        layout=page['layout']
        require(type(layout) is list and 1<=len(layout)<=3 and
                all(type(k) is str and k in ('reference_footer','styled_header','blank_corner') for k in layout)
                and len(set(layout))==len(layout) and
                ('blank_corner' not in layout or heads[0]=='[row]' and 'styled_header' not in layout),
                'BAD_LAYOUT_METADATA')
    require(len(set(heads))==len(heads),'DUPLICATE_HEADERS')
    for row in rows:
        require(type(row) is list and len(row)==len(heads),'CHECK_ROW_WIDTH')
        for cell in row:label(cell,240,True)
    require(len(encode(page))<=MIB,'PAGE_TOO_LARGE')
    return page


def listen(extension,url,*,seconds=90):
    require(type(extension) is str and re.fullmatch('[a-p]{32}',extension),'CHECK_EXTENSION_ID')
    public_url(url)
    origin='chrome-extension://'+extension
    key=secrets.token_urlsafe(24)
    until=time.monotonic()+seconds

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def setup(self):
            self.request.settimeout(max(.01,min(1,until-time.monotonic())))
            super().setup()

        def do_POST(self):
            ok=False
            try:
                headers=self.headers
                require(self.path=='/table' and headers.get_all('Host')==['127.0.0.1:'+str(self.server.server_port)]
                        and headers.get_all('Origin')==[origin] and not headers.get_all('Transfer-Encoding')
                        and headers.get_content_type()=='text/plain' and len(headers.get_all('Content-Length',[]))==1,
                        'CHECK_SENDER')
                count=int(headers['Content-Length'])
                require(1<=count<=MIB+1024,'PAGE_TOO_LARGE')
                data=self.rfile.read(count)
                require(len(data)==count,'INCOMPLETE_PACKET')
                packet=decode(data)
                require(type(packet) is dict and set(packet)=={'key','page'}
                        and type(packet['key']) is str and secrets.compare_digest(packet['key'],key),'CHECK_PAIR')
                page=page_data(packet['page'],url)
                require(time.monotonic()<until,'PAIR_EXPIRED')
                self.server.page=page
                ok=True
            except Exception:pass
            self.send_response(204 if ok else 403)
            if ok:self.send_header('Access-Control-Allow-Origin',origin)
            self.send_header('Cache-Control','no-store')
            self.end_headers()

    class Receiver(HTTPServer):
        allow_reuse_address=False
        page=None
        def handle_error(self,*_):pass

        def receive(self):
            while self.page is None and time.monotonic()<until:
                self.timeout=max(.01,until-time.monotonic())
                self.handle_request()
            require(self.page is not None,'PAIR_EXPIRED')
            return self.page
    server=Receiver(('127.0.0.1',0),Handler)
    return server,str(server.server_port)+'-'+key


def main():
    cli=argparse.ArgumentParser(allow_abbrev=False)
    for field in ('extension','url','out'):cli.add_argument('--'+field,required=True)
    args=cli.parse_args()
    try:
        dest=checked_path(args.out,destination=True)
        require(dest.suffix.lower()=='.json','JSON_REQUIRED')
        require(sys.stderr.isatty(),'INTERACTIVE_PAIR_REQUIRED')
        server,pair=listen(args.extension,args.url)
        with server:
            print('Jarvis IO  ·  90초 안에 확장에 한 번 입력하세요  '+pair,file=sys.stderr,flush=True)
            payload=encode(server.receive())
        with checked_path(dest,destination=True).open('xb') as stream:stream.write(payload)
        require(read_local(dest,{'.json'},MIB)==payload,'SAVE_FAILED')
        print('{"received":true,"verified":true}')
        return 0
    except Exception as exc:
        print(encode(dict(error=safe_error(exc))).decode())
        return 1


if __name__=='__main__':sys.exit(main())
